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
"""The per-well lookups behind the water_chemistry EDR collection are indexed.

`ogc_water_chemistry` joins each legacy readings table to its sample, the
sample to its well, and the well to its current location. Postgres does not
index foreign keys on its own, and without these indexes a single-well request
reads every row of each table (1.6 s on staging). Migration 1c2af6c27829
creates them.

Two checks, because they fail for different reasons:

- the database has each index, on the right table and leading column;
- the model declares it too. Otherwise ``alembic revision --autogenerate``
  proposes dropping it, and the slow requests come back unnoticed.
"""

import pytest
from sqlalchemy import text

from db.engine import session_ctx
from db.location import LocationThingAssociation
from db.nma_legacy import (
    NMA_Chemistry_SampleInfo,
    NMA_MajorChemistry,
    NMA_MinorTraceChemistry,
    NMA_Radionuclides,
)

# index name -> (model, column it leads with)
INDEXES = {
    "ix_nma_majorchemistry_chemistry_sample_info_id": (
        NMA_MajorChemistry,
        "chemistry_sample_info_id",
    ),
    "ix_nma_minortracechemistry_chemistry_sample_info_id": (
        NMA_MinorTraceChemistry,
        "chemistry_sample_info_id",
    ),
    "ix_nma_radionuclides_chemistry_sample_info_id": (
        NMA_Radionuclides,
        "chemistry_sample_info_id",
    ),
    "ix_nma_chemistry_sampleinfo_thing_id": (NMA_Chemistry_SampleInfo, "thing_id"),
    "ix_location_thing_association_thing_id": (
        LocationThingAssociation,
        "thing_id",
    ),
}

# Each index's table and first key column, as the catalog records them.
_INDEXED = text("""
    SELECT ix.relname AS index, t.relname AS table, a.attname AS column
    FROM pg_index i
    JOIN pg_class t ON t.oid = i.indrelid
    JOIN pg_class ix ON ix.oid = i.indexrelid
    JOIN pg_attribute a ON a.attrelid = t.oid AND a.attnum = i.indkey[0]
    WHERE ix.relname = ANY(:names)
    """)


@pytest.mark.parametrize("index_name", sorted(INDEXES))
def test_index_exists_on_its_table_and_column(index_name):
    model, column = INDEXES[index_name]
    with session_ctx() as session:
        row = session.execute(_INDEXED, {"names": [index_name]}).one_or_none()

    assert row is not None, f"{index_name} is missing from the database"
    assert (row.table, row.column) == (model.__tablename__, column)


@pytest.mark.parametrize("index_name", sorted(INDEXES))
def test_model_declares_the_index(index_name):
    model, column = INDEXES[index_name]
    declared = {
        index.name: [c.name for c in index.columns] for index in model.__table__.indexes
    }

    assert declared.get(index_name) == [column], (
        f"{model.__name__} does not declare {index_name} on {column}; "
        "autogenerate would propose dropping it"
    )
