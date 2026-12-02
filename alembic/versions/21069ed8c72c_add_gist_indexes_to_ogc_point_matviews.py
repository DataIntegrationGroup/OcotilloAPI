"""add GiST indexes to the point column of the OGC materialized views

pygeoapi turns a ``bbox=`` request into ``ST_Intersects(ST_MakeEnvelope(...),
point)``. On these materialized views that was a sequential scan: each had
only its unique btree on ``id`` (which REFRESH ... CONCURRENTLY needs). A GiST
index on ``point`` makes it an index scan. Paging without ``bbox`` is
unaffected. See docs/ogc-matview-spatial-indexes.md (BDMS-1609, BDMS-1612).

Every materialized view with a ``point`` column at this revision gets one,
public and internal alike. The views hold one row per well, so the indexes
are small and quick to build, and a plain CREATE INDEX (not CONCURRENTLY,
which cannot run inside the migration's transaction) blocks only writes --
the nightly refresh -- for that time, not reads.

A later migration that drops and recreates one of these views drops its index
with it, and must create it again. tests/test_ogc_matview_spatial_indexes.py
fails if any materialized view's geometry column is left without one.

Revision ID: 21069ed8c72c
Revises: 469c72f7c334
Create Date: 2026-12-02 00:00:00.000000
"""

from typing import Sequence, Union

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "21069ed8c72c"
down_revision: Union[str, Sequence[str], None] = "469c72f7c334"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# Every materialized view with a `point` geometry column at 469c72f7c334.
# ogc_geothermal_wells_temperature_profile already has ix_..._geom.
POINT_MATVIEWS = (
    # Published on /ogcapi.
    "ogc_depth_to_water_trend_wells",
    "ogc_major_chemistry_results",
    "ogc_minor_chemistry_wells",
    "ogc_water_elevation_wells",
    "ogc_water_well_summary",  # also the point source of actively_monitored_wells
    "ogc_well_water_column",
    # Not published on /ogcapi; kept for parity with their internal twins.
    "ogc_avg_tds_wells",
    "ogc_latest_depth_to_water_wells",
    # Published on /ogcapi-internal.
    "ogc_internal_avg_tds_wells",
    "ogc_internal_depth_to_water_trend_wells",
    "ogc_internal_latest_depth_to_water_wells",
    "ogc_internal_major_chemistry_results",
    "ogc_internal_minor_chemistry_wells",
    "ogc_internal_water_elevation_wells",
    "ogc_internal_water_well_summary",
    "ogc_internal_well_water_column",
)


def _index_name(view: str) -> str:
    return f"ix_{view}_point"


def upgrade() -> None:
    for view in POINT_MATVIEWS:
        op.execute(
            f"CREATE INDEX IF NOT EXISTS {_index_name(view)} "
            f'ON "{view}" USING GIST (point)'
        )


def downgrade() -> None:
    for view in POINT_MATVIEWS:
        op.execute(f"DROP INDEX IF EXISTS {_index_name(view)}")
