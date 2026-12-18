"""The water_chemistry OGC API - EDR collection and its backing views.

These tests hold the collection to docs/ogc-waterchemistry-data-contract.md.
The EDR tests drive /ogcapi and /ogcapi-internal through the TestClient and
compare the parameters they publish with the contract's own ``parameters``
block, which is the source of truth for labels, descriptions, units and
qualifier categories. The view tests read ogc_water_chemistry and
ogc_internal_water_chemistry (alembic 04d4b3a71a68) directly.

For the EDR collection, the rules worth protecting are:

- every analyte is its own parameter, and each has an ``<analyte> qualifier``
  parameter with the contract's categories and no unit;
- an analyte no sample was analyzed for on a date is published as a null
  value with the qualifier "Not analyzed on this date", while a measured
  value with no qualifier keeps a null qualifier. This is decided per date,
  not per sample, and fills gaps only between the analytes in the response:
  a date with no requested analyte is left off the t axis;
- unit symbols and labels come from the view's symbol and label columns, and
  a parameter without a unit has no ``unit`` member at all;
- ``?parameter-name=<analyte>`` does not bring its qualifier along.

For the views, the rules worth protecting are:

- only readings of public wells (thing.release_status = 'public'), with
  public alternate ids, are published in ogc_water_chemistry -- a sample's
  legacy PublicRelease flag plays no part; ogc_internal_water_chemistry
  carries everything;
- readings come from all four legacy tables -- NMA_MajorChemistry,
  NMA_MinorTraceChemistry, NMA_Radionuclides and NMA_FieldParameters -- with
  ids that stay unique across them;
- a reading is published only with an analyte name and a collection date, and
  a null value only with a qualifier;
- legacy symbols and unit spellings are mapped to the contract's wording.
"""

import json
import logging
from datetime import date, datetime
from functools import cache
from importlib.util import find_spec
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import object_session

from alembic import command

from core.dependencies import (
    admin_function,
    amp_admin_function,
    amp_editor_function,
    amp_viewer_function,
    editor_function,
    viewer_function,
)
from db import Location, LocationThingAssociation, ThingIdLink
from db.engine import engine, session_ctx
from tests import override_authentication
from tests.conftest import _alembic_config

pytestmark = pytest.mark.skipif(
    find_spec("pygeoapi") is None,
    reason="pygeoapi is not installed in this environment",
)

PUBLIC_VIEW = "ogc_water_chemistry"
INTERNAL_VIEW = "ogc_internal_water_chemistry"
VIEWS = (PUBLIC_VIEW, INTERNAL_VIEW)

# The view's spellings, matching the contract's qualifier categories.
NON_DETECT = "Non-detect, below the detection limit"
GREATER_THAN = "Greater than the reported value"
# Filled in by the provider, never stored: the sample has no reading at all.
NOT_ANALYZED = "Not analyzed on this date"

MICRO_SIGN = "µ"  # µ  U+00B5 MICRO SIGN
GREEK_MU = "μ"  # μ  U+03BC GREEK SMALL LETTER MU

# Each legacy table's (analyte, value, units, qualifier) columns. They differ
# in case, and NMA_FieldParameters has no qualifier column.
LEGACY_COLUMNS = {
    "NMA_MajorChemistry": ("Analyte", "SampleValue", "Units", "Symbol"),
    "NMA_MinorTraceChemistry": ("analyte", "sample_value", "units", "symbol"),
    "NMA_Radionuclides": ("Analyte", "SampleValue", "Units", "Symbol"),
    "NMA_FieldParameters": ("FieldParameter", "SampleValue", "Units", None),
}
LEGACY_TABLES = tuple(LEGACY_COLUMNS)


# ------------------------------------------------------------------ helpers
def _insert_reading(
    session,
    table: str,
    sample_id: int,
    analyte: str | None,
    value: float | None,
    units: str | None = "mg/L",
    qualifier: str | None = None,
) -> str:
    """Insert one legacy reading and return its id in the views.

    Raw SQL rather than the ORM: NMA_MajorChemistry and NMA_Radionuclides
    give SampleValue a server default of 0, and the tests need a null value to
    stay null.
    """
    analyte_col, value_col, units_col, qualifier_col = LEGACY_COLUMNS[table]
    columns = [
        "chemistry_sample_info_id",
        '"nma_SamplePointID"',
        f'"{analyte_col}"',
        f'"{value_col}"',
        f'"{units_col}"',
    ]
    params = {
        "sample_id": sample_id,
        "point_id": "TW-0001A",
        "analyte": analyte,
        "value": value,
        "units": units,
    }
    if qualifier_col is not None:
        columns.append(f'"{qualifier_col}"')
        params["qualifier"] = qualifier
    elif qualifier is not None:
        raise ValueError(f"{table} has no qualifier column")

    placeholders = ", ".join(f":{name}" for name in params)
    reading_id = session.execute(
        text(
            f'INSERT INTO "{table}" ({", ".join(columns)}) '
            f"VALUES ({placeholders}) RETURNING id"
        ),
        params,
    ).scalar_one()
    session.commit()
    return f"{table}-{reading_id}"


def _rows(view: str, thing_id: int) -> list[dict]:
    """Every row of ``view`` for one well."""
    with session_ctx() as session:
        return [
            dict(row)
            for row in session.execute(
                text(f"SELECT * FROM {view} WHERE thing_id = :tid ORDER BY id"),
                {"tid": thing_id},
            ).mappings()
        ]


def _row(view: str, view_id: str) -> dict | None:
    """One row of ``view`` by its id, or None if the view leaves it out."""
    with session_ctx() as session:
        row = (
            session.execute(
                text(f"SELECT * FROM {view} WHERE id = :vid"), {"vid": view_id}
            )
            .mappings()
            .one_or_none()
        )
        return dict(row) if row is not None else None


# ----------------------------------------------------------------- fixtures
@pytest.fixture()
def make_sample(water_well_thing):
    """Factory for NMA_Chemistry_SampleInfo rows on the test well.

    Defaults to a sample with a collection date and PublicRelease = TRUE
    (the views ignore the flag; it is settable to prove that). Deleting the samples
    afterwards cascades to their readings in all four legacy tables.
    """
    sample_ids = []

    def _make(
        collection_date: date | None = datetime(2024, 5, 1),
        public_release: bool | None = True,
        thing_id: int | None = None,
    ) -> int:
        with session_ctx() as session:
            sample_id = session.execute(
                text(
                    'INSERT INTO "NMA_Chemistry_SampleInfo" '
                    '(thing_id, "nma_SamplePointID", "CollectionDate", "PublicRelease") '
                    "VALUES (:tid, 'TW-0001A', :collected, :public) RETURNING id"
                ),
                {
                    "tid": thing_id or water_well_thing.id,
                    "collected": collection_date,
                    "public": public_release,
                },
            ).scalar_one()
            session.commit()
        sample_ids.append(sample_id)
        return sample_id

    yield _make

    with session_ctx() as session:
        session.execute(
            text('DELETE FROM "NMA_Chemistry_SampleInfo" WHERE id = ANY(:ids)'),
            {"ids": sample_ids},
        )
        session.commit()


@pytest.fixture()
def chemistry_sample(make_sample):
    """A sample, collected 2024-05-01, on the public test well."""
    return make_sample()


@pytest.fixture()
def legacy_readings(chemistry_sample):
    """One publishable reading in each of the four legacy tables.

    Returns the view id of each reading, keyed by its legacy table.
    """
    with session_ctx() as session:
        return {
            "NMA_MajorChemistry": _insert_reading(
                session, "NMA_MajorChemistry", chemistry_sample, "Ca", 52.1, "mg/L"
            ),
            "NMA_MinorTraceChemistry": _insert_reading(
                session,
                "NMA_MinorTraceChemistry",
                chemistry_sample,
                "As",
                0.001,
                "mg/L",
                qualifier="<",
            ),
            "NMA_Radionuclides": _insert_reading(
                session, "NMA_Radionuclides", chemistry_sample, "GA", 3.2, "pCi/L"
            ),
            "NMA_FieldParameters": _insert_reading(
                session, "NMA_FieldParameters", chemistry_sample, "pHf", 7.4, "pH"
            ),
        }


# ------------------------------------------------------------ release gating
def test_ogc_water_chemistry_public_view(water_well_thing, legacy_readings):
    """A reading of a public well is published, with its well attached."""
    row = _row(PUBLIC_VIEW, legacy_readings["NMA_MajorChemistry"])

    assert row is not None
    assert row["thing_id"] == water_well_thing.id
    assert row["name"] == water_well_thing.name
    assert row["collection_date"] == date(2024, 5, 1)
    assert row["observation_parameter_name"] == "Ca"
    assert row["observation_value"] == 52.1
    assert row["longitude"] == pytest.approx(-107.949533)
    assert row["latitude"] == pytest.approx(33.809665)
    assert row["ground_surface_elevation"] == pytest.approx(2464.9)
    assert row["ground_surface_elevation_units"] == "m"
    assert row["vertical_datum"] == "NAVD88"
    assert row["well_depth"] == water_well_thing.well_depth
    assert row["well_depth_units"] == "ft"
    assert row["thing_type"] == water_well_thing.thing_type


# Every release_status lexicon term but "public". Only the well's status
# decides what is published; a sample's legacy PublicRelease flag is ignored.
NON_PUBLIC_STATUSES = [
    "draft",
    "provisional",
    "final",
    "published",
    "archived",
    "private",
]


@pytest.mark.parametrize("status", NON_PUBLIC_STATUSES)
def test_public_view_excludes_non_public_thing(
    status, water_well_thing, legacy_readings
):
    """A well that is not public publishes nothing; the internal view keeps it.

    "published" and "final" are not "public" either: the view compares the
    status to 'public' exactly.
    """
    with session_ctx() as session:
        session.execute(
            text("UPDATE thing SET release_status = :status WHERE id = :tid"),
            {"status": status, "tid": water_well_thing.id},
        )
        session.commit()

    assert _rows(PUBLIC_VIEW, water_well_thing.id) == []
    assert len(_rows(INTERNAL_VIEW, water_well_thing.id)) == len(legacy_readings)


@pytest.mark.parametrize(
    "public_release", [True, False, None], ids=["true", "false", "null"]
)
def test_public_view_ignores_sample_public_release(public_release, make_sample):
    """A public well publishes every sample, whatever its PublicRelease flag.

    The view used to also require ``PublicRelease IS NOT FALSE``. It now gates
    on the well's release_status alone, so a sample flagged FALSE on a public
    well is public; this pins that decision so changing it is deliberate.
    """
    sample_id = make_sample(public_release=public_release)
    with session_ctx() as session:
        view_id = _insert_reading(
            session, "NMA_MajorChemistry", sample_id, "Ca", 52.1, "mg/L"
        )

    assert _row(PUBLIC_VIEW, view_id) is not None
    assert _row(INTERNAL_VIEW, view_id) is not None


def test_public_view_excludes_non_public_alternate_ids(
    water_well_thing, thing_id_link, legacy_readings
):
    """Only public alternate ids are published; the internal view has all."""
    with session_ctx() as session:
        public_link = ThingIdLink(
            thing_id=water_well_thing.id,
            relation="same_as",
            alternate_id="PUBLIC-1",
            alternate_organization="NMBGMR",
            release_status="public",
        )
        session.add(public_link)
        session.commit()
        public_link_id = public_link.id

    try:
        view_id = legacy_readings["NMA_MajorChemistry"]
        public_ids = {a["id"] for a in _row(PUBLIC_VIEW, view_id)["alternate_ids"]}
        internal_ids = {a["id"] for a in _row(INTERNAL_VIEW, view_id)["alternate_ids"]}

        # thing_id_link (the fixture) is private
        assert public_ids == {"PUBLIC-1"}
        assert internal_ids == {"PUBLIC-1", thing_id_link.alternate_id}
    finally:
        with session_ctx() as session:
            session.execute(
                text("DELETE FROM thing_id_link WHERE id = :id"),
                {"id": public_link_id},
            )
            session.commit()


def test_ogc_water_chemistry_internal_view(water_well_thing, legacy_readings):
    """The internal view carries every reading the public view does."""
    public_ids = {row["id"] for row in _rows(PUBLIC_VIEW, water_well_thing.id)}
    internal_ids = {row["id"] for row in _rows(INTERNAL_VIEW, water_well_thing.id)}

    assert internal_ids == set(legacy_readings.values())
    assert public_ids == internal_ids


# ----------------------------------------------------------- union and ids
@pytest.mark.parametrize("view", VIEWS)
def test_view_includes_rows_from_all_four_tables(
    view, water_well_thing, legacy_readings
):
    """Each legacy table contributes its reading to both views."""
    rows = {row["id"]: row for row in _rows(view, water_well_thing.id)}

    for table, view_id in legacy_readings.items():
        assert view_id in rows, f"{table} reading missing from {view}"

    assert (
        rows[legacy_readings["NMA_MajorChemistry"]]["observation_parameter_name"]
        == "Ca"
    )
    assert (
        rows[legacy_readings["NMA_MinorTraceChemistry"]]["observation_parameter_name"]
        == "As"
    )
    assert (
        rows[legacy_readings["NMA_Radionuclides"]]["observation_parameter_name"] == "GA"
    )
    assert (
        rows[legacy_readings["NMA_FieldParameters"]]["observation_parameter_name"]
        == "pHf"
    )


def test_ids_are_unique_across_tables(legacy_readings):
    """Each table has its own id sequence, so the same id in two tables must
    still be two rows in the view."""
    with session_ctx() as session:
        duplicates = session.execute(
            text(f"SELECT id FROM {INTERNAL_VIEW} GROUP BY id HAVING COUNT(*) > 1")
        ).all()

    assert duplicates == []
    for table, view_id in legacy_readings.items():
        assert view_id.startswith(f"{table}-")


def test_field_parameter_rows_have_null_qualifier(legacy_readings):
    """NMA_FieldParameters has no qualifier column, so its qualifier is null."""
    row = _row(INTERNAL_VIEW, legacy_readings["NMA_FieldParameters"])

    assert row["observation_qualifier_name"] == "pHf qualifier"
    assert row["observation_qualifier_value"] is None


def test_field_parameter_row_without_value_is_excluded(chemistry_sample):
    """A field reading can never carry a qualifier, so no value means no row."""
    with session_ctx() as session:
        view_id = _insert_reading(
            session, "NMA_FieldParameters", chemistry_sample, "T", None, "°C"
        )

    for view in VIEWS:
        assert _row(view, view_id) is None


# ------------------------------------------------------- qualifiers and nulls
@pytest.mark.parametrize("table", LEGACY_TABLES)
def test_ogc_water_chemistry_view_qualifier_named_after_analyte(table, legacy_readings):
    """Each reading's qualifier parameter is named "<analyte> qualifier"."""
    row = _row(INTERNAL_VIEW, legacy_readings[table])

    assert row["observation_qualifier_name"] == (
        f"{row['observation_parameter_name']} qualifier"
    )


@pytest.mark.parametrize(
    "table", [t for t, cols in LEGACY_COLUMNS.items() if cols[3] is not None]
)
def test_null_observation_has_qualifier(table, chemistry_sample):
    """A null value is published when it carries a qualifier."""
    with session_ctx() as session:
        view_id = _insert_reading(
            session, table, chemistry_sample, "Ca", None, "mg/L", qualifier="<"
        )

    row = _row(INTERNAL_VIEW, view_id)
    assert row is not None
    assert row["observation_value"] is None
    assert row["observation_qualifier_value"] == NON_DETECT


@pytest.mark.parametrize(
    "qualifier", [None, "", "   "], ids=["null", "empty", "spaces"]
)
@pytest.mark.parametrize(
    "table", [t for t, cols in LEGACY_COLUMNS.items() if cols[3] is not None]
)
def test_ogc_water_chemistry_view_has_no_null_observation_and_null_qualifier(
    table, qualifier, chemistry_sample
):
    """A null value with no qualifier -- null or blank -- has no reason to be
    published, and neither view publishes it."""
    with session_ctx() as session:
        view_id = _insert_reading(
            session, table, chemistry_sample, "Ca", None, "mg/L", qualifier=qualifier
        )

    for view in VIEWS:
        assert _row(view, view_id) is None

    with session_ctx() as session:
        leaked = session.execute(
            text(
                f"SELECT id FROM {INTERNAL_VIEW} "
                "WHERE observation_value IS NULL "
                "AND observation_qualifier_value IS NULL"
            )
        ).all()
    assert leaked == []


@pytest.mark.parametrize(
    "symbol, expected",
    [
        ("<", NON_DETECT),
        (" < ", NON_DETECT),
        (">", GREATER_THAN),
    ],
    ids=["less-than", "less-than-padded", "greater-than"],
)
def test_ogc_water_chemistry_view_maps_qualifiers_correctly(
    symbol, expected, chemistry_sample
):
    """Legacy symbols are published as the contract's qualifier categories."""
    with session_ctx() as session:
        view_id = _insert_reading(
            session,
            "NMA_MinorTraceChemistry",
            chemistry_sample,
            "As",
            0.001,
            "mg/L",
            qualifier=symbol,
        )

    assert _row(INTERNAL_VIEW, view_id)["observation_qualifier_value"] == expected


@pytest.mark.parametrize("qualifier", ["", "   "], ids=["empty", "spaces"])
def test_blank_qualifier_is_null(qualifier, chemistry_sample):
    """A blank symbol on a reading with a value is published as null, not ''."""
    with session_ctx() as session:
        view_id = _insert_reading(
            session,
            "NMA_MajorChemistry",
            chemistry_sample,
            "Ca",
            52.1,
            "mg/L",
            qualifier=qualifier,
        )

    row = _row(INTERNAL_VIEW, view_id)
    assert row is not None
    assert row["observation_qualifier_value"] is None


def test_unknown_qualifier_passes_through(chemistry_sample):
    """A symbol the view does not map (legacy has one "M") is published as-is."""
    with session_ctx() as session:
        view_id = _insert_reading(
            session,
            "NMA_MinorTraceChemistry",
            chemistry_sample,
            "Co",
            0.0005,
            "mg/L",
            qualifier="M",
        )

    assert _row(INTERNAL_VIEW, view_id)["observation_qualifier_value"] == "M"


# ------------------------------------------------------- names, dates, units
@pytest.mark.parametrize("analyte", [None, "", "   "], ids=["null", "empty", "spaces"])
def test_ogc_water_chemistry_view_analytes_are_named(analyte, chemistry_sample):
    """A reading with no analyte name cannot be keyed to a parameter."""
    with session_ctx() as session:
        view_id = _insert_reading(
            session, "NMA_MajorChemistry", chemistry_sample, analyte, 52.1, "mg/L"
        )

    for view in VIEWS:
        assert _row(view, view_id) is None


@pytest.mark.parametrize("analyte", ["Q", " Q "], ids=["bare", "padded"])
def test_discharge_field_parameter_is_excluded(analyte, chemistry_sample):
    """Q (discharge) is not a contract parameter, so the views drop it --
    padded spellings included -- while the sample's other field parameters
    still publish."""
    with session_ctx() as session:
        q_id = _insert_reading(
            session, "NMA_FieldParameters", chemistry_sample, analyte, 12.5, "gpm"
        )
        ph_id = _insert_reading(
            session, "NMA_FieldParameters", chemistry_sample, "pHf", 7.2, "SU"
        )

    for view in VIEWS:
        assert _row(view, q_id) is None
        assert _row(view, ph_id) is not None


def test_analyte_name_is_trimmed(chemistry_sample):
    """Stray spaces around a legacy analyte would stop it matching its
    contract parameter, and would carry into the qualifier's name."""
    with session_ctx() as session:
        view_id = _insert_reading(
            session, "NMA_MajorChemistry", chemistry_sample, "  Ca ", 52.1, "mg/L"
        )

    row = _row(INTERNAL_VIEW, view_id)
    assert row["observation_parameter_name"] == "Ca"
    assert row["observation_qualifier_name"] == "Ca qualifier"


def test_ogc_water_chemistry_rows_have_collection_date(make_sample):
    """A sample with no collection date has no place on the time axis."""
    sample_id = make_sample(collection_date=None)
    with session_ctx() as session:
        view_id = _insert_reading(
            session, "NMA_MajorChemistry", sample_id, "Ca", 52.1, "mg/L"
        )

    for view in VIEWS:
        assert _row(view, view_id) is None


@pytest.mark.parametrize("view", VIEWS)
def test_collection_date_is_a_date(view, make_sample):
    """The t axis is per date (see the contract's "Not analyzed on this
    date"), so the view casts CollectionDate to a date, dropping any time
    of day it carries."""
    sample_id = make_sample(collection_date=datetime(2024, 5, 1, 9, 30))
    with session_ctx() as session:
        view_id = _insert_reading(
            session, "NMA_MajorChemistry", sample_id, "Ca", 52.1, "mg/L"
        )

    collected = _row(view, view_id)["collection_date"]
    # datetime subclasses date, so check the exact type
    assert type(collected) is date
    assert collected == date(2024, 5, 1)


@pytest.mark.parametrize(
    "units, symbol, label",
    [
        ("mg/L", "mg/L", "milligrams per liter"),
        ("pCi/L", "pCi/L", "picocuries per liter"),
        ("°C", "deg C", "degrees Celsius"),
        ("deg C", "deg C", "degrees Celsius"),
        (f"{MICRO_SIGN}S/cm", "uS/cm", "microsiemens per centimeter"),
        (f"{GREEK_MU}S/cm", "uS/cm", "microsiemens per centimeter"),
        ("uS/cm", "uS/cm", "microsiemens per centimeter"),
        ("pm", "per mil", "per mil (o/oo) or parts per thousand"),
        ("pH", "pH", "pH units"),
        ("gpm", "gpm", "gpm"),
    ],
    ids=[
        "mg-per-L",
        "pCi-per-L",
        "degree-sign-C",
        "deg-C",
        "micro-sign",
        "greek-mu",
        "ascii-u",
        "per-mil",
        "pH",
        "unmapped-passes-through",
    ],
)
def test_observation_units_and_labels_correspond(
    units, symbol, label, chemistry_sample
):
    """Each legacy unit spelling is published as the contract's symbol and
    label; a spelling the view does not map passes through unchanged."""
    with session_ctx() as session:
        view_id = _insert_reading(
            session, "NMA_MajorChemistry", chemistry_sample, "Ca", 1.0, units
        )

    row = _row(INTERNAL_VIEW, view_id)
    assert row["observation_unit_symbol"] == symbol
    assert row["observation_unit_label"] == label


def test_micro_sign_and_greek_mu_both_normalize(chemistry_sample):
    """The two look identical; both must publish as the same symbol, so a
    parameter does not split into two units (the provider keeps only one)."""
    with session_ctx() as session:
        micro = _insert_reading(
            session,
            "NMA_FieldParameters",
            chemistry_sample,
            "CF",
            450.0,
            f"{MICRO_SIGN}S/cm",
        )
        mu = _insert_reading(
            session,
            "NMA_FieldParameters",
            chemistry_sample,
            "CF",
            460.0,
            f"{GREEK_MU}S/cm",
        )

    micro_row = _row(INTERNAL_VIEW, micro)
    mu_row = _row(INTERNAL_VIEW, mu)
    assert micro_row["observation_unit_symbol"] == mu_row["observation_unit_symbol"]
    assert micro_row["observation_unit_label"] == mu_row["observation_unit_label"]


# ------------------------------------------------------------- station data
@pytest.fixture()
def add_location(water_well_thing):
    """Factory: give the test well another location association.

    Removes the associations and locations it made afterwards, so the well
    goes back to its original location for the fixtures that tear it down.
    """
    made = []

    def _add(
        point: str,
        effective_start: str,
        effective_end: str | None = None,
    ) -> None:
        with session_ctx() as session:
            location = Location(point=point, elevation=1500.0, release_status="public")
            session.add(location)
            session.flush()
            association = LocationThingAssociation(
                location_id=location.id,
                thing_id=water_well_thing.id,
                effective_start=effective_start,
                effective_end=effective_end,
            )
            session.add(association)
            session.commit()
            made.append((association.id, location.id))

    yield _add

    with session_ctx() as session:
        for association_id, location_id in made:
            session.execute(
                text("DELETE FROM location_thing_association WHERE id = :id"),
                {"id": association_id},
            )
            session.execute(
                text("DELETE FROM location WHERE id = :id"), {"id": location_id}
            )
        session.commit()


def test_view_uses_current_location(add_location, legacy_readings):
    """A well that moved is published at its newest open-ended location.

    The test well's original association starts 2025-02-01 and never ends.
    """
    add_location("POINT(-106.5 34.1)", effective_start="2026-01-01T00:00:00Z")

    row = _row(INTERNAL_VIEW, legacy_readings["NMA_MajorChemistry"])
    assert row["longitude"] == pytest.approx(-106.5)
    assert row["latitude"] == pytest.approx(34.1)
    assert row["ground_surface_elevation"] == pytest.approx(1500.0)


def test_view_ignores_ended_location(add_location, legacy_readings):
    """A newer association that has ended is not the well's current location."""
    add_location(
        "POINT(-106.5 34.1)",
        effective_start="2026-01-01T00:00:00Z",
        effective_end="2026-06-01T00:00:00Z",
    )

    row = _row(INTERNAL_VIEW, legacy_readings["NMA_MajorChemistry"])
    assert row["longitude"] == pytest.approx(-107.949533)
    assert row["latitude"] == pytest.approx(33.809665)


def test_well_without_location_is_excluded(water_well_thing, legacy_readings):
    """The location join is inner: a well with no current location has no
    coordinates to publish, so its readings are left out."""
    assert len(_rows(INTERNAL_VIEW, water_well_thing.id)) == len(legacy_readings)

    with session_ctx() as session:
        session.execute(
            text(
                "UPDATE location_thing_association "
                "SET effective_end = '2025-03-01T00:00:00Z' WHERE thing_id = :tid"
            ),
            {"tid": water_well_thing.id},
        )
        session.commit()

    try:
        for view in VIEWS:
            assert _rows(view, water_well_thing.id) == []
    finally:
        with session_ctx() as session:
            session.execute(
                text(
                    "UPDATE location_thing_association "
                    "SET effective_end = NULL WHERE thing_id = :tid"
                ),
                {"tid": water_well_thing.id},
            )
            session.commit()


def test_geologic_formation_has_code_and_description(water_well_thing, legacy_readings):
    """The formation is published as {code, description}, the description
    coming from the formation's lexicon term."""
    with session_ctx() as session:
        definition = session.execute(
            text("SELECT definition FROM lexicon_term WHERE term = :code"),
            {"code": water_well_thing.formation_completion_code},
        ).scalar_one_or_none()

    row = _row(INTERNAL_VIEW, legacy_readings["NMA_MajorChemistry"])
    assert row["geologic_formation"] == {
        "code": water_well_thing.formation_completion_code,
        "description": definition,
    }


def test_geologic_formation_null_when_no_code(water_well_thing, legacy_readings):
    """A well with no formation code publishes a null formation, not
    {code: null, description: null}."""
    with session_ctx() as session:
        session.execute(
            text("UPDATE thing SET formation_completion_code = NULL WHERE id = :tid"),
            {"tid": water_well_thing.id},
        )
        session.commit()

    row = _row(INTERNAL_VIEW, legacy_readings["NMA_MajorChemistry"])
    assert row["geologic_formation"] is None


# =========================================================================
# EDR COLLECTION: /ogcapi and /ogcapi-internal collections/water_chemistry
# =========================================================================
CONTRACT = (
    Path(__file__).resolve().parents[1] / "docs" / "ogc-waterchemistry-data-contract.md"
)
MOUNTS = ("/ogcapi", "/ogcapi-internal")
COLLECTION = "collections/water_chemistry"
QUALIFIER_CATEGORIES = {NON_DETECT, GREATER_THAN, NOT_ANALYZED}

FIRST_DATE = date(2024, 5, 1)
SECOND_DATE = date(2024, 6, 1)


@cache
def _contract_parameters() -> dict[str, dict]:
    """The contract's CoverageJSON ``parameters`` block, parsed.

    The block sits between the ``"parameters": {`` and ``"coverages": [``
    lines of the Time series example, and is valid JSON on its own -- unlike
    the coverages that follow it, which use placeholders. Reading it here
    keeps the contract, not a copy in this file, as what responses must match.
    """
    lines = CONTRACT.read_text().splitlines()
    start = next(i for i, line in enumerate(lines) if line.strip() == '"parameters": {')
    end = next(i for i, line in enumerate(lines) if line.strip() == '"coverages": [')
    block = "{" + "\n".join(lines[start:end]).rstrip().rstrip(",") + "}"
    return json.loads(block)["parameters"]


def _normalized(parameter: dict) -> dict:
    """``parameter`` with its categories sorted by id.

    CoverageJSON does not order categories, and the lexicon (which the
    provider reads them from) has no position column, so only the set is
    compared.
    """
    parameter = json.loads(json.dumps(parameter))
    categories = parameter.get("observedProperty", {}).get("categories")
    if categories is not None:
        categories.sort(key=lambda c: c["id"])
    return parameter


def _coverage_collection(client, mount: str, thing_id: int, **params) -> dict:
    """The CoverageCollection for one well, asserting it was found."""
    response = client.get(f"{mount}/{COLLECTION}/locations/{thing_id}", params=params)
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["type"] == "CoverageCollection"
    return data


def _only_coverage(data: dict, thing_id: int) -> dict:
    coverages = data["coverages"]
    assert [c["id"] for c in coverages] == [str(thing_id)]
    return coverages[0]


def _t_values(coverage: dict) -> list[date]:
    """The t axis as dates. date.fromisoformat rejects a string with a time
    in it, so this also checks the axis is formatted as plain dates
    (``2024-05-01``), as the collection's "date" axis type says."""
    return [date.fromisoformat(t) for t in coverage["domain"]["axes"]["t"]["values"]]


@pytest.fixture(scope="module")
def ogc_client(ogc_app):
    app = ogc_app
    for dependency in (
        admin_function,
        editor_function,
        amp_admin_function,
        amp_editor_function,
    ):
        app.dependency_overrides[dependency] = override_authentication(
            default={"name": "foobar", "sub": "1234567890"}
        )
    for dependency in (viewer_function, amp_viewer_function):
        app.dependency_overrides[dependency] = override_authentication()

    with TestClient(app) as client:
        yield client

    app.dependency_overrides = {}


@pytest.fixture()
def two_samples(make_sample):
    """Two samples from the test well, a month apart.

    The first was analyzed for Ca, Mg and As (As a non-detect); the second
    for Ca alone, so Mg and As were not analyzed on its date. Ca's readings carry no
    qualifier.
    """
    first = make_sample(collection_date=FIRST_DATE)
    second = make_sample(collection_date=SECOND_DATE)
    with session_ctx() as session:
        _insert_reading(session, "NMA_MajorChemistry", first, "Ca", 52.1, "mg/L")
        _insert_reading(session, "NMA_MajorChemistry", first, "Mg", 10.3, "mg/L")
        _insert_reading(
            session,
            "NMA_MinorTraceChemistry",
            first,
            "As",
            0.001,
            "mg/L",
            qualifier="<",
        )
        _insert_reading(session, "NMA_MajorChemistry", second, "Ca", 48.0, "mg/L")
    return {"first": first, "second": second}


# ------------------------------------------------------------------ shapes
@pytest.mark.parametrize("mount", MOUNTS)
def test_water_chemistry_feature_collection_shape(
    ogc_client, mount, location, water_well_thing, thing_id_link, legacy_readings
):
    """/locations lists the well once, with the contract's station properties."""
    with session_ctx() as session:
        # The fixture's link is private; only public links reach /ogcapi.
        session.execute(
            text("UPDATE thing_id_link SET release_status = 'public' WHERE id = :lid"),
            {"lid": thing_id_link.id},
        )
        session.commit()
        formation_description = session.execute(
            text("SELECT definition FROM lexicon_term WHERE term = :code"),
            {"code": water_well_thing.formation_completion_code},
        ).scalar_one()

    response = ogc_client.get(f"{mount}/{COLLECTION}/locations")
    assert response.status_code == 200

    data = response.json()
    assert data["type"] == "FeatureCollection"
    # Other wells may carry chemistry; this well appears exactly once.
    features = [f for f in data["features"] if f["id"] == water_well_thing.id]
    assert len(features) == 1

    feature = features[0]
    assert feature["type"] == "Feature"
    # Feature ids are ints; coverage ids are strings.
    assert isinstance(feature["id"], int)

    geometry = feature["geometry"]
    assert geometry["type"] == "Point"
    latitude, longitude = location.latlon
    assert geometry["coordinates"] == pytest.approx([longitude, latitude])

    assert feature["properties"] == {
        "name": water_well_thing.name,
        "ground_surface_elevation": pytest.approx(location.elevation),
        "ground_surface_elevation_units": "m",
        "vertical_datum": "NAVD88",
        "well_depth": water_well_thing.well_depth,
        "well_depth_units": "ft",
        "thing_type": water_well_thing.thing_type,
        "geologic_formation": {
            "code": water_well_thing.formation_completion_code,
            "description": formation_description,
        },
        "alternate_ids": [
            {
                "id": thing_id_link.alternate_id,
                "relation": thing_id_link.relation,
                "organization": thing_id_link.alternate_organization,
            }
        ],
    }


@pytest.mark.parametrize("mount", MOUNTS)
def test_water_chemistry_coverage_collection_shape(
    ogc_client, mount, location, water_well_thing, two_samples
):
    """One PointSeries coverage per well, on the samples' collection dates,
    with every range as long as the t axis."""
    data = _coverage_collection(ogc_client, mount, water_well_thing.id)
    assert data["domainType"] == "PointSeries"

    coverage = _only_coverage(data, water_well_thing.id)
    assert coverage["type"] == "Coverage"

    domain = coverage["domain"]
    assert domain["type"] == "Domain"
    assert domain["domainType"] == "PointSeries"

    latitude, longitude = location.latlon
    axes = domain["axes"]
    assert axes["x"]["values"] == pytest.approx([longitude])
    assert axes["y"]["values"] == pytest.approx([latitude])
    assert _t_values(coverage) == [FIRST_DATE, SECOND_DATE]

    assert domain["referencing"] == [
        {
            "coordinates": ["x", "y"],
            "system": {
                "type": "GeographicCRS",
                "id": "http://www.opengis.net/def/crs/OGC/1.3/CRS84",
            },
        },
        {
            "coordinates": ["t"],
            "system": {"type": "TemporalRS", "calendar": "Gregorian"},
        },
    ]

    ranges = coverage["ranges"]
    assert sorted(ranges) == sorted(data["parameters"])
    for name, range_ in ranges.items():
        assert range_["type"] == "NdArray", name
        assert range_["axisNames"] == ["t"], name
        assert range_["shape"] == [2], name
        assert len(range_["values"]) == 2, name
        expected_type = "string" if name.endswith(" qualifier") else "float"
        assert range_["dataType"] == expected_type, name


# -------------------------------------------------------------- parameters
@pytest.mark.parametrize("mount", MOUNTS)
def test_each_analyte_is_its_own_parameter(
    ogc_client, mount, water_well_thing, two_samples
):
    """Ca, Mg and As each get a parameter and a range, alongside their
    qualifiers, and nothing else does."""
    data = _coverage_collection(ogc_client, mount, water_well_thing.id)
    expected = {"Ca", "Ca qualifier", "Mg", "Mg qualifier", "As", "As qualifier"}

    assert set(data["parameters"]) == expected
    assert set(_only_coverage(data, water_well_thing.id)["ranges"]) == expected


@pytest.mark.parametrize("mount", MOUNTS)
def test_each_analyte_has_a_qualifier_named_after_it(
    ogc_client, mount, water_well_thing, legacy_readings
):
    """Every analyte from all four tables has an ``<analyte> qualifier``
    parameter: categorical, keyed by its own name, and without a unit.

    NMA_FieldParameters has no qualifier column, yet pHf still gets one --
    every reading carries a qualifier, even when it is null.
    """
    data = _coverage_collection(ogc_client, mount, water_well_thing.id)
    parameters = data["parameters"]
    ranges = _only_coverage(data, water_well_thing.id)["ranges"]

    analytes = {name for name in parameters if not name.endswith(" qualifier")}
    assert analytes == {"Ca", "As", "GA", "pHf"}

    for analyte in analytes:
        name = f"{analyte} qualifier"
        assert name in parameters, f"{analyte} has no qualifier parameter"
        assert name in ranges, f"{analyte} has no qualifier range"

        qualifier = parameters[name]
        assert qualifier["type"] == "Parameter"
        assert qualifier["observedProperty"]["id"] == name
        assert "unit" not in qualifier, f"{name} is categorical; it has no unit"
        assert {c["id"] for c in qualifier["observedProperty"]["categories"]} == (
            QUALIFIER_CATEGORIES
        )


@pytest.mark.parametrize("mount", MOUNTS)
def test_qualifier_categories_have_id_and_label(
    ogc_client, mount, water_well_thing, legacy_readings
):
    """Each category is ``{"id": ..., "label": {"en": ...}}``, the label
    repeating the id, as in the contract."""
    data = _coverage_collection(ogc_client, mount, water_well_thing.id)
    categories = data["parameters"]["Ca qualifier"]["observedProperty"]["categories"]

    assert sorted(categories, key=lambda c: c["id"]) == sorted(
        ({"id": c, "label": {"en": c}} for c in QUALIFIER_CATEGORIES),
        key=lambda c: c["id"],
    )


@pytest.mark.parametrize("mount", MOUNTS)
@pytest.mark.parametrize("table", LEGACY_TABLES)
def test_parameters_match_contract(
    ogc_client, mount, table, water_well_thing, legacy_readings
):
    """Each published parameter -- analyte and qualifier, from every legacy
    table -- is exactly the contract's: description, observedProperty label,
    and unit symbol and label."""
    analyte = _row(INTERNAL_VIEW, legacy_readings[table])["observation_parameter_name"]
    data = _coverage_collection(ogc_client, mount, water_well_thing.id)
    contract = _contract_parameters()

    for name in (analyte, f"{analyte} qualifier"):
        assert name in contract, f"{name!r} is not a contract parameter"
        assert _normalized(data["parameters"][name]) == _normalized(contract[name])


@pytest.mark.parametrize("mount", MOUNTS)
def test_unit_symbol_and_label_differ(
    ogc_client, mount, water_well_thing, legacy_readings
):
    """The unit's label is spelled out; it is not the symbol repeated."""
    data = _coverage_collection(ogc_client, mount, water_well_thing.id)
    parameters = data["parameters"]

    assert parameters["Ca"]["unit"] == {
        "symbol": "mg/L",
        "label": {"en": "milligrams per liter"},
    }
    assert parameters["GA"]["unit"] == {
        "symbol": "pCi/L",
        "label": {"en": "picocuries per liter"},
    }
    assert parameters["pHf"]["unit"] == {
        "symbol": "pH",
        "label": {"en": "pH units"},
    }


@pytest.mark.parametrize("mount", MOUNTS)
def test_unitless_parameter_has_no_unit_member(
    ogc_client, mount, water_well_thing, chemistry_sample
):
    """A ratio has no unit. CoverageJSON lets ``unit`` be left out but never
    allows ``"symbol": null``, so the member must be absent."""
    with session_ctx() as session:
        _insert_reading(
            session,
            "NMA_MinorTraceChemistry",
            chemistry_sample,
            "Sr87:Sr86",
            0.7091,
            None,
        )

    data = _coverage_collection(ogc_client, mount, water_well_thing.id)
    ratio = data["parameters"]["Sr87:Sr86"]

    assert "unit" not in ratio
    assert _normalized(ratio) == _normalized(_contract_parameters()["Sr87:Sr86"])


# ------------------------------------------------------- values and gaps
@pytest.mark.parametrize("mount", MOUNTS)
def test_values_and_qualifiers_line_up(
    ogc_client, mount, water_well_thing, two_samples
):
    """A value and its qualifier share an index on the t axis; a measured
    value without a qualifier keeps a null qualifier, not "Not analyzed"."""
    coverage = _only_coverage(
        _coverage_collection(ogc_client, mount, water_well_thing.id),
        water_well_thing.id,
    )
    ranges = coverage["ranges"]

    assert ranges["Ca"]["values"] == [52.1, 48.0]
    assert ranges["Ca qualifier"]["values"] == [None, None]
    assert ranges["As"]["values"][0] == 0.001
    assert ranges["As qualifier"]["values"][0] == NON_DETECT


@pytest.mark.parametrize("mount", MOUNTS)
def test_analyte_missing_on_a_date_is_not_analyzed(
    ogc_client, mount, water_well_thing, two_samples
):
    """No sample on the second date has a Mg or As reading: each is
    published there as a null value whose qualifier says it was not
    analyzed on that date."""
    ranges = _only_coverage(
        _coverage_collection(ogc_client, mount, water_well_thing.id),
        water_well_thing.id,
    )["ranges"]

    assert ranges["Mg"]["values"] == [10.3, None]
    assert ranges["Mg qualifier"]["values"] == [None, NOT_ANALYZED]
    assert ranges["As"]["values"] == [0.001, None]
    assert ranges["As qualifier"]["values"] == [NON_DETECT, NOT_ANALYZED]


@pytest.mark.parametrize("mount", MOUNTS)
def test_not_analyzed_is_decided_per_date_not_per_sample(
    ogc_client, mount, water_well_thing, make_sample
):
    """Two samples collected on the same date share one t entry. One was
    analyzed for Ca and the other for Mg, so on that date both analytes
    have a value and neither is "Not analyzed on this date" -- even though
    each sample lacks the other's analyte."""
    ca_sample = make_sample(collection_date=FIRST_DATE)
    mg_sample = make_sample(collection_date=FIRST_DATE)
    with session_ctx() as session:
        _insert_reading(session, "NMA_MajorChemistry", ca_sample, "Ca", 52.1, "mg/L")
        _insert_reading(session, "NMA_MajorChemistry", mg_sample, "Mg", 10.3, "mg/L")

    coverage = _only_coverage(
        _coverage_collection(ogc_client, mount, water_well_thing.id),
        water_well_thing.id,
    )
    ranges = coverage["ranges"]

    assert _t_values(coverage) == [FIRST_DATE]
    assert ranges["Ca"]["values"] == [52.1]
    assert ranges["Ca qualifier"]["values"] == [None]
    assert ranges["Mg"]["values"] == [10.3]
    assert ranges["Mg qualifier"]["values"] == [None]


@pytest.mark.parametrize("mount", MOUNTS)
def test_samples_at_different_times_on_one_date_share_a_t_entry(
    ogc_client, mount, water_well_thing, make_sample
):
    """CollectionDate keeps a time of day, but the axis is per date: a Ca
    sample at 09:00 and a Mg sample at 10:00 on the same day share one t
    entry, the date. Neither analyte is "Not analyzed on this date" at
    the other's time, because both were analyzed that day."""
    ca_sample = make_sample(collection_date=datetime(2024, 5, 1, 9, 0))
    mg_sample = make_sample(collection_date=datetime(2024, 5, 1, 10, 0))
    with session_ctx() as session:
        _insert_reading(session, "NMA_MajorChemistry", ca_sample, "Ca", 52.1, "mg/L")
        _insert_reading(session, "NMA_MajorChemistry", mg_sample, "Mg", 10.3, "mg/L")

    coverage = _only_coverage(
        _coverage_collection(ogc_client, mount, water_well_thing.id),
        water_well_thing.id,
    )
    ranges = coverage["ranges"]

    assert _t_values(coverage) == [date(2024, 5, 1)]
    assert ranges["Ca"]["values"] == [52.1]
    assert ranges["Ca qualifier"]["values"] == [None]
    assert ranges["Mg"]["values"] == [10.3]
    assert ranges["Mg qualifier"]["values"] == [None]


@pytest.mark.parametrize("mount", MOUNTS)
def test_datetime_filter_matches_a_sample_collected_later_that_day(
    ogc_client, mount, water_well_thing, make_sample
):
    """``datetime=2024-05-01`` asks for that date. A sample collected at
    14:30 that day is on that date's t entry, so the filter finds it."""
    sample = make_sample(collection_date=datetime(2024, 5, 1, 14, 30))
    with session_ctx() as session:
        _insert_reading(session, "NMA_MajorChemistry", sample, "Ca", 52.1, "mg/L")

    coverage = _only_coverage(
        _coverage_collection(
            ogc_client, mount, water_well_thing.id, datetime="2024-05-01"
        ),
        water_well_thing.id,
    )

    assert _t_values(coverage) == [date(2024, 5, 1)]
    assert coverage["ranges"]["Ca"]["values"] == [52.1]


@pytest.mark.parametrize("mount", MOUNTS)
def test_single_requested_analyte_leaves_out_dates_it_was_not_analyzed(
    ogc_client, mount, water_well_thing, two_samples
):
    """Requesting Mg alone returns only the date Mg was analyzed on. The
    second date, which has no Mg, is left off the t axis rather than filled
    with "Not analyzed on this date"."""
    data = _coverage_collection(
        ogc_client,
        mount,
        water_well_thing.id,
        **{"parameter-name": "Mg,Mg qualifier"},
    )
    coverage = _only_coverage(data, water_well_thing.id)

    assert _t_values(coverage) == [FIRST_DATE]
    assert coverage["ranges"]["Mg"]["values"] == [10.3]
    assert coverage["ranges"]["Mg qualifier"]["values"] == [None]


@pytest.mark.parametrize("mount", MOUNTS)
def test_several_requested_analytes_fill_each_others_gaps(
    ogc_client, mount, water_well_thing, two_samples
):
    """Requesting Ca and Mg keeps the second date, because Ca was analyzed
    on it, and fills Mg's gap there with "Not analyzed on this date". As,
    which was not requested, has no range and fills nothing."""
    data = _coverage_collection(
        ogc_client,
        mount,
        water_well_thing.id,
        **{"parameter-name": "Ca,Ca qualifier,Mg,Mg qualifier"},
    )
    coverage = _only_coverage(data, water_well_thing.id)
    ranges = coverage["ranges"]

    assert _t_values(coverage) == [FIRST_DATE, SECOND_DATE]
    assert set(ranges) == {"Ca", "Ca qualifier", "Mg", "Mg qualifier"}
    assert ranges["Ca"]["values"] == [52.1, 48.0]
    assert ranges["Ca qualifier"]["values"] == [None, None]
    assert ranges["Mg"]["values"] == [10.3, None]
    assert ranges["Mg qualifier"]["values"] == [None, NOT_ANALYZED]


@pytest.mark.parametrize("mount", MOUNTS)
def test_requested_analyte_absent_from_the_interval_is_omitted(
    ogc_client, mount, water_well_thing, two_samples
):
    """Mg was read only on the first date. Requesting Ca and Mg from the
    second date onward returns Ca alone: Mg has no reading in the interval,
    so it is omitted -- no range, no parameter -- rather than published as
    nulls with "Not analyzed on this date"."""
    data = _coverage_collection(
        ogc_client,
        mount,
        water_well_thing.id,
        datetime="2024-05-15/..",
        **{"parameter-name": "Ca,Ca qualifier,Mg,Mg qualifier"},
    )
    coverage = _only_coverage(data, water_well_thing.id)

    assert _t_values(coverage) == [SECOND_DATE]
    assert set(data["parameters"]) == {"Ca", "Ca qualifier"}
    assert set(coverage["ranges"]) == {"Ca", "Ca qualifier"}
    assert coverage["ranges"]["Ca"]["values"] == [48.0]


@pytest.mark.parametrize("mount", MOUNTS)
def test_no_requested_analyte_in_the_interval_is_no_content(
    ogc_client, mount, water_well_thing, two_samples
):
    """If none of the requested analytes has a reading in the interval,
    there is nothing to fill: the coverage query returns 204."""
    response = ogc_client.get(
        f"{mount}/{COLLECTION}/locations/{water_well_thing.id}",
        params={"datetime": "2024-05-15/..", "parameter-name": "Mg,Mg qualifier"},
    )

    assert response.status_code == 204


@pytest.mark.parametrize("mount", MOUNTS)
def test_every_null_value_has_a_qualifier(
    ogc_client, mount, water_well_thing, two_samples
):
    """The contract's rule, checked across the whole response: wherever a
    value is null, its qualifier is not."""
    data = _coverage_collection(ogc_client, mount, water_well_thing.id)
    ranges = _only_coverage(data, water_well_thing.id)["ranges"]

    for name, range_ in ranges.items():
        if name.endswith(" qualifier"):
            continue
        qualifiers = ranges[f"{name} qualifier"]["values"]
        for i, value in enumerate(range_["values"]):
            if value is None:
                assert qualifiers[i] is not None, f"{name}[{i}] is null, unqualified"


@pytest.mark.parametrize("mount", MOUNTS)
def test_null_value_published_with_its_qualifier(
    ogc_client, mount, water_well_thing, chemistry_sample
):
    """A reading recorded with a qualifier but no value is published as
    null, with the qualifier mapped to its contract wording."""
    with session_ctx() as session:
        _insert_reading(
            session,
            "NMA_MinorTraceChemistry",
            chemistry_sample,
            "As",
            None,
            "mg/L",
            qualifier=">",
        )

    ranges = _only_coverage(
        _coverage_collection(ogc_client, mount, water_well_thing.id),
        water_well_thing.id,
    )["ranges"]

    assert ranges["As"]["values"] == [None]
    assert ranges["As qualifier"]["values"] == [GREATER_THAN]


def _category_warnings(caplog) -> list[str]:
    """The provider's warnings about a value outside its categories."""
    return [
        r.getMessage()
        for r in caplog.records
        if r.name == "core.edr_provider"
        and r.levelno == logging.WARNING
        and "is not a term in lexicon category" in r.getMessage()
    ]


@pytest.mark.parametrize("mount", MOUNTS)
def test_qualifier_outside_its_categories_is_logged(
    ogc_client, mount, water_well_thing, chemistry_sample, caplog
):
    """A legacy symbol the view passes through unmapped, such as ``M``, is
    not a lexicon term. It is still published as recorded, and the provider
    logs one warning naming the view, parameter, value, lexicon category,
    reading count and well."""
    with session_ctx() as session:
        _insert_reading(
            session,
            "NMA_MinorTraceChemistry",
            chemistry_sample,
            "As",
            0.001,
            "mg/L",
            qualifier="M",
        )

    with caplog.at_level(logging.WARNING, logger="core.edr_provider"):
        ranges = _only_coverage(
            _coverage_collection(ogc_client, mount, water_well_thing.id),
            water_well_thing.id,
        )["ranges"]

    assert ranges["As qualifier"]["values"] == ["M"]

    view = PUBLIC_VIEW if mount == "/ogcapi" else INTERNAL_VIEW
    assert _category_warnings(caplog) == [
        f"{view}: 'As qualifier' value 'M' is not a term in lexicon category "
        "'edr_water_chemistry_qualifiers'; published as 'M' in 1 "
        f"reading(s) in this request, at things with ids {water_well_thing.id}."
    ]


@pytest.mark.parametrize("mount", MOUNTS)
def test_known_and_null_qualifiers_are_not_logged(
    ogc_client, mount, water_well_thing, two_samples, caplog
):
    """Contract categories -- including the filled-in "Not analyzed on this
    date" -- and null qualifiers raise no category warning."""
    with caplog.at_level(logging.WARNING, logger="core.edr_provider"):
        ranges = _only_coverage(
            _coverage_collection(ogc_client, mount, water_well_thing.id),
            water_well_thing.id,
        )["ranges"]

    # the response holds a mapped symbol, a fill and nulls
    assert ranges["As qualifier"]["values"] == [NON_DETECT, NOT_ANALYZED]
    assert ranges["Ca qualifier"]["values"] == [None, None]
    assert _category_warnings(caplog) == []


@pytest.mark.parametrize("mount", MOUNTS)
def test_reading_in_a_minority_unit_is_skipped(
    ogc_client, mount, water_well_thing, make_sample
):
    """R13: Ca is published in its most common unit. The one sample that
    reported it in ug/L is left out -- value and qualifier both -- rather
    than published under mg/L."""
    dates = [date(2024, month, 1) for month in (1, 2, 3, 4)]
    with session_ctx() as session:
        for day in dates[:3]:
            _insert_reading(
                session, "NMA_MajorChemistry", make_sample(day), "Ca", 50.0, "mg/L"
            )
        _insert_reading(
            session, "NMA_MajorChemistry", make_sample(dates[3]), "Ca", 50000.0, "ug/L"
        )

    data = _coverage_collection(ogc_client, mount, water_well_thing.id)
    coverage = _only_coverage(data, water_well_thing.id)

    assert data["parameters"]["Ca"]["unit"]["symbol"] == "mg/L"
    assert _t_values(coverage) == dates[:3]
    assert coverage["ranges"]["Ca"]["values"] == [50.0, 50.0, 50.0]


# --------------------------------------------------------- query parameters
@pytest.mark.parametrize("mount", MOUNTS)
def test_parameter_name_returns_only_requested_ranges(
    ogc_client, mount, water_well_thing, two_samples
):
    """``?parameter-name=Ca`` does not bring ``Ca qualifier`` along; naming
    both returns both, and nothing for Mg or As."""
    only_ca = _coverage_collection(
        ogc_client, mount, water_well_thing.id, **{"parameter-name": "Ca"}
    )
    assert set(only_ca["parameters"]) == {"Ca"}
    assert set(_only_coverage(only_ca, water_well_thing.id)["ranges"]) == {"Ca"}

    with_qualifier = _coverage_collection(
        ogc_client, mount, water_well_thing.id, **{"parameter-name": "Ca,Ca qualifier"}
    )
    assert set(with_qualifier["parameters"]) == {"Ca", "Ca qualifier"}
    assert set(_only_coverage(with_qualifier, water_well_thing.id)["ranges"]) == {
        "Ca",
        "Ca qualifier",
    }


@pytest.mark.parametrize("mount", MOUNTS)
def test_datetime_filters_by_collection_date(
    ogc_client, mount, water_well_thing, two_samples
):
    """``datetime`` filters on the sample's collection date (the t axis)."""
    data = _coverage_collection(
        ogc_client, mount, water_well_thing.id, datetime="2024-05-15/.."
    )
    coverage = _only_coverage(data, water_well_thing.id)

    assert _t_values(coverage) == [SECOND_DATE]
    assert coverage["ranges"]["Ca"]["values"] == [48.0]


@pytest.mark.parametrize("mount", MOUNTS)
@pytest.mark.parametrize(
    "datetime_, expected",
    [
        # closed interval; both bounds are inclusive
        ("2024-05-01/2024-05-31", {FIRST_DATE: 52.1}),
        ("2024-05-01/2024-06-01", {FIRST_DATE: 52.1, SECOND_DATE: 48.0}),
        # open start; the end date includes a sample taken later that day
        ("../2024-05-01", {FIRST_DATE: 52.1}),
        ("../2024-05-31", {FIRST_DATE: 52.1}),
        # timestamps are compared as their date, whatever the time of day
        ("2024-05-01T10:00:00Z", {FIRST_DATE: 52.1}),
        (
            "2024-05-01T00:00:00Z/2024-06-01T00:00:00Z",
            {FIRST_DATE: 52.1, SECOND_DATE: 48.0},
        ),
    ],
)
def test_datetime_filter_forms_match_collection_dates(
    ogc_client, mount, water_well_thing, make_sample, datetime_, expected
):
    """Every form of ``datetime`` filters on the collection date, not the
    timestamp: closed and open-start intervals include their end date, and a
    timestamp matches every sample on its date.

    The samples are taken at 14:30 and 09:00, not midnight, so this would fail
    if collection_date in the view were a timestamp again and not cast as a date:
    ``../2024-05-01`` would then
    compare 14:30 against 00:00 and exclude the first sample, and an end bound
    of ``2024-06-01T00:00:00Z`` would exclude the second."""
    first = make_sample(collection_date=datetime(2024, 5, 1, 14, 30))
    second = make_sample(collection_date=datetime(2024, 6, 1, 9, 0))
    with session_ctx() as session:
        _insert_reading(session, "NMA_MajorChemistry", first, "Ca", 52.1, "mg/L")
        _insert_reading(session, "NMA_MajorChemistry", second, "Ca", 48.0, "mg/L")

    coverage = _only_coverage(
        _coverage_collection(
            ogc_client, mount, water_well_thing.id, datetime=datetime_
        ),
        water_well_thing.id,
    )

    assert _t_values(coverage) == list(expected)
    assert coverage["ranges"]["Ca"]["values"] == list(expected.values())


# ---------------------------------------------------------------- release
def test_public_mount_hides_non_public_well(
    ogc_client, water_well_thing, legacy_readings
):
    """A well that is not public is missing from /ogcapi -- from /locations,
    and its coverage query finds nothing -- but /ogcapi-internal serves it."""
    with session_ctx() as session:
        session.execute(
            text("UPDATE thing SET release_status = 'private' WHERE id = :tid"),
            {"tid": water_well_thing.id},
        )
        session.commit()

    public_ids = {
        f["id"]
        for f in ogc_client.get(f"/ogcapi/{COLLECTION}/locations").json()["features"]
    }
    assert water_well_thing.id not in public_ids

    public = ogc_client.get(f"/ogcapi/{COLLECTION}/locations/{water_well_thing.id}")
    assert public.status_code == 204

    internal = _coverage_collection(ogc_client, "/ogcapi-internal", water_well_thing.id)
    assert _only_coverage(internal, water_well_thing.id)


# ------------------------------------------------------ collection metadata
@pytest.mark.parametrize("mount", MOUNTS)
def test_collection_lists_parameters(ogc_client, mount, legacy_readings):
    """The collection page lists each analyte with the same unit -- symbol
    and label -- as its coverages, and each qualifier with its categories and
    no unit."""
    response = ogc_client.get(f"{mount}/{COLLECTION}")

    assert response.status_code == 200
    parameter_names = response.json()["parameter_names"]

    calcium = parameter_names["Ca"]
    assert calcium["unit"] == {
        "symbol": "mg/L",
        "label": {"en": "milligrams per liter"},
    }
    assert "categories" not in calcium["observedProperty"]

    qualifier = parameter_names["Ca qualifier"]
    assert "unit" not in qualifier
    assert {c["id"] for c in qualifier["observedProperty"]["categories"]} == (
        QUALIFIER_CATEGORIES
    )


@pytest.mark.parametrize("mount", MOUNTS)
def test_collection_html_page_renders(ogc_client, mount, legacy_readings):
    """A browser's request for the collection page gets HTML, not a 500.

    Qualifiers have no unit, which 500'd pygeoapi's own collection.html;
    HTML_TEMPLATE_PATCHES (core/pygeoapi.py) patches it.
    """
    response = ogc_client.get(
        f"{mount}/{COLLECTION}",
        headers={"Accept": "text/html,application/xhtml+xml,*/*;q=0.8"},
    )

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert "<td>Ca qualifier</td>" in response.text
    assert "<td>mg/L</td>" in response.text


@pytest.mark.parametrize("mount", MOUNTS)
def test_schema_lists_qualifier_values(ogc_client, mount, legacy_readings):
    """/schema lists a qualifier's allowed values as a JSON Schema enum."""
    response = ogc_client.get(f"{mount}/{COLLECTION}/schema")

    assert response.status_code == 200
    properties = response.json()["properties"]
    assert set(properties["Ca qualifier"]["enum"]) == QUALIFIER_CATEGORIES
    assert "enum" not in properties["Ca"]
    assert properties["Ca"]["type"] == "number"


@pytest.mark.parametrize("mount", MOUNTS)
def test_instances_is_empty_list(ogc_client, mount, legacy_readings):
    response = ogc_client.get(f"{mount}/{COLLECTION}/instances")
    assert response.status_code == 200
    assert response.json()["instances"] == []


def test_contract_names_a_qualifier_for_every_analyte():
    """Guards the contract the tests above compare against: each analyte
    has an ``<analyte> qualifier`` entry, and only analytes have units."""
    parameters = _contract_parameters()
    analytes = {name for name in parameters if not name.endswith(" qualifier")}

    for analyte in analytes:
        assert f"{analyte} qualifier" in parameters, analyte
    for name in parameters.keys() - analytes:
        assert "unit" not in parameters[name], name
        assert {
            c["id"] for c in parameters[name]["observedProperty"]["categories"]
        } == (QUALIFIER_CATEGORIES)


# ---------------------------------------------------------------- migration
PREVIOUS_REVISION = "21069ed8c72c"
THIS_REVISION = "04d4b3a71a68"


def _relkinds() -> dict[str, str]:
    """pg_class.relkind of each view name: 'v' plain view, 'm' materialized."""
    with session_ctx() as session:
        return dict(
            session.execute(
                text(
                    "SELECT relname, relkind::text FROM pg_class "
                    "WHERE relname = ANY(:names) AND relnamespace = 'public'::regnamespace"
                ),
                {"names": list(VIEWS)},
            ).all()
        )


def test_migration_round_trip(location, water_well_thing, legacy_readings):
    """Downgrading to the parent revision restores 469c72f7c334's
    materialized views; upgrading again
    replaces them with plain views carrying the same readings.

    Guards the drop order in both directions: DROP VIEW fails on a
    materialized view and DROP MATERIALIZED VIEW fails on a plain one, even
    with IF EXISTS.
    """
    cfg = _alembic_config()
    thing_id = water_well_thing.id
    assert _relkinds() == {PUBLIC_VIEW: "v", INTERNAL_VIEW: "v"}

    # The location and water_well_thing fixtures yield from inside their
    # sessions, which sit idle in a transaction holding read locks on
    # location_thing_association and notes. The downgrade passes through
    # 1c2af6c27829, whose DROP INDEX on location_thing_association needs an
    # exclusive lock and would wait on them forever. End those transactions
    # first; the fixtures' teardown opens new ones.
    for fixture_object in (location, water_well_thing):
        object_session(fixture_object).commit()

    engine.dispose()
    try:
        command.downgrade(cfg, PREVIOUS_REVISION)
        engine.dispose()
        assert _relkinds() == {PUBLIC_VIEW: "m", INTERNAL_VIEW: "m"}
    finally:
        # Always come back to head, not just this revision: every later test
        # reads the views, and downgrading past 469c72f7c334 also undid later
        # revisions (a7ee91cd499a rebuilds the manual water-level views).
        engine.dispose()
        command.upgrade(cfg, "head")
        engine.dispose()

    assert _relkinds() == {PUBLIC_VIEW: "v", INTERNAL_VIEW: "v"}
    published = {row["id"] for row in _rows(INTERNAL_VIEW, thing_id)}
    assert published == set(legacy_readings.values())
