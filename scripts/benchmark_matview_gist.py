# ===============================================================================
# Copyright 2026
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
# http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
# ===============================================================================
"""
Before/after benchmark for the OGC materialized-view GiST indexes (BDMS-1612).

Runs the query pygeoapi issues for ``bbox=`` --
``ST_Intersects(ST_MakeEnvelope(...), point)`` -- against each point
materialized view, once without the GiST index and once with it, and reports
row counts, sizes, the plan used, median/p95 execution time over repeated runs,
and whether both states returned exactly the same ids. It also times one plain
``REFRESH MATERIALIZED VIEW`` of each view in each state -- the nightly job's
statement, during which the view is locked against reads -- so the cost the
index adds to the refresh is measured too.

Both states are measured in **one transaction that is always rolled back**:
the script drops the migration's indexes (if present), measures, creates them,
measures again, then rolls back. The database is left as it was, whether or not
migration 21069ed8c72c has been applied. It does not matter which revision the
database is at.

Point it at a **local** restore of staging or production. Dropping and creating
an index takes an exclusive lock on the view for the rest of the transaction,
so the script refuses a non-local ``POSTGRES_HOST`` unless ``--allow-remote``
is passed. Do not pass it for a database anyone is using.

    uv run python -m scripts.benchmark_matview_gist
    uv run python -m scripts.benchmark_matview_gist --runs 50 --json out.json
    uv run python -m scripts.benchmark_matview_gist --views ogc_minor_chemistry_wells

Database settings come from ``.env`` (``POSTGRES_*``), as for the API.
``DB_DRIVER=cloudsql`` is refused: this is for a local copy.

Exit status is 0 when every view returned the same ids in both states, 1 when
any did not.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import math
import os
import statistics
import sys
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
MIGRATION = (
    ROOT / "alembic/versions/21069ed8c72c_add_gist_indexes_to_ogc_point_matviews.py"
)

# (label, minx, miny, maxx, maxy) in EPSG:4326.
BBOXES = (
    ("small (~2 km, Socorro)", -106.92, 34.05, -106.90, 34.07),
    ("county (~Bernalillo)", -107.2, 34.8, -106.4, 35.3),
    ("statewide (New Mexico)", -109.06, 31.33, -103.0, 37.0),
)

LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1", ""}


@dataclass
class Timing:
    plan: str
    uses_index: bool
    rows: int
    median_ms: float
    p95_ms: float
    ids: list[int] = field(default_factory=list, repr=False)


@dataclass
class Result:
    view: str
    bbox: str
    row_count: int
    size: str
    without_index: Timing
    with_index: Timing
    refresh_without_ms: float | None = None
    refresh_with_ms: float | None = None

    @property
    def same_ids(self) -> bool:
        return self.without_index.ids == self.with_index.ids

    @property
    def speedup(self) -> float | None:
        if not self.with_index.median_ms:
            return None
        return self.without_index.median_ms / self.with_index.median_ms


def load_views() -> tuple[str, ...]:
    """The migration's list, so the benchmark cannot drift from it."""
    spec = importlib.util.spec_from_file_location("_gist_migration", MIGRATION)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.POINT_MATVIEWS


def index_name(view: str) -> str:
    return f"ix_{view}_point"


def percentile(values: list[float], pct: float) -> float:
    """Nearest-rank percentile; pct in (0, 100]."""
    if not values:
        return 0.0
    ordered = sorted(values)
    rank = max(1, math.ceil(pct / 100 * len(ordered)))
    return ordered[rank - 1]


def scan_nodes(plan: dict) -> list[str]:
    """Node types in an EXPLAIN (FORMAT JSON) plan tree, depth first."""
    nodes = [plan.get("Node Type", "")]
    for child in plan.get("Plans", []) or []:
        nodes.extend(scan_nodes(child))
    return nodes


def describe_plan(plan: dict) -> tuple[str, bool]:
    nodes = scan_nodes(plan)
    uses_index = any("Index" in node for node in nodes)
    scans = [n for n in nodes if "Scan" in n]
    return " > ".join(scans) or nodes[0], uses_index


def render_markdown(results: list[Result], runs: int) -> str:
    lines = [
        f"Median / p95 execution time over {runs} runs each (EXPLAIN ANALYZE).",
        "",
        "| View | Rows | Size | BBox | Matched | Without index | With index | Speedup | Same ids |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for r in results:
        speedup = f"{r.speedup:.1f}x" if r.speedup else "n/a"
        lines.append(
            f"| `{r.view}` | {r.row_count:,} | {r.size} | {r.bbox} | "
            f"{r.with_index.rows:,} | "
            f"{r.without_index.median_ms:.2f} / {r.without_index.p95_ms:.2f} ms "
            f"({r.without_index.plan}) | "
            f"{r.with_index.median_ms:.2f} / {r.with_index.p95_ms:.2f} ms "
            f"({r.with_index.plan}) | {speedup} | "
            f"{'yes' if r.same_ids else '**NO**'} |"
        )
    lines += [
        "",
        "Plain `REFRESH MATERIALIZED VIEW` (the nightly job's statement; the view",
        "is locked against reads while it runs), fastest of two runs per state:",
        "",
        "| View | Without index | With index | Added |",
        "|---|---|---|---|",
    ]
    seen = set()
    for r in results:
        if r.view in seen or r.refresh_without_ms is None:
            continue
        seen.add(r.view)
        lines.append(
            f"| `{r.view}` | {r.refresh_without_ms:.0f} ms | "
            f"{r.refresh_with_ms:.0f} ms | "
            f"{r.refresh_with_ms - r.refresh_without_ms:+.0f} ms |"
        )
    return "\n".join(lines)


def _time_refresh(conn, text, view: str, runs: int = 2) -> float:
    """Fastest of ``runs`` refreshes, so the first state is not charged for a cold cache."""
    best = math.inf
    for _ in range(runs):
        started = time.perf_counter()
        conn.execute(text(f'REFRESH MATERIALIZED VIEW "{view}"'))
        best = min(best, (time.perf_counter() - started) * 1000)
    return best


def _measure(conn, text, view: str, bbox: tuple, runs: int) -> Timing:
    _, minx, miny, maxx, maxy = bbox
    params = {"minx": minx, "miny": miny, "maxx": maxx, "maxy": maxy}
    where = "ST_Intersects(ST_MakeEnvelope(:minx, :miny, :maxx, :maxy, 4326), point)"
    ids = [
        row[0]
        for row in conn.execute(
            text(f'SELECT id FROM "{view}" WHERE {where} ORDER BY id'), params
        )
    ]
    explain = text(
        f'EXPLAIN (ANALYZE, FORMAT JSON) SELECT id FROM "{view}" WHERE {where}'
    )
    times, plan = [], None
    conn.execute(explain, params)  # warm-up, not counted
    for _ in range(runs):
        doc = conn.execute(explain, params).scalar()
        doc = json.loads(doc) if isinstance(doc, str) else doc
        times.append(float(doc[0]["Execution Time"]))
        plan = doc[0]["Plan"]
    label, uses_index = describe_plan(plan)
    return Timing(
        plan=label,
        uses_index=uses_index,
        rows=len(ids),
        median_ms=statistics.median(times),
        p95_ms=percentile(times, 95),
        ids=ids,
    )


def run(views, runs: int) -> list[Result]:
    from sqlalchemy import text

    from db.engine import engine

    results: list[Result] = []
    with engine.connect() as conn:
        trans = conn.begin()
        try:
            present = [
                v
                for v in views
                if conn.execute(
                    text("SELECT to_regclass(:v) IS NOT NULL"), {"v": v}
                ).scalar()
            ]
            missing = sorted(set(views) - set(present))
            if missing:
                print(
                    f"skipping views not in this database: {missing}", file=sys.stderr
                )

            stats = {}
            for view in present:
                stats[view] = conn.execute(
                    text(
                        f"SELECT count(*), pg_size_pretty(pg_total_relation_size('\"{view}\"')) "
                        f'FROM "{view}"'
                    )
                ).one()

            for view in present:
                conn.execute(text(f"DROP INDEX IF EXISTS {index_name(view)}"))
                conn.execute(text(f'ANALYZE "{view}"'))
            refresh_without = {v: _time_refresh(conn, text, v) for v in present}
            without = {
                (view, bbox[0]): _measure(conn, text, view, bbox, runs)
                for view in present
                for bbox in BBOXES
            }

            for view in present:
                conn.execute(
                    text(
                        f"CREATE INDEX {index_name(view)} "
                        f'ON "{view}" USING GIST (point)'
                    )
                )
                conn.execute(text(f'ANALYZE "{view}"'))
            refresh_with = {v: _time_refresh(conn, text, v) for v in present}
            for view in present:
                for bbox in BBOXES:
                    count, size = stats[view]
                    results.append(
                        Result(
                            view=view,
                            bbox=bbox[0],
                            row_count=count,
                            size=size,
                            without_index=without[(view, bbox[0])],
                            with_index=_measure(conn, text, view, bbox, runs),
                            refresh_without_ms=refresh_without[view],
                            refresh_with_ms=refresh_with[view],
                        )
                    )
        finally:
            # Always: the database is left exactly as it was found.
            trans.rollback()
    return results


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--runs", type=int, default=20, help="timed runs per query")
    parser.add_argument("--views", nargs="*", help="limit to these views")
    parser.add_argument("--json", type=Path, help="also write full results here")
    parser.add_argument("--env-file", type=Path, default=ROOT / ".env")
    parser.add_argument(
        "--allow-remote",
        action="store_true",
        help="run against a non-local POSTGRES_HOST (locks views; never on a shared DB)",
    )
    args = parser.parse_args(argv)

    load_dotenv(args.env_file)
    if os.environ.get("DB_DRIVER") == "cloudsql":
        parser.error("DB_DRIVER=cloudsql: run this against a local restore instead")
    host = os.environ.get("POSTGRES_HOST", "localhost")
    if host not in LOCAL_HOSTS and not args.allow_remote:
        parser.error(
            f"POSTGRES_HOST={host!r} is not local. The run locks each view until it "
            "finishes; use a local restore, or --allow-remote for a private copy."
        )

    views = load_views()
    if args.views:
        unknown = sorted(set(args.views) - set(views))
        if unknown:
            parser.error(f"not point materialized views: {unknown}")
        views = tuple(v for v in views if v in args.views)

    started = time.perf_counter()
    results = run(views, args.runs)
    print(
        f"Database {os.environ.get('POSTGRES_DB')} on {host}; "
        f"{len(results)} measurements in {time.perf_counter() - started:.0f} s. "
        "Rolled back: no change was left behind.\n"
    )
    print(render_markdown(results, args.runs))

    if args.json:
        payload = [
            {
                **asdict(r),
                "same_ids": r.same_ids,
                "speedup": r.speedup,
            }
            for r in results
        ]
        for item in payload:
            for state in ("without_index", "with_index"):
                item[state].pop("ids", None)
        args.json.write_text(json.dumps(payload, indent=2))

    mismatched = [f"{r.view} / {r.bbox}" for r in results if not r.same_ids]
    if mismatched:
        print(f"\nPARITY FAILED: {mismatched}", file=sys.stderr)
        return 1
    print("\nParity: every view returned the same ids with and without the index.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
