#!/usr/bin/env python3
"""Compare the water wells in an Ocotillo database with the wells in an
AMP (NM_Aquifer) database, and write the mismatches as CSV files.

Both sides are read straight from the databases, so it sees private wells as
well as public ones. Nothing is written to either database.

Connections are SQLAlchemy URLs, taken from ``--oco-url`` / ``--amp-url`` or
the ``OCO_DB_URL`` / ``AMP_DB_URL`` environment variables (preferred, so the
passwords stay out of shell history). With gcloud signed in, the usual route
is one Cloud SQL Auth Proxy per instance:

    cloud-sql-proxy --port 5433 <ocotillo-project>:<region>:<ocotillo-instance> &
    cloud-sql-proxy --port 1434 <amp-project>:<region>:<amp-instance> &

    export OCO_DB_URL='postgresql+psycopg2://USER:PASS@127.0.0.1:5433/ocotilloapi'
    export AMP_DB_URL='mssql+pymssql://USER:PASS@127.0.0.1:1434/NM_Aquifer'
    uv run python scripts/well_parity_check.py --out parity_out

The AMP side may be SQL Server or a Postgres copy of NM_Aquifer; identifiers
are quoted per dialect. Pass ``--amp-schema`` if the tables are not in the
connection's default schema.

What it compares
----------------
AMP wells are ``WellData`` joined to ``Location`` where ``SiteType = 'GW'``.
Ocotillo wells are ``thing`` rows with ``thing_type = 'water well'`` and their
current location. Wells are matched on PointID (``thing.name``); a well that
matches on neither PointID but shares the legacy WellID (``nma_pk_welldata``)
is reported as a rename.

Field checks use the transfer's own conversions (``transfers/well_transfer.py``
and ``transfers/util.make_location``): casing diameter feet -> inches, altitude
feet -> metres, UTM 13N -> WGS84. Elevations whose AMP datum is NGVD29 were
converted to NAVD88 by the transfer, so those are reported but tagged.

Outputs (in ``--out``): summary.md, amp_only.csv, ocotillo_only.csv,
renamed.csv, field_differences.csv, duplicates.csv.
"""

from __future__ import annotations

import argparse
import csv
import math
import os
import sys
from collections import Counter, defaultdict
from datetime import date, datetime
from pathlib import Path

from pyproj import Transformer
from sqlalchemy import column, create_engine, select, table, text

REPO_ROOT = Path(__file__).resolve().parents[1]
DATASOURCES_CSV = REPO_ROOT / "transfers" / "data" / "valid_welldata_datasources.csv"

UTM13N_TO_WGS84 = Transformer.from_crs("EPSG:26913", "EPSG:4326", always_xy=True)

# Tolerances for "same value".
DEPTH_TOL_FT = 0.01
DIAMETER_TOL_IN = 0.01
ELEV_TOL_M = 0.5
DIST_TOL_M = 1.0

OCO_SQL = text("""
WITH cur_loc AS (
    SELECT DISTINCT ON (lta.thing_id) lta.thing_id, lta.location_id
    FROM location_thing_association AS lta
    WHERE lta.effective_end IS NULL
    ORDER BY lta.thing_id, lta.effective_start DESC
)
SELECT
    t.id                       AS thing_id,
    t.name                     AS pointid,
    t.nma_pk_welldata          AS nma_pk_welldata,
    t.nma_pk_location          AS nma_pk_location,
    t.release_status           AS release_status,
    t.well_depth               AS well_depth,
    t.hole_depth               AS hole_depth,
    t.well_casing_diameter     AS well_casing_diameter,
    t.well_casing_depth        AS well_casing_depth,
    t.well_driller_name        AS well_driller_name,
    t.well_completion_date     AS well_completion_date,
    t.nma_formation_zone       AS nma_formation_zone,
    ST_X(l.point)              AS lon,
    ST_Y(l.point)              AS lat,
    l.elevation                AS elevation_m,
    t.created_at               AS created_at
FROM thing AS t
LEFT JOIN cur_loc ON cur_loc.thing_id = t.id
LEFT JOIN location AS l ON l.id = cur_loc.location_id
WHERE t.thing_type = 'water well'
""")

WELLDATA_COLS = [
    "WellID",
    "LocationId",
    "PointID",
    "WellDepth",
    "HoleDepth",
    "CasingDiameter",
    "CasingDepth",
    "DrillerName",
    "CompletionDate",
    "FormationZone",
    "DataSource",
]
LOCATION_COLS = [
    "LocationId",
    "PointID",
    "SiteType",
    "Easting",
    "Northing",
    "Altitude",
    "AltDatum",
    "PublicRelease",
]


def amp_query(schema: str | None):
    wd = table("WellData", *[column(c) for c in WELLDATA_COLS], schema=schema)
    loc = table("Location", *[column(c) for c in LOCATION_COLS], schema=schema)
    return (
        select(
            *[wd.c[c] for c in WELLDATA_COLS],
            loc.c.PointID.label("LocPointID"),
            loc.c.SiteType,
            loc.c.Easting,
            loc.c.Northing,
            loc.c.Altitude,
            loc.c.AltDatum,
            loc.c.PublicRelease,
        )
        .select_from(wd.outerjoin(loc, wd.c.LocationId == loc.c.LocationId))
        .where(loc.c.SiteType == "GW")
    )


def amp_rule_pointids(conn, schema: str | None) -> dict[str, set[str]]:
    """PointID sets behind the transfer's non-DataSource inclusion rules
    (``transfers.util.get_transferable_wells``)."""
    pl = table(
        "ProjectLocations", column("PointID"), column("ProjectName"), schema=schema
    )
    wl = table(
        "WaterLevels", column("PointID"), column("MeasuringAgency"), schema=schema
    )
    wp = table("WellPhotos", column("PointID"), schema=schema)
    ol = table("OwnerLink", column("LocationId"), schema=schema)
    loc = table("Location", column("LocationId"), column("PointID"), schema=schema)
    queries = {
        "Water Level Network project": select(pl.c.PointID)
        .where(pl.c.ProjectName == "Water Level Network")
        .distinct(),
        "NMBGMR water levels": select(wl.c.PointID)
        .where(wl.c.MeasuringAgency == "NMBGMR")
        .distinct(),
        "well photos": select(wp.c.PointID).distinct(),
        "owner link": select(loc.c.PointID)
        .select_from(ol.join(loc, ol.c.LocationId == loc.c.LocationId))
        .distinct(),
    }
    out = {}
    for name, q in queries.items():
        try:
            out[name] = {norm_str(r[0]) for r in conn.execute(q) if norm_str(r[0])}
        except Exception as e:  # table missing or not readable
            print(f"warning: could not read {name}: {e}", file=sys.stderr)
            out[name] = set()
    return out


def load_datasources() -> dict[str, str]:
    if not DATASOURCES_CSV.exists():
        return {}
    with DATASOURCES_CSV.open(newline="", encoding="utf-8") as f:
        reader = csv.reader(f)
        next(reader)
        return {row[0].strip(): row[1].strip() for row in reader if len(row) >= 2}


def norm_str(v) -> str | None:
    if v is None:
        return None
    s = str(v).strip()
    return s or None


def norm_guid(v) -> str | None:
    s = norm_str(v)
    return s.lower().strip("{}") if s else None


def norm_float(v) -> float | None:
    if v is None:
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(f) else f


def norm_date(v) -> str | None:
    if v is None:
        return None
    if isinstance(v, datetime):
        return v.date().isoformat()
    if isinstance(v, date):
        return v.isoformat()
    s = norm_str(v)
    return s[:10] if s else None


def haversine_m(lon1, lat1, lon2, lat2) -> float:
    r = 6371008.8
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def write_csv(path: Path, rows: list[dict], fields: list[str]) -> None:
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def num_diff(a, b, tol) -> bool:
    if a is None and b is None:
        return False
    if a is None or b is None:
        return True
    return abs(a - b) > tol


def compare_well(amp: dict, oco: dict) -> list[dict]:
    diffs = []
    pid = oco["pointid"]

    def add(field, amp_val, oco_val, note=""):
        diffs.append(
            {
                "pointid": pid,
                "field": field,
                "amp_value": amp_val,
                "ocotillo_value": oco_val,
                "note": note,
            }
        )

    if norm_guid(amp["WellID"]) != norm_guid(oco["nma_pk_welldata"]):
        add("WellID / nma_pk_welldata", amp["WellID"], oco["nma_pk_welldata"])

    amp_release = (
        "public" if amp["PublicRelease"] in (1, True, "1", "True") else "private"
    )
    if amp_release != norm_str(oco["release_status"]):
        add("PublicRelease / release_status", amp_release, oco["release_status"])

    for amp_col, oco_col in (
        ("WellDepth", "well_depth"),
        ("HoleDepth", "hole_depth"),
        ("CasingDepth", "well_casing_depth"),
    ):
        a, o = norm_float(amp[amp_col]), norm_float(oco[oco_col])
        if num_diff(a, o, DEPTH_TOL_FT):
            add(f"{amp_col} / {oco_col}", a, o)

    a = norm_float(amp["CasingDiameter"])
    a_in = a * 12 if a else None  # transfer: ft -> in, 0 -> NULL
    o = norm_float(oco["well_casing_diameter"])
    if num_diff(a_in, o, DIAMETER_TOL_IN):
        add("CasingDiameter*12 / well_casing_diameter", a_in, o, f"AMP raw {a} ft")

    if norm_str(amp["DrillerName"]) != norm_str(oco["well_driller_name"]):
        add(
            "DrillerName / well_driller_name",
            amp["DrillerName"],
            oco["well_driller_name"],
        )

    if norm_date(amp["CompletionDate"]) != norm_date(oco["well_completion_date"]):
        add(
            "CompletionDate / well_completion_date",
            norm_date(amp["CompletionDate"]),
            norm_date(oco["well_completion_date"]),
        )

    if norm_str(amp["FormationZone"]) != norm_str(oco["nma_formation_zone"]):
        add(
            "FormationZone / nma_formation_zone",
            amp["FormationZone"],
            oco["nma_formation_zone"],
        )

    e, n = norm_float(amp["Easting"]), norm_float(amp["Northing"])
    olon, olat = norm_float(oco["lon"]), norm_float(oco["lat"])
    if e is not None and n is not None and olon is not None and olat is not None:
        alon, alat = UTM13N_TO_WGS84.transform(e, n)
        d = haversine_m(alon, alat, olon, olat)
        if d > DIST_TOL_M:
            add(
                "location (m apart)",
                f"{alon:.6f},{alat:.6f}",
                f"{olon:.6f},{olat:.6f}",
                f"{d:.1f} m",
            )
    elif (e is None) != (olon is None):
        add("location", f"{e},{n}", f"{olon},{olat}", "missing on one side")

    alt = norm_float(amp["Altitude"])
    alt_m = alt * 0.3048 if alt else None
    oel = norm_float(oco["elevation_m"])
    datum = norm_str(amp["AltDatum"])
    if alt_m is not None and oel is not None:
        if abs(alt_m - oel) > ELEV_TOL_M:
            note = f"AMP datum {datum}"
            if datum == "NGVD29":
                note += " (transfer converted to NAVD88; small shift expected)"
            add("Altitude(m) / elevation", round(alt_m, 3), round(oel, 3), note)
    elif alt_m is None and oel is not None:
        pass  # transfer fills a missing AMP altitude from EPQS
    elif alt_m is not None and oel is None:
        add("Altitude(m) / elevation", round(alt_m, 3), None, "missing in Ocotillo")

    return diffs


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--oco-url", default=os.getenv("OCO_DB_URL"))
    ap.add_argument("--amp-url", default=os.getenv("AMP_DB_URL"))
    ap.add_argument("--amp-schema", default=os.getenv("AMP_DB_SCHEMA") or None)
    ap.add_argument("--out", default="well_parity_out")
    ap.add_argument(
        "--amp-key",
        choices=["location", "welldata"],
        default="location",
        help="which AMP PointID to match on (default: Location.PointID, as the API serves)",
    )
    args = ap.parse_args()
    if not args.oco_url or not args.amp_url:
        ap.error("set --oco-url/--amp-url or OCO_DB_URL/AMP_DB_URL")

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    print("Reading Ocotillo wells ...", file=sys.stderr)
    with create_engine(args.oco_url).connect() as c:
        oco_rows = [dict(r._mapping) for r in c.execute(OCO_SQL)]
    print("Reading AMP wells ...", file=sys.stderr)
    with create_engine(args.amp_url).connect() as c:
        amp_rows = [dict(r._mapping) for r in c.execute(amp_query(args.amp_schema))]
        rule_sets = amp_rule_pointids(c, args.amp_schema)

    # Location.PointID is what the AMP API serves, so it is the key. Rows
    # where WellData.PointID disagrees are written to pointid_mismatch.csv.
    pointid_mismatch = []
    for r in amp_rows:
        wd_pid, loc_pid = norm_str(r["PointID"]), norm_str(r["LocPointID"])
        if wd_pid and loc_pid and wd_pid != loc_pid:
            pointid_mismatch.append(
                {
                    "wellid": r["WellID"],
                    "location_id": r["LocationId"],
                    "location_pointid": loc_pid,
                    "welldata_pointid": wd_pid,
                }
            )
        r["WellDataPointID"] = wd_pid
        r["PointID"] = wd_pid if args.amp_key == "welldata" else (loc_pid or wd_pid)
    for r in oco_rows:
        r["pointid"] = norm_str(r["pointid"])

    amp_by = defaultdict(list)
    for r in amp_rows:
        amp_by[r["PointID"]].append(r)
    oco_by = defaultdict(list)
    for r in oco_rows:
        oco_by[r["pointid"]].append(r)

    duplicates = [
        {"side": "amp", "pointid": k, "count": len(v)}
        for k, v in amp_by.items()
        if len(v) > 1
    ] + [
        {"side": "ocotillo", "pointid": k, "count": len(v)}
        for k, v in oco_by.items()
        if len(v) > 1
    ]

    amp_ids, oco_ids = set(amp_by), set(oco_by)
    only_amp = sorted(amp_ids - oco_ids, key=str)
    only_oco = sorted(oco_ids - amp_ids, key=str)
    both = sorted(amp_ids & oco_ids, key=str)

    # Renames: same legacy WellID, different PointID.
    amp_by_wellid = {
        norm_guid(r["WellID"]): r for r in amp_rows if norm_guid(r["WellID"])
    }
    renamed, renamed_amp, renamed_oco = [], set(), set()
    for pid in only_oco:
        for o in oco_by[pid]:
            a = amp_by_wellid.get(norm_guid(o["nma_pk_welldata"]))
            if a and a["PointID"] in amp_ids - oco_ids:
                renamed.append(
                    {
                        "wellid": a["WellID"],
                        "amp_pointid": a["PointID"],
                        "ocotillo_pointid": pid,
                        "ocotillo_thing_id": o["thing_id"],
                    }
                )
                renamed_amp.add(a["PointID"])
                renamed_oco.add(pid)

    datasources = load_datasources()
    amp_only_rows = []
    for pid in only_amp:
        if pid in renamed_amp:
            continue
        for a in amp_by[pid]:
            ds = norm_str(a["DataSource"])
            ds_valid = datasources.get(ds, "").upper() == "YES" if ds else False
            # Same inclusion rule as get_transferable_wells: a valid DataSource,
            # or a PointID on one of its lists (USGS wells only count when they
            # have NMBGMR water levels).
            rules = [
                name
                for name, ids in rule_sets.items()
                if pid in ids and (name != "NMBGMR water levels" or ds == "USGS")
            ]
            included = ds_valid or bool(rules)
            if a["Easting"] is None or a["Northing"] is None:
                reason = "no Easting/Northing (transfer skips)"
            elif len(amp_by[pid]) > 1:
                reason = "duplicate PointID in AMP (transfer skips)"
            elif included:
                reason = "transfer rules include it; missing from Ocotillo"
            elif ds is None:
                reason = "excluded: no DataSource and on no include list"
            elif datasources.get(ds, "").upper() == "NO":
                reason = "excluded: DataSource marked NO"
            else:
                reason = "excluded: DataSource not in valid list, on no include list"
            amp_only_rows.append(
                {
                    "pointid": pid,
                    "wellid": a["WellID"],
                    "public_release": a["PublicRelease"],
                    "data_source": ds,
                    "include_rules_matched": "; ".join(rules),
                    "likely_reason": reason,
                }
            )

    oco_only_rows = []
    for pid in only_oco:
        if pid in renamed_oco:
            continue
        for o in oco_by[pid]:
            a = amp_by_wellid.get(norm_guid(o["nma_pk_welldata"]))
            if a:
                reason = "legacy WellID now under another AMP PointID" + (
                    " (also an Ocotillo well)" if a["PointID"] in oco_ids else ""
                )
            elif norm_guid(o["nma_pk_welldata"]):
                reason = "legacy WellID not in AMP (deleted or re-keyed)"
            else:
                reason = "created in Ocotillo (no legacy WellID)"
            oco_only_rows.append(
                {
                    "pointid": pid,
                    "thing_id": o["thing_id"],
                    "nma_pk_welldata": o["nma_pk_welldata"],
                    "release_status": o["release_status"],
                    "created_at": o["created_at"],
                    "amp_pointid_for_wellid": a["PointID"] if a else None,
                    "likely_reason": reason,
                }
            )

    diffs = []
    for pid in both:
        if len(amp_by[pid]) > 1 or len(oco_by[pid]) > 1:
            continue  # listed in duplicates.csv
        diffs.extend(compare_well(amp_by[pid][0], oco_by[pid][0]))

    write_csv(
        out / "amp_only.csv",
        amp_only_rows,
        [
            "pointid",
            "wellid",
            "public_release",
            "data_source",
            "include_rules_matched",
            "likely_reason",
        ],
    )
    write_csv(
        out / "ocotillo_only.csv",
        oco_only_rows,
        [
            "pointid",
            "thing_id",
            "nma_pk_welldata",
            "release_status",
            "created_at",
            "amp_pointid_for_wellid",
            "likely_reason",
        ],
    )
    write_csv(
        out / "renamed.csv",
        renamed,
        ["wellid", "amp_pointid", "ocotillo_pointid", "ocotillo_thing_id"],
    )
    write_csv(
        out / "field_differences.csv",
        diffs,
        ["pointid", "field", "amp_value", "ocotillo_value", "note"],
    )
    write_csv(
        out / "pointid_mismatch.csv",
        pointid_mismatch,
        ["wellid", "location_id", "location_pointid", "welldata_pointid"],
    )
    write_csv(out / "duplicates.csv", duplicates, ["side", "pointid", "count"])

    field_counts = Counter(d["field"] for d in diffs)
    wells_with_diffs = len({d["pointid"] for d in diffs})
    amp_reasons = Counter(r["likely_reason"] for r in amp_only_rows)
    oco_reasons = Counter(r["likely_reason"] for r in oco_only_rows)
    lines = [
        "# Well parity: Ocotillo vs AMP",
        "",
        f"Run {datetime.now().isoformat(timespec='seconds')}",
        "",
        "| | Count |",
        "|---|---:|",
        f"| AMP wells (WellData, SiteType GW) | {len(amp_rows)} |",
        f"| AMP distinct PointIDs | {len(amp_ids)} |",
        f"| Ocotillo wells (thing_type 'water well') | {len(oco_rows)} |",
        f"| Ocotillo distinct PointIDs | {len(oco_ids)} |",
        f"| In both | {len(both)} |",
        f"| Only in AMP | {len(amp_only_rows)} |",
        f"| Only in Ocotillo | {len(oco_only_rows)} |",
        f"| Renamed (same WellID) | {len(renamed)} |",
        f"| Duplicate PointIDs | {len(duplicates)} |",
        f"| AMP rows where WellData.PointID != Location.PointID | {len(pointid_mismatch)} |",
        f"| AMP key used | {args.amp_key} |",
        f"| Matched wells with field differences | {wells_with_diffs} |",
        "",
        "## Only in AMP, by likely reason",
        "",
        *[f"- {k}: {v}" for k, v in amp_reasons.most_common()],
        "",
        "## Only in Ocotillo, by likely reason",
        "",
        *[f"- {k}: {v}" for k, v in oco_reasons.most_common()],
        "",
        "## Field differences on matched wells",
        "",
        *[f"- {k}: {v}" for k, v in field_counts.most_common()],
        "",
    ]
    (out / "summary.md").write_text("\n".join(lines), encoding="utf-8")
    print("\n".join(lines))
    print(f"\nWrote {out.resolve()}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
