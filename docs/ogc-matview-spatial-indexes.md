---
generated-by: Claude Code
generated-on: 2026-12-02
prompted-by: jakeross
---

# Spatial indexes on the OGC materialized views

Discovery for [BDMS-1609](https://nmbgmr.atlassian.net/browse/BDMS-1609), split
from the BDMS-1607 outage ("API and health checks failing, possible cause: bot
traffic"). It answers two questions: which materialized views back the OGC
collections, and which of them should get a GiST index on their geometry
column. The index itself is
[BDMS-1612](https://nmbgmr.atlassian.net/browse/BDMS-1612).

Everything below was read from a database migrated to Alembic head
`469c72f7c334`, using `pg_matviews`, `pg_indexes` and `pg_attribute`, and
from the pinned pygeoapi (0.24.0). It shows schema, not production row counts
or traffic. Those need production access.

## What a GiST index would and would not speed up

pygeoapi's PostgreSQL provider (`pygeoapi/provider/sql.py`) touches the
geometry column in exactly one place: a `bbox=` parameter becomes

```sql
WHERE ST_Intersects(ST_MakeEnvelope(minx, miny, maxx, maxy, 4326), point)
```

A GiST index on `point` turns that predicate from a sequential scan into an
index scan. Nothing else uses it:

- **Paging with `limit`/`offset` and no `bbox`** reads rows in `id` order, which
  the existing unique btree on `id` already serves. OcotilloUI's map loads
  layers this way (`useOGCLayer`, 1,000 per page), so **the map gains nothing
  from a GiST index.**
- **`numberMatched`**, when pygeoapi computes it, is a `count()` over the same
  filter, so it gains only when `bbox` is present.
- **Serializing large pages**, the failure mode in
  `docs/app-engine-request-starvation.md` and BDMS-1607, is CPU and memory in
  the app, not query time. The page cap in BDMS-1608 is the fix for that.

On a materialized view, `EXPLAIN` of that predicate shows a `Seq Scan` today.
With a GiST index on `point` (tried in a rolled-back transaction on
`ogc_minor_chemistry_wells`), it becomes an `Index Scan` on that index. That
was with `enable_seqscan = off` on a nearly empty development database, so it
shows only that the index path exists. Whether the planner picks it with
normal settings, and how much faster it is, needs unforced measurements on
production-sized data; those belong to BDMS-1612.

So a GiST index is a cheap, real improvement for bounding-box clients, such as
GIS tools and scrapers walking the state in tiles. It is **not** a fix for the
outage. Expect a modest gain: these views hold one row per well, so the table
is small, and a sequential scan costs roughly in proportion to how wide the row
is.

## Materialized views at head

21 materialized views exist. 17 have a geometry column. Exactly one has a
spatial index.

| Materialized view | Geometry | GiST? | Served as |
|---|---|---|---|
| `ogc_minor_chemistry_wells` | `point` Point/4326 | no | public `minor_chemistry_wells` |
| `ogc_major_chemistry_results` | `point` Point/4326 | no | public `major_chemistry_results` |
| `ogc_water_well_summary` | `point` Point/4326 | no | public `water_well_summary`; also the source of `point` for the plain view `ogc_actively_monitored_wells` (public `actively_monitored_wells`) |
| `ogc_well_water_column` | `point` Point/4326 | no | public `well_water_column` |
| `ogc_depth_to_water_trend_wells` | `point` Point/4326 | no | public `depth_to_water_trend_wells` |
| `ogc_water_elevation_wells` | `point` Point/4326 | no | public `water_elevation_wells` |
| `ogc_internal_*` twins of the six above | `point` Point/4326 | no | `/ogcapi-internal` |
| `ogc_internal_latest_depth_to_water_wells` | `point` Point/4326 | no | internal `latest_depth_to_water_wells` |
| `ogc_internal_avg_tds_wells` | `point` Point/4326 | no | internal `avg_tds_wells` |
| `ogc_avg_tds_wells`, `ogc_latest_depth_to_water_wells` | `point` Point/4326 | no | not published on the public mount |
| `ogc_geothermal_wells_temperature_profile` | `geom` | **yes** | public `geothermal_wells_temperature_profile` |
| `ogc_water_chemistry`, `ogc_internal_water_chemistry` | none | n/a | EDR `water_chemistry` (btree on `thing_id`, `datetime`, `parameter_name`) |
| `ogc_internal_water_well_field_operations_stats` | none | n/a | joined into the internal field-operations layer |
| `transducer_daily_data` | none | n/a | not an OGC layer |

Each point view has only its unique btree on `id`. That index is required by
`REFRESH MATERIALIZED VIEW CONCURRENTLY`, which manual refreshes can use
(`oco refresh-materialized-views --concurrently`). The nightly pg_cron job does
not: it runs plain `REFRESH MATERIALIZED VIEW`, which locks each view against
reads while it rebuilds (`docs/pg_cron-nightly-refresh.md`).

### The plain views are already covered

The other point layers (`water_wells`, `springs`, `latest_tds_wells`, the
other Thing-type layers, `actively_monitored_wells`) are plain views. They pick
the current `location_id` per thing in a `DISTINCT ON` CTE, then join
`location`, which already has a GiST index on `point` (`idx_location_point`).
The planner can push a `bbox` predicate down to that index. `EXPLAIN` on
`ogc_water_wells` and `ogc_latest_tds_wells` shows `Index Scan using
idx_location_point`. These views need no new index. The exception is `actively_monitored_wells`: its `point` comes
from `ogc_water_well_summary`, so it benefits from an index on that view.

## Candidates

All six public point materialized views have the same shape: one row per well,
a `Point`/4326 column, and no spatial index. All are candidates. The three to
do first, in order:

1. **`ogc_minor_chemistry_wells`**: 145 columns, the widest view by far, so a
   sequential scan for `bbox` reads the most pages.
2. **`ogc_major_chemistry_results`**: 55 columns.
3. **`ogc_water_well_summary`**: 13 columns, but it backs two public
   collections (`water_well_summary` and `actively_monitored_wells`).

The remaining three (`ogc_well_water_column`, `ogc_depth_to_water_trend_wells`,
`ogc_water_elevation_wells`) and the `ogc_internal_*` twins cost the same to
index. The recommendation for BDMS-1612 is to index all of them in one
migration, rather than leave the next scraper a table to scan.

### Cost

- A GiST index on a single-point column holding one row per well is small,
  roughly the size of the btree on `id`.
- It adds time to every refresh, because a refresh rebuilds every index on the
  view. The nightly refresh is plain, not concurrent, so that time is spent
  with the view locked against reads. It is expected to be small for one
  point per well, but it should be measured: time
  `SELECT refresh_materialized_views()` (or a single view's `REFRESH`) on a
  production-sized copy with and without the indexes.
- Views that are dropped and recreated must recreate the index as well. Several
  migrations rebuild these views (for example
  `o8b9c0d1e2f3_rebuild_water_elevation_materialized_view.py`). Any later
  rebuild has to carry the `CREATE INDEX` forward, or the index silently
  disappears. BDMS-1612 should add a test asserting each point view has its
  GiST index, the way `ogc_geothermal_wells_temperature_profile`'s is created
  alongside its view.

## Measuring it (for BDMS-1612)

The acceptance criteria for BDMS-1612 ask for before and after numbers on real
data. Run this against staging or a production copy, once before the migration
and once after, for each view:

```sql
-- One NM-county-sized box; repeat with a statewide box and a tiny one.
EXPLAIN (ANALYZE, BUFFERS, FORMAT TEXT)
SELECT id
FROM ogc_minor_chemistry_wells
WHERE ST_Intersects(
  ST_MakeEnvelope(-107.2, 34.8, -106.4, 35.3, 4326),
  point
);

-- Row count and on-disk size, for the PR.
SELECT count(*) FROM ogc_minor_chemistry_wells;
SELECT pg_size_pretty(pg_total_relation_size('ogc_minor_chemistry_wells'));
```

Compare the plan node (`Seq Scan` before, `Bitmap Index Scan` on the new
index after), execution time and shared buffers read. For parity, the same
query must return the same `id`s before and after. The end-to-end check is
`GET /ogcapi/collections/minor_chemistry_wells/items?bbox=-107.2,34.8,-106.4,35.3&limit=1000`,
timed both ways.

## Open questions

- **Was the bot traffic bbox-driven?** The outage analysis attached to
  BDMS-1607 could answer this, but it was not reachable from where this was
  written. If the bot sent large `bbox` requests, these indexes help it
  directly. If it paged whole collections, BDMS-1608's cap and BDMS-1610's
  rate limiter are what matter.
- **Production row counts.** These decide whether the gain is milliseconds or
  something worth more. Get them from the measurement queries above.
