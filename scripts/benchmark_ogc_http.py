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
End-to-end ``bbox=`` timing for the public OGC collections (BDMS-1612).

Where ``scripts/benchmark_matview_gist.py`` times the SQL alone, this times
what a client sees: ``GET /ogcapi/collections/<c>/items?bbox=...`` against a
running API, so serialization and pygeoapi overhead are included.

Two phases, written to one JSON file per run (``--label`` names the state,
e.g. ``without-index`` / ``with-index``):

- **latency**: each collection x bbox, ``--runs`` sequential requests, median
  and p95, plus ``numberMatched`` and the returned ids for the parity check.
- **load** ("endurance"): ``--load-requests`` requests spread over
  ``--concurrency`` threads, cycling through every collection x bbox.
  Throughput, p50/p95/p99 and the error count.

``--compare A.json B.json`` renders the two runs side by side as markdown and
exits 1 if any parity check fails. Standard library only.

    python -m scripts.benchmark_ogc_http --base-url http://127.0.0.1:8765 \\
        --label without-index --json without.json
    python -m scripts.benchmark_ogc_http --compare without.json with.json
"""

from __future__ import annotations

import argparse
import json
import math
import statistics
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

# The public collections backed by the indexed materialized views.
# actively_monitored_wells is a plain view whose point comes from
# ogc_water_well_summary.
COLLECTIONS = (
    "minor_chemistry_wells",
    "major_chemistry_results",
    "water_well_summary",
    "actively_monitored_wells",
    "well_water_column",
    "depth_to_water_trend_wells",
    "water_elevation_wells",
)

# Same boxes as the SQL benchmark.
BBOXES = (
    ("small", "-106.92,34.05,-106.90,34.07"),
    ("county", "-107.2,34.8,-106.4,35.3"),
    ("statewide", "-109.06,31.33,-103.0,37.0"),
)

LIMIT = 1000  # the public cap (BDMS-1608)


def percentile(values: list[float], pct: float) -> float:
    """Nearest-rank percentile; pct in (0, 100]."""
    if not values:
        return 0.0
    ordered = sorted(values)
    return ordered[max(1, math.ceil(pct / 100 * len(ordered))) - 1]


def items_url(base_url: str, collection: str, bbox: str) -> str:
    query = urllib.parse.urlencode({"bbox": bbox, "limit": LIMIT, "f": "json"})
    return f"{base_url.rstrip('/')}/ogcapi/collections/{collection}/items?{query}"


def fetch(url: str, timeout: float) -> tuple[int, float, dict | None]:
    """(status, elapsed ms, parsed body or None). Never raises."""
    started = time.perf_counter()
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            body = resp.read()
            status = resp.status
    except urllib.error.HTTPError as exc:
        exc.read()
        return exc.code, (time.perf_counter() - started) * 1000, None
    except Exception:  # noqa: BLE001 - timeouts, resets: counted as errors
        return 0, (time.perf_counter() - started) * 1000, None
    elapsed = (time.perf_counter() - started) * 1000
    try:
        return status, elapsed, json.loads(body)
    except ValueError:
        return status, elapsed, None


def feature_ids(doc: dict) -> list[str]:
    return sorted(str(f.get("id")) for f in doc.get("features", []))


def latency_phase(base_url, collections, runs, timeout) -> list[dict]:
    rows = []
    for collection in collections:
        for label, bbox in BBOXES:
            url = items_url(base_url, collection, bbox)
            status, _, doc = fetch(url, timeout)  # warm-up, not counted
            times, errors = [], 0
            for _ in range(runs):
                status, ms, doc_run = fetch(url, timeout)
                if status != 200:
                    errors += 1
                    continue
                times.append(ms)
                doc = doc_run
            ok = doc is not None
            returned = len(doc.get("features", [])) if ok else None
            rows.append(
                {
                    "collection": collection,
                    "bbox": label,
                    "status": status,
                    "errors": errors,
                    "median_ms": statistics.median(times) if times else None,
                    "p95_ms": percentile(times, 95) if times else None,
                    "number_matched": doc.get("numberMatched") if ok else None,
                    "number_returned": returned,
                    # Only a page that holds every match is comparable: without
                    # sortby, which 1,000 of a larger set come back is the
                    # plan's choice.
                    "ids": feature_ids(doc) if ok and returned < LIMIT else None,
                }
            )
            print(
                f"  {collection:28} {label:9} "
                f"{rows[-1]['median_ms'] or 0:8.1f} ms  matched={rows[-1]['number_matched']}",
                file=sys.stderr,
            )
    return rows


def load_phase(base_url, collections, total, concurrency, timeout) -> dict:
    urls = [items_url(base_url, c, b) for c in collections for _, b in BBOXES]
    plan = [urls[i % len(urls)] for i in range(total)]
    started = time.perf_counter()
    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        results = list(pool.map(lambda u: fetch(u, timeout)[:2], plan))
    wall = time.perf_counter() - started
    ok = [ms for status, ms in results if status == 200]
    statuses: dict[str, int] = {}
    for status, _ in results:
        statuses[str(status)] = statuses.get(str(status), 0) + 1
    return {
        "requests": total,
        "concurrency": concurrency,
        "wall_s": wall,
        "throughput_rps": total / wall if wall else None,
        "errors": total - len(ok),
        "statuses": statuses,
        "p50_ms": percentile(ok, 50),
        "p95_ms": percentile(ok, 95),
        "p99_ms": percentile(ok, 99),
        "max_ms": max(ok) if ok else None,
    }


def _ms(value) -> str:
    return "—" if value is None else f"{value:.0f} ms"


def render_comparison(a: dict, b: dict) -> tuple[str, list[str]]:
    """Markdown for two runs, and the parity failures."""
    la, lb = a["label"], b["label"]
    lines = [
        f"### End to end: `{la}` vs `{lb}`",
        "",
        f"Sequential latency, median / p95 over {a['runs']} requests, "
        f"`limit={LIMIT}`.",
        "",
        f"| Collection | BBox | Matched | {la} | {lb} | Speedup | Parity |",
        "|---|---|---|---|---|---|---|",
    ]
    failures = []
    index_b = {(r["collection"], r["bbox"]): r for r in b["latency"]}
    keys_a = {(r["collection"], r["bbox"]) for r in a["latency"]}
    # A case only one run measured is a failure, not a skip: otherwise runs
    # made with different --collections compare as passing with no overlap.
    for collection, bbox in sorted(keys_a ^ index_b.keys()):
        only = la if (collection, bbox) in keys_a else lb
        failures.append(f"{collection} / {bbox} (only in {only})")
    for ra in a["latency"]:
        rb = index_b.get((ra["collection"], ra["bbox"]))
        if rb is None:
            continue
        same = ra["number_matched"] == rb["number_matched"] and (
            ra["ids"] is None or rb["ids"] is None or ra["ids"] == rb["ids"]
        )
        errors = ra["errors"] or rb["errors"]
        if not same or errors:
            failures.append(f"{ra['collection']} / {ra['bbox']}")
        speedup = (
            f"{ra['median_ms'] / rb['median_ms']:.1f}x"
            if ra["median_ms"] and rb["median_ms"]
            else "n/a"
        )
        parity = "yes" if same else "**NO**"
        if errors:
            parity += f" ({errors} errors)"
        lines.append(
            f"| `{ra['collection']}` | {ra['bbox']} | {ra['number_matched']} | "
            f"{_ms(ra['median_ms'])} / {_ms(ra['p95_ms'])} | "
            f"{_ms(rb['median_ms'])} / {_ms(rb['p95_ms'])} | {speedup} | {parity} |"
        )
    load_a, load_b = a["load"], b["load"]
    for label, load in ((la, load_a), (lb, load_b)):
        if load.get("errors"):
            failures.append(f"load / {label} ({load['errors']} errors)")
    lines += [
        "",
        f"Load: {load_a['requests']} requests, {load_a['concurrency']} concurrent, "
        "cycling through every collection and box.",
        "",
        f"| | {la} | {lb} |",
        "|---|---|---|",
    ]
    for key, title, fmt in (
        ("throughput_rps", "Throughput", "{:.1f} req/s"),
        ("p50_ms", "p50", "{:.0f} ms"),
        ("p95_ms", "p95", "{:.0f} ms"),
        ("p99_ms", "p99", "{:.0f} ms"),
        ("max_ms", "max", "{:.0f} ms"),
        ("errors", "Errors", "{}"),
        ("wall_s", "Wall time", "{:.0f} s"),
    ):
        va, vb = load_a.get(key), load_b.get(key)
        lines.append(
            f"| {title} | {'—' if va is None else fmt.format(va)} | "
            f"{'—' if vb is None else fmt.format(vb)} |"
        )
    return "\n".join(lines), failures


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--base-url", default="http://127.0.0.1:8765")
    parser.add_argument("--label", default="run")
    parser.add_argument("--runs", type=int, default=10)
    parser.add_argument("--load-requests", type=int, default=500)
    parser.add_argument("--concurrency", type=int, default=8)
    parser.add_argument("--timeout", type=float, default=120.0)
    parser.add_argument("--collections", nargs="*", default=list(COLLECTIONS))
    parser.add_argument("--json", type=Path, help="write this run here")
    parser.add_argument("--compare", nargs=2, type=Path, metavar=("A", "B"))
    args = parser.parse_args(argv)

    if args.compare:
        a, b = (json.loads(p.read_text()) for p in args.compare)
        table, failures = render_comparison(a, b)
        print(table)
        if failures:
            print(f"\nPARITY OR ERRORS: {failures}", file=sys.stderr)
            return 1
        return 0

    print(f"[{args.label}] latency", file=sys.stderr)
    latency = latency_phase(args.base_url, args.collections, args.runs, args.timeout)
    print(
        f"[{args.label}] load: {args.load_requests} requests x{args.concurrency}",
        file=sys.stderr,
    )
    load = load_phase(
        args.base_url,
        args.collections,
        args.load_requests,
        args.concurrency,
        args.timeout,
    )
    result = {
        "label": args.label,
        "runs": args.runs,
        "latency": latency,
        "load": load,
    }
    if args.json:
        args.json.write_text(json.dumps(result, indent=2))
    print(json.dumps(load, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
