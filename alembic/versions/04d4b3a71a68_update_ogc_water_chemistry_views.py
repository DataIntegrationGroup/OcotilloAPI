"""create ogc_water_chemistry and its internal mirror

Backs the ``water_chemistry`` OGC API - EDR collection
(``docs/ogc-waterchemistry-data-contract.md``), served by
``core.edr_provider.StationEDRProvider``. One row per water chemistry analysis
reading, with:

* station columns: ``id``, ``thing_id``, ``name``, ``thing_type``,
  ``longitude``, ``latitude``;
* the independent axis: ``collection_date``;
* parameter columns, named by the collection's ``parameter_columns`` config:
  - ``observation_parameter_name/value/unit symbol/label`` (the observed parameter name, value, and its unit)
  - ``observation_qualifier_name/value`` (the observed analyte's qualifier and its value);
* station properties, repeated on each of the well's readings so /locations
  needs one query: ``ground_surface_elevation`` (+ units, vertical datum),
  ``well_depth`` (+ units), and the jsonb ``geologic_formation`` and
  ``alternate_ids``.

A reading with a null value is still published when it has a reason.

Each well's current location comes from a ``DISTINCT ON (thing_id)``
subquery over ``location_thing_association``, not a ``JOIN LATERAL``. The
subquery never refers to the outer query, so each time the view is queried
Postgres evaluates it once, keeps the one-row-per-well result in memory
(typically as a hash table), and joins every reading against it. The result
acts like a temporary table that lasts until the query finishes; nothing is
stored between queries. A ``LATERAL`` subquery depends on ``t.id``, so it
reruns for every reading unless Memoize caches it. Do not add ``LIMIT 1`` to
the subquery: the limit applies to the whole result, not to each well, so
only one well would survive the inner join.

``ogc_water_chemistry`` publishes only public readings of public wells,
and only public alternate ids. ``ogc_internal_water_chemistry`` is the
same query without those release filters, for the internal pygeoapi mount.

The older ``ogc_water_chemistry`` / ``ogc_internal_water_chemistry`` materialized
views are removed due to name conflicts.

Revision ID: 04d4b3a71a68
Revises: 469c72f7c334
Create Date: 2026-12-07 09:03:04.697433
"""

import importlib.util
from pathlib import Path
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = "04d4b3a71a68"
down_revision: Union[str, Sequence[str], None] = "469c72f7c334"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

PUBLIC_VIEW_NAME: str = "ogc_water_chemistry"
INTERNAL_VIEW_NAME: str = "ogc_internal_water_chemistry"
# Each entry gives SQL expressions, not bare column names, because the
# legacy tables differ: MajorChemistry, Radionuclides and FieldParameters use
# quoted mixed-case columns, MinorTraceChemistry uses lowercase ones, and
# FieldParameters has no qualifier column at all. `o` is the table's alias.
TABLES: list[dict] = [
    {
        "table_name": "NMA_MajorChemistry",
        "analyte": 'o."Analyte"',
        "value": 'o."SampleValue"',
        "units": 'o."Units"',
        "qualifier": 'o."Symbol"',
        "analysis_date": 'o."AnalysisDate"',
    },
    {
        "table_name": "NMA_MinorTraceChemistry",
        "analyte": 'o."analyte"',
        "value": 'o."sample_value"',
        "units": 'o."units"',
        "qualifier": 'o."symbol"',
        "analysis_date": 'o."analysis_date"',
    },
    {
        "table_name": "NMA_Radionuclides",
        "analyte": 'o."Analyte"',
        "value": 'o."SampleValue"',
        "units": 'o."Units"',
        "qualifier": 'o."Symbol"',
        "analysis_date": 'o."AnalysisDate"',
    },
    {
        "table_name": "NMA_FieldParameters",
        "analyte": 'o."FieldParameter"',
        "value": 'o."SampleValue"',
        "units": 'o."Units"',
        # No qualifier column; ::text keeps the UNION ALL column typed.
        "qualifier": "NULL::text",
        "analysis_date": "NULL::date",
    },
]

# Visually identical, but different characters. The legacy data uses both.
MICRO_SIGN = "\u00b5"  # µ  U+00B5 MICRO SIGN
GREEK_MU = "\u03bc"  # μ  U+03BC GREEK SMALL LETTER MU


def create_select_statement_for_union(
    table_name: str,
    analyte: str,
    value: str,
    units: str,
    qualifier: str,
    public_only: bool,
) -> str:
    """
    Create a SQL string for each table used to create the water chemistry union
    for the backing view. This is necessary because each table has essentially
    the same structure, though the data are found in different tables

    ``analyte``, ``value``, ``units`` and ``qualifier`` are SQL expressions
    over the table aliased ``o`` (see TABLES), so a table without a column can
    pass a literal such as ``NULL::text``.
    """
    reading_filter = (
        "csi.\"PublicRelease\" IS NOT FALSE AND t.release_status = 'public' AND"
        if public_only
        else ""
    )
    alternate_id_filter = "WHERE il.release_status = 'public'" if public_only else ""

    sql_string = f"""
        SELECT
            CONCAT('{table_name}', '-', o.id)              AS id,

            -- independent axis
            csi."CollectionDate"                            AS collection_date,

            -- observation
            TRIM({analyte})                              AS observation_parameter_name,
            {value}                                AS observation_value,
            CASE {units}
                WHEN '°C' THEN 'deg C'
                WHEN '{MICRO_SIGN}S/cm' THEN 'uS/cm'
                WHEN '{GREEK_MU}S/cm' THEN 'uS/cm'
                WHEN 'pm' THEN 'per mil'
                
                ELSE {units}
            END                                            AS observation_units_symbol,
            CASE {units}
                WHEN '% diff' THEN 'percent difference'
                WHEN '{MICRO_SIGN}S/cm' THEN 'microsiemens per centimeter'
                WHEN '{GREEK_MU}S/cm' THEN 'microsiemens per centimeter'
                WHEN '°C' THEN 'degrees Celsius'
                WHEN 'deg C' THEN 'degrees Celsius'
                WHEN 'epm' THEN 'equivalents per milliliter'
                WHEN 'mg/L' THEN 'milligrams per liter'
                WHEN 'mV' THEN 'millivolts'
                WHEN 'pCi/L' THEN 'picocuries per liter'
                WHEN 'pH' THEN 'pH units'
                WHEN 'pm' THEN 'per mil (o/oo) or parts per thousand'
                WHEN 'pmc' THEN 'percent modern carbon'
                WHEN 'TU' THEN 'Tritium units'
                WHEN 'uS/cm' THEN 'microsiemens per centimeter'
                WHEN 'yrs' THEN 'years'
                ELSE {units}
            END                                            AS observation_units_label,

            -- observation qualifiers
            CONCAT(TRIM({analyte}), ' qualifier')                AS observation_qualifier_name,
            CASE NULLIF(TRIM({qualifier}), '')
                WHEN '>' THEN 'Greater than the reported value'
                WHEN '<' THEN 'Non-detect, below the reporting limit'
                ELSE NULLIF(TRIM({qualifier}), '')
            END                                            AS observation_qualifier_value,

            -- station columns
            t.id                                           AS thing_id,
            t.name                                         AS name,
            t.thing_type                                   AS site_type,
            ST_X(l.point)                                  AS longitude,
            ST_Y(l.point)                                  AS latitude,

            -- station properties, repeated on each of the well's readings
            l.elevation                                    AS ground_surface_elevation,
            'm'                                            AS ground_surface_elevation_units,
            'NAVD88'                                       AS vertical_datum,
            t.well_depth                                   AS well_depth,
            'ft'                                           AS well_depth_units,
            CASE WHEN t.formation_completion_code IS NOT NULL THEN
                jsonb_build_object(
                    'code',        t.formation_completion_code,
                    'description', lt.definition)
            END                                            AS geologic_formation,
            COALESCE(ids.alternate_ids, '[]'::jsonb)       AS alternate_ids

            -- backward compatible columns for legacy clients
            csi.id                                         AS sample_id,
            t.release_status                               AS release_status

            FROM "{table_name}" o
            
            JOIN "NMA_Chemistry_SampleInfo" csi ON csi.id = o.chemistry_sample_info_id
            JOIN thing t ON t.id = csi.thing_id

            -- select the most recent location for the well
            JOIN (
                SELECT DISTINCT ON (thing_id) thing_id, location_id
                FROM location_thing_association
                WHERE effective_end IS NULL
                ORDER BY thing_id, effective_start DESC, location_id DESC
            ) lta ON lta.thing_id = t.id
            JOIN location l ON l.id = lta.location_id
            LEFT JOIN lexicon_term lt ON lt.term = t.formation_completion_code
            LEFT JOIN (
                -- aggregated once per well, not once per reading
                SELECT il.thing_id,
                        jsonb_agg(
                            jsonb_build_object(
                                'id',           il.alternate_id,
                                'relation',     il.relation,
                                'organization', il.alternate_organization)
                            ORDER BY il.id) AS alternate_ids
                FROM thing_id_link il
                {alternate_id_filter}
                GROUP BY il.thing_id
            ) ids ON ids.thing_id = t.id

            WHERE {reading_filter} (
                csi."CollectionDate" IS NOT NULL
                AND NULLIF(TRIM({analyte}), '') IS NOT NULL
                AND (
                    {value} IS NOT NULL
                    OR NULLIF(TRIM({qualifier}), '') IS NOT NULL
                )
            )
        """

    return sql_string


def upgrade() -> None:
    """Upgrade schema by dropping previous materialized views and creating new views (not materialized)."""
    for view_name, public_only in [
        (PUBLIC_VIEW_NAME, True),
        (INTERNAL_VIEW_NAME, False),
    ]:
        op.execute(sa.text(f"DROP MATERIALIZED VIEW IF EXISTS {view_name}"))

        sql_strings = []

        for table in TABLES:
            sql_string_for_table = create_select_statement_for_union(
                table_name=table["table_name"],
                analyte=table["analyte"],
                value=table["value"],
                units=table["units"],
                qualifier=table["qualifier"],
                public_only=public_only,
            )
            sql_strings.append(sql_string_for_table)

        full_sql_string = " UNION ALL ".join(sql_strings)
        op.execute(sa.text(f"CREATE VIEW {view_name} AS {full_sql_string}"))


def downgrade() -> None:
    """Downgrade schema by dropping the current views and creating legacy materialized views."""
    # Drop the plain views first: 469c72f7c334 only runs DROP MATERIALIZED
    # VIEW IF EXISTS, which errors when a plain view holds the name.
    for name in [PUBLIC_VIEW_NAME, INTERNAL_VIEW_NAME]:
        op.execute(sa.text(f"DROP VIEW IF EXISTS {name}"))

    # Import 469c72f7c334, which builds the materialized views this replaces.
    # Rebuilt on downgrade. Loaded from its file rather than copied, so the
    # restored views cannot drift from it.
    previous_revision = "469c72f7c334_add_name_to_water_chemistry_views.py"
    path = Path(__file__).with_name(previous_revision)
    if not path.exists():
        raise RuntimeError(
            "Cannot restore the water-chemistry materialized views: "
            f"{previous_revision} is missing from alembic/versions."
        )
    spec = importlib.util.spec_from_file_location("_chemistry_views_with_name", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.upgrade()
