"""The ogc_water_chemistry backing views (alembic 04d4b3a71a68).

These tests hold the views to docs/ogc-waterchemistry-data-contract.md. They
read the views directly; the EDR endpoints are tested separately. The rules
worth protecting are:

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

from datetime import date, datetime

import pytest
from sqlalchemy import text

from alembic import command

from db import Location, LocationThingAssociation, ThingIdLink
from db.engine import engine, session_ctx
from tests.conftest import _alembic_config

PUBLIC_VIEW = "ogc_water_chemistry"
INTERNAL_VIEW = "ogc_internal_water_chemistry"
VIEWS = (PUBLIC_VIEW, INTERNAL_VIEW)

# The view's spellings, matching the contract's qualifier categories.
NON_DETECT = "Non-detect, below the detection limit"
GREATER_THAN = "Greater than the reported value"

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


def test_migration_round_trip(water_well_thing, legacy_readings):
    """Downgrading to the parent revision restores 469c72f7c334's
    materialized views; upgrading again
    replaces them with plain views carrying the same readings.

    Guards the drop order in both directions: DROP VIEW fails on a
    materialized view and DROP MATERIALIZED VIEW fails on a plain one, even
    with IF EXISTS.
    """
    cfg = _alembic_config()
    assert _relkinds() == {PUBLIC_VIEW: "v", INTERNAL_VIEW: "v"}

    engine.dispose()
    try:
        command.downgrade(cfg, PREVIOUS_REVISION)
        engine.dispose()
        assert _relkinds() == {PUBLIC_VIEW: "m", INTERNAL_VIEW: "m"}
    finally:
        # Always come back to this revision: every later test reads the views.
        engine.dispose()
        command.upgrade(cfg, THIS_REVISION)
        engine.dispose()

    assert _relkinds() == {PUBLIC_VIEW: "v", INTERNAL_VIEW: "v"}
    published = {row["id"] for row in _rows(INTERNAL_VIEW, water_well_thing.id)}
    assert published == set(legacy_readings.values())
