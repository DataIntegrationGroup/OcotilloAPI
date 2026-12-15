"""index the per-well lookups behind the water_chemistry EDR collection

`ogc_water_chemistry` / `ogc_internal_water_chemistry` (04d4b3a71a68) are plain
views: a UNION ALL of NMA_MajorChemistry, NMA_MinorTraceChemistry,
NMA_Radionuclides and NMA_FieldParameters, each joined to
NMA_Chemistry_SampleInfo -> thing -> location_thing_association -> location.
A `locations/{id}` request filters on thing_id, which reaches every branch, but
three of the four readings tables have no index on the column that links a
reading to its sample -- Postgres does not index foreign keys on its own -- so
each finds one well's handful of samples by reading the whole table.

Measured on staging, `locations/{id}` for one well (14 samples, 1 136
readings), 1 568 ms total:

    Seq Scan on NMA_MinorTraceChemistry   103 457 rows   638 ms  (branch 765 ms)
    Seq Scan on NMA_MajorChemistry         68 247 rows   547 ms  (branch 602 ms)
    NMA_FieldParameters, index scan on chemistry_sample_info_id    (branch  38 ms)
    Seq Scan on NMA_Chemistry_SampleInfo   10 289 rows   12-21 ms, once per branch
    Seq Scan on location_thing_association 11 271 rows   13-18 ms, once per branch

NMA_FieldParameters shows what an index buys: it keeps
`FieldParameters$ChemistrySampleInfoFieldParameters` on chemistry_sample_info_id.
The others lost theirs in 3cb924ca51fd (refactor NMA tables to integer PKs),
which dropped the legacy SamplePtID indexes on NMA_MajorChemistry and
NMA_Radionuclides and recreated only FieldParameters' on the new integer FK.
NMA_MinorTraceChemistry never had one.

The thing_id indexes serve the per-branch lookups of a well's samples and of
its current location; the manual-waterlevels views use the same
location_thing_association subquery, so they benefit too.

The three chemistry_sample_info_id indexes also serve the ON DELETE CASCADE
from NMA_Chemistry_SampleInfo, which today scans each child table per deleted
sample.

Not included, deliberately:

- No index on TRIM(analyte). The parameter-name filter is applied inside the
  scan and is cheap; with these indexes it runs over one well's rows only.
- No change to the views. With these indexes each branch's joins become index
  lookups; restructuring the SQL is a separate, optional change.
- Plain CREATE INDEX, not CONCURRENTLY, which cannot run inside alembic's
  transaction. The largest table is about 100k rows, so the write lock is brief.

Revision ID: 1c2af6c27829
Revises: a7ee91cd499a
Create Date: 2026-12-15 00:00:00.000000
"""

from typing import Sequence, Union

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "1c2af6c27829"
down_revision: Union[str, Sequence[str], None] = "a7ee91cd499a"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# Declare the same names on the models (see the note at the end), or
# `alembic revision --autogenerate` will propose dropping them.
INDEXES = [
    (
        "ix_nma_majorchemistry_chemistry_sample_info_id",
        "NMA_MajorChemistry",
        ["chemistry_sample_info_id"],
    ),
    (
        "ix_nma_minortracechemistry_chemistry_sample_info_id",
        "NMA_MinorTraceChemistry",
        ["chemistry_sample_info_id"],
    ),
    (
        "ix_nma_radionuclides_chemistry_sample_info_id",
        "NMA_Radionuclides",
        ["chemistry_sample_info_id"],
    ),
    (
        "ix_nma_chemistry_sampleinfo_thing_id",
        "NMA_Chemistry_SampleInfo",
        ["thing_id"],
    ),
    (
        "ix_location_thing_association_thing_id",
        "location_thing_association",
        ["thing_id"],
    ),
]


def upgrade() -> None:
    for index_name, table_name, columns in INDEXES:
        op.create_index(
            index_name,
            table_name,
            columns,
            unique=False,
            if_not_exists=True,
        )


def downgrade() -> None:
    for index_name, table_name, _columns in INDEXES:
        op.drop_index(index_name, table_name=table_name, if_exists=True)


# ---------------------------------------------------------------------------
# Not part of the migration -- the matching model changes, so autogenerate
# stays in step (the pattern db/group.py:85 uses):
#
#   db/nma_legacy.py
#     NMA_MajorChemistry.chemistry_sample_info_id       -> index=True, or
#     NMA_MinorTraceChemistry.chemistry_sample_info_id     Index(<name above>,
#     NMA_Radionuclides.chemistry_sample_info_id           "chemistry_sample_info_id")
#     NMA_Chemistry_SampleInfo.thing_id                    in __table_args__
#
#   db/location.py
#     LocationThingAssociation.thing_id                 -> same
#
# Explicit Index(...) entries are safer than index=True: index=True names the
# index ix_<tablename>_<column> with the table's own casing
# (ix_NMA_MajorChemistry_...), which would not match the names above.
#
# Plus a test asserting the five indexes exist after upgrade (pg_indexes),
# like tests/test_ogc_matview_spatial_indexes.py does for the GiST indexes.
