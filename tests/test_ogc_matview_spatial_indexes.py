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
"""Every materialized view's geometry column has a GiST index (BDMS-1612).

pygeoapi answers ``bbox=`` with ST_Intersects on the geometry column; without
a GiST index that is a sequential scan. Rebuilding a materialized view drops
its indexes, so this checks the catalog rather than a fixed list: a later
migration that rebuilds a view, or adds one, without the index fails here.
"""

from sqlalchemy import text

from db.engine import session_ctx

_GEOMETRY_COLUMNS = text("""
    SELECT c.relname AS view, a.attname AS column
    FROM pg_attribute a
    JOIN pg_class c ON c.oid = a.attrelid
    JOIN pg_namespace n ON n.oid = c.relnamespace
    WHERE c.relkind = 'm'
      AND n.nspname = 'public'
      AND a.attnum > 0
      AND NOT a.attisdropped
      AND format_type(a.atttypid, a.atttypmod) ILIKE 'geometry%'
    ORDER BY 1, 2
    """)

# A GiST index whose first key column is the geometry column.
_GIST_INDEXED_COLUMNS = text("""
    SELECT t.relname AS view, a.attname AS column
    FROM pg_index i
    JOIN pg_class t ON t.oid = i.indrelid
    JOIN pg_class ix ON ix.oid = i.indexrelid
    JOIN pg_am am ON am.oid = ix.relam
    JOIN pg_attribute a ON a.attrelid = t.oid AND a.attnum = i.indkey[0]
    WHERE t.relkind = 'm' AND am.amname = 'gist'
    """)


def _rows(query):
    with session_ctx() as session:
        return {(row.view, row.column) for row in session.execute(query)}


def test_every_materialized_view_geometry_column_has_a_gist_index():
    geometry_columns = _rows(_GEOMETRY_COLUMNS)
    assert geometry_columns, "no materialized view has a geometry column"

    missing = sorted(geometry_columns - _rows(_GIST_INDEXED_COLUMNS))
    assert not missing, f"geometry columns without a GiST index: {missing}"


def test_public_ogc_point_views_are_covered():
    # The six collections BDMS-1609 named, checked by name so a catalog
    # change that empties the generic query above cannot pass silently.
    indexed = _rows(_GIST_INDEXED_COLUMNS)
    for view in (
        "ogc_depth_to_water_trend_wells",
        "ogc_major_chemistry_results",
        "ogc_minor_chemistry_wells",
        "ogc_water_elevation_wells",
        "ogc_water_well_summary",
        "ogc_well_water_column",
    ):
        assert (view, "point") in indexed, view
