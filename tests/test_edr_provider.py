"""Unit tests for the EDR provider, without a database.

Station metadata on /locations comes from each collection's station_properties
config: the listed view columns are published as GeoJSON properties under
their own names.
"""

from datetime import date, datetime
import logging
import textwrap
import pytest
import yaml
from pygeoapi.provider.base import ProviderConnectionError, ProviderNoDataError

from core.edr_provider import (
    NOT_REPORTED,
    StationEDRProvider,
    categories_from_lexicon,
)
from core.pygeoapi import (
    EDR_COLLECTIONS,
    EDR_PROVIDER_COLLECTION_KEYS,
    _document_locations_parameter_name,
    _edr_collections_block,
    _is_parameter_name,
)


def _provider(station_properties=("name", "thing_type")) -> StationEDRProvider:
    # Bypass __init__: it connects to Postgres to read fields, which is not
    # what these tests are about.
    provider = object.__new__(StationEDRProvider)
    provider.station_properties = list(station_properties)
    return provider


def test_station_properties_publish_the_configured_columns_by_name():
    properties = _provider()._station_properties(
        {"name": "NM-28368", "thing_type": "spring"}
    )

    assert properties == {"name": "NM-28368", "thing_type": "spring"}


def test_station_properties_publish_only_the_configured_columns():
    properties = _provider(["name"])._station_properties(
        {"name": "NM-28368", "thing_type": "spring", "well_depth": 10.0}
    )

    assert properties == {"name": "NM-28368"}


# ---------------------------------------------------------------- instances


def test_provider_implements_pygeoapis_instance_contract():
    """The method names pygeoapi actually calls.

    BaseEDRProvider.instances/instance *return* a NotImplementedError rather
    than raising one, so a provider that spells these get_instances/
    get_instance overrides nothing and fails silently at the API layer:
    /instances iterates the NotImplementedError object (TypeError -> 500), and
    /instances/{id}/... validates the id against a truthy object, accepting
    anything.
    """
    from pygeoapi.provider.base_edr import BaseEDRProvider

    for name in ("instances", "instance"):
        assert name in StationEDRProvider.__dict__, (
            f"StationEDRProvider must override {name}() -- pygeoapi calls that "
            "name, and the base implementation returns a NotImplementedError "
            "object instead of raising."
        )
        assert getattr(StationEDRProvider, name) is not getattr(BaseEDRProvider, name)


def test_instances_are_empty_without_an_instance_field():
    # ogc_water_chemistry has no deployments, so its provider declares no
    # instance_field and must report an empty list rather than querying.
    provider = object.__new__(StationEDRProvider)
    provider.instance_field = None

    assert provider.instances() == []


def test_instance_validation_compares_as_strings(monkeypatch):
    # instances() reports identifiers as strings; the id arrives from the URL
    # as a string too, but an int must not slip through as valid.
    provider = object.__new__(StationEDRProvider)
    provider.instance_field = "deployment_id"
    monkeypatch.setattr(StationEDRProvider, "instances", lambda self: ["7", "9"])

    assert provider.instance("7") is True
    assert provider.instance(7) is True
    assert provider.instance("8") is False


# --------------------------------------------------------------- parameters


def test_one_parameter_set_yields_a_range_per_distinct_name(edr_coverage_provider):
    provider = edr_coverage_provider("manual_waterlevels")

    coverage = provider._coverage_collection(
        [
            {
                "thing_id": 1,
                "name": "Test well",
                "longitude": -106.0,
                "latitude": 34.0,
                "datetime": datetime(2024, 1, 1),
                "observation_value": 42.0,
                "observation_unit_symbol": "ft",
                "observation_unit_label": "feet",
                "observation_parameter_name": "groundwater level below ground surface",
                "qualifier_value": "test qualifier",
                "qualifier_parameter_name": "groundwater level reason",
            },
            {
                "thing_id": 1,
                "name": "Test well",
                "longitude": -106.0,
                "latitude": 34.0,
                "datetime": datetime(2024, 1, 2),
                "observation_value": 8000.0,
                "observation_unit_symbol": "ft",
                "observation_unit_label": "feet",
                "observation_parameter_name": "groundwater level way way way below ground surface",
                "qualifier_value": "test qualifier",
                "qualifier_parameter_name": "groundwater level reason",
            },
        ]
    )

    for p in [
        "groundwater level below ground surface",
        "groundwater level way way way below ground surface",
        "groundwater level reason",
    ]:
        parameter = coverage["parameters"][p]
        try:
            assert parameter["observedProperty"]["id"] == p
        except AssertionError as e:
            raise AssertionError(f"Parameter {p} failed validation: {e}")


def test_parameter_null_in_coverage_when_not_present(edr_coverage_provider):
    provider = edr_coverage_provider("manual_waterlevels")

    coverages = provider._coverage_collection(
        [
            {
                "thing_id": 1,
                "name": "Test well",
                "longitude": -106.0,
                "latitude": 34.0,
                "datetime": datetime(2024, 1, 1),
                "observation_value": 42.0,
                "observation_unit_symbol": "ft",
                "observation_unit_label": "feet",
                "observation_parameter_name": "groundwater level below ground surface",
                "qualifier_value": "test qualifier",
                "qualifier_parameter_name": "groundwater level reason",
            },
            {
                "thing_id": 1,
                "name": "Test well",
                "longitude": -106.0,
                "latitude": 34.0,
                "datetime": datetime(2024, 1, 2),
                "observation_value": 8000.0,
                "observation_unit_symbol": "ft",
                "observation_unit_label": "feet",
                "observation_parameter_name": "groundwater level way way way below ground surface",
                "qualifier_value": "test way way way qualifier",
                "qualifier_parameter_name": "groundwater level reason",
            },
        ]
    )

    # ranges live on each station's coverage, not on the collection
    coverage = coverages["coverages"][0]
    assert coverage["ranges"]["groundwater level below ground surface"]["values"] == [
        42.0,
        None,
    ]
    assert coverage["ranges"]["groundwater level way way way below ground surface"][
        "values"
    ] == [None, 8000.0]
    assert coverage["ranges"]["groundwater level reason"]["values"] == [
        "test qualifier",
        "test way way way qualifier",
    ]


# ------------------------------------------------------- parameter-name (R9)

LEVEL = "groundwater level below ground surface"
REASON = "groundwater level reason"


def _reading(when: datetime, level: float, reason: str) -> dict:
    """One manual_waterlevels row: a level and its reason on the same row."""
    return {
        "thing_id": 1,
        "longitude": -106.0,
        "latitude": 34.0,
        "datetime": when,
        "observation_parameter_name": LEVEL,
        "observation_value": level,
        "observation_unit_symbol": "ft",
        "observation_unit_label": "feet",
        "qualifier_parameter_name": REASON,
        "qualifier_value": reason,
    }


def test_parameter_name_publishes_only_the_selected_parameters(
    edr_coverage_provider,
):
    """A row matched by one parameter still carries the others; drop them.

    The SQL filter keeps whole rows, so a request for the level alone returns
    rows that also carry a reason. EDR never returns unselected parameters.
    """
    rows = [
        _reading(datetime(2024, 1, 1), 42.0, "Site was pumped"),
        _reading(datetime(2024, 1, 2), 43.0, "Site was pumped"),
    ]

    coverages = edr_coverage_provider("manual_waterlevels")._coverage_collection(
        rows, select_properties=[LEVEL]
    )

    assert set(coverages["parameters"]) == {LEVEL}
    coverage = coverages["coverages"][0]
    assert set(coverage["ranges"]) == {LEVEL}
    assert coverage["ranges"][LEVEL]["values"] == [42.0, 43.0]
    assert coverage["domain"]["axes"]["t"]["values"] == [
        "2024-01-01T00:00:00",
        "2024-01-02T00:00:00",
    ]


@pytest.mark.parametrize(
    "select_properties",
    [
        None,
        # pygeoapi's EDR handler passes `request.params.get('parameter-name')
        # or []`, so an unfiltered request arrives as an empty list, not None.
        [],
    ],
)
def test_no_parameter_name_publishes_every_parameter(
    edr_coverage_provider, select_properties
):
    rows = [_reading(datetime(2024, 1, 1), 42.0, "Site was pumped")]

    coverages = edr_coverage_provider("manual_waterlevels")._coverage_collection(
        rows, select_properties=select_properties
    )

    assert set(coverages["parameters"]) == {LEVEL, REASON}
    assert set(coverages["coverages"][0]["ranges"]) == {LEVEL, REASON}


# --------------------------------------------------------------- categories


def test_categories_from_lexicon_describe_only_informative_definitions():
    categories = categories_from_lexicon(
        [
            {"term": "Site was dry", "definition": "Site was dry"},
            {"term": "Site was pumped", "definition": "Pumping in the last hour."},
            {"term": "Obstructed", "definition": None},
        ]
    )

    assert categories == [
        {"id": "Site was dry", "label": {"en": "Site was dry"}},
        {
            "id": "Site was pumped",
            "label": {"en": "Site was pumped"},
            "description": {"en": "Pumping in the last hour."},
        },
        {"id": "Obstructed", "label": {"en": "Obstructed"}},
    ]


def test_only_categorical_parameters_carry_categories(edr_coverage_provider):
    """The reason lists its lexicon category's terms; the level has none.

    get_fields discovers the categories, keyed by parameter name; here they
    are set as discovery would leave them.
    """
    provider = edr_coverage_provider("manual_waterlevels")
    categories = [{"id": "Site was dry", "label": {"en": "Site was dry"}}]
    provider._lexicon_categories = {REASON: categories}

    parameters = provider._coverage_collection(
        [_reading(datetime(2024, 1, 1), 42.0, "Site was dry")]
    )["parameters"]

    assert parameters[REASON]["observedProperty"]["categories"] == categories
    assert "categories" not in parameters[LEVEL]["observedProperty"]


# ----------------------------------------------- duplicate axis values (rows)


def test_read_breaks_axis_ties_by_id(edr_coverage_provider, monkeypatch):
    """Rows at the same axis value come back in id order, every time.

    Without the tiebreaker Postgres may return tied rows in any order, so
    which duplicate _coverage_collection keeps would vary between requests.
    """
    provider = edr_coverage_provider("manual_waterlevels")
    provider.id_field = "id"
    captured = {}
    monkeypatch.setattr(
        provider, "_fetch", lambda sql, params=None: captured.setdefault("sql", sql)
    )

    provider._read(thing_id=1)

    assert captured["sql"].endswith("ORDER BY thing_id, datetime, id")


def test_duplicate_row_is_skipped_whole(edr_coverage_provider, caplog):
    """The first row at an axis value wins, value and qualifier together.

    A per-parameter check would keep the first row's level but could take the
    reason from a later row, pairing a level with another reading's reason.
    """
    when = datetime(2024, 1, 1)
    rows = [
        _reading(when, 42.0, "Site was pumped"),
        _reading(when, 99.0, "Site was dry"),
    ]

    with caplog.at_level(logging.WARNING, logger="core.edr_provider"):
        coverages = edr_coverage_provider("manual_waterlevels")._coverage_collection(
            rows
        )

    ranges = coverages["coverages"][0]["ranges"]
    assert ranges[LEVEL]["values"] == [42.0]
    assert ranges[REASON]["values"] == ["Site was pumped"]
    assert any("Duplicate row" in r.getMessage() for r in caplog.records)


def test_a_null_level_still_claims_its_axis_value(edr_coverage_provider):
    """A reason-only first row is not overwritten by a later duplicate.

    The old check (`values[i] is not None`) treated a null level as an empty
    slot and let the duplicate's level in beside the first row's reason.
    """
    when = datetime(2024, 1, 1)
    rows = [
        _reading(when, None, "Site was dry"),
        _reading(when, 99.0, "Site was pumped"),
    ]

    coverages = edr_coverage_provider("manual_waterlevels")._coverage_collection(rows)

    ranges = coverages["coverages"][0]["ranges"]
    assert ranges[LEVEL]["values"] == [None]
    assert ranges[REASON]["values"] == ["Site was dry"]


def test_long_rows_sharing_an_axis_value_are_not_duplicates(edr_coverage_provider):
    """In a long view, different parameters at one datetime are all kept.

    water_chemistry carries one analyte per row, so a sample's analytes share
    its datetime; only a repeat of the same parameter is a duplicate.
    """
    when = date(2024, 1, 1)
    rows = [
        _analyte(when, "Calcium", 12.0, "mg/L"),
        _analyte(when, "Sodium", 30.0, "mg/L"),
        _analyte(when, "Calcium", 99.0, "mg/L"),
    ]

    coverages = edr_coverage_provider("water_chemistry")._coverage_collection(rows)

    ranges = coverages["coverages"][0]["ranges"]
    assert ranges["Calcium"]["values"] == [12.0]
    assert ranges["Sodium"]["values"] == [30.0]


# Test that the keys in EDR_PROVIDER_COLLECTION_KEYS are correctly carried from the collection to the provider.
def _generated_providers(table_prefix: str) -> dict[str, dict]:
    """{collection id: provider entry} as pygeoapi will read them."""
    block = _edr_collections_block(
        host="db",
        port="5432",
        dbname="ocotillo",
        user="reader",
        password_placeholder="${PASSWORD}",
        table_prefix=table_prefix,
    )
    resources = yaml.safe_load(textwrap.dedent(block))
    return {cid: resource["providers"][0] for cid, resource in resources.items()}


@pytest.mark.parametrize("table_prefix", ["ogc_", "ogc_internal_"])
def test_generated_edr_providers_carry_the_collection_config(table_prefix):
    """Config in EDR_COLLECTIONS reaches the provider pygeoapi builds.

    pygeoapi constructs the provider from the generated YAML, not from
    EDR_COLLECTIONS, so a key that _edr_collections_block forgets to copy
    never reaches the provider -- and the unit tests, which set provider
    attributes by hand, cannot see that.
    """
    providers = _generated_providers(table_prefix)
    assert set(providers) == {c["id"] for c in EDR_COLLECTIONS}

    for collection in EDR_COLLECTIONS:
        provider = providers[collection["id"]]

        assert provider["type"] == "edr"
        assert provider["table"] == table_prefix + collection["table"].removeprefix(
            "ogc_"
        )
        # Every key is copied, None included (instance_field: null when a
        # collection has no instances), so each provider has the same shape.
        for key in EDR_PROVIDER_COLLECTION_KEYS:
            assert (
                provider[key] == collection[key]
            ), f"{collection['id']}: {key} did not reach the provider"


# ---------------------------------------------- OpenAPI: /locations parameters

_PARAMETER_NAME_REF = {
    "$ref": "https://schemas.opengis.net/ogcapi/edr/1.0/openapi/parameters/"
    "parameter-name.yaml"
}


def _locations_paths(parameters_by_collection: dict[str, list]) -> dict:
    """A minimal OpenAPI document with one /locations path per collection."""
    return {
        "paths": {
            f"/collections/{cid}/locations": {"get": {"parameters": parameters}}
            for cid, parameters in parameters_by_collection.items()
        }
    }


def test_parameter_name_is_added_to_each_edr_locations_path():
    oas = _locations_paths({c["id"]: [] for c in EDR_COLLECTIONS})

    _document_locations_parameter_name(oas)

    for collection in EDR_COLLECTIONS:
        parameters = oas["paths"][f"/collections/{collection['id']}/locations"]["get"][
            "parameters"
        ]
        assert parameters == [_PARAMETER_NAME_REF]


def test_parameter_name_is_listed_after_datetime_and_before_f():
    # The order pygeoapi generates for /locations, and for /locations/{locId}
    # (datetime, parameter-name, crs, f).
    bbox = {"$ref": "edr/parameters/bbox.yaml"}
    datetime_ = {"$ref": "features-1.yaml#/components/parameters/datetime"}
    format_ = {"$ref": "#/components/parameters/f"}
    collection_id = EDR_COLLECTIONS[0]["id"]
    oas = _locations_paths({collection_id: [bbox, datetime_, format_]})

    _document_locations_parameter_name(oas)

    parameters = oas["paths"][f"/collections/{collection_id}/locations"]["get"][
        "parameters"
    ]
    assert parameters == [bbox, datetime_, _PARAMETER_NAME_REF, format_]


@pytest.mark.parametrize(
    "native",
    [
        _PARAMETER_NAME_REF,
        # A future pygeoapi could inline the parameter instead of a $ref.
        {"name": "parameter-name", "in": "query", "schema": {"type": "string"}},
    ],
)
def test_parameter_name_is_not_duplicated_when_already_listed(native):
    """A pygeoapi upgrade that documents it natively keeps one entry."""
    collection_id = EDR_COLLECTIONS[0]["id"]
    oas = _locations_paths({collection_id: [native]})

    _document_locations_parameter_name(oas)

    parameters = oas["paths"][f"/collections/{collection_id}/locations"]["get"][
        "parameters"
    ]
    assert [p for p in parameters if _is_parameter_name(p)] == [native]


def test_skipped_edr_collections_are_left_out_of_the_document():
    # pygeoapi omits a collection whose backing view is missing; the amendment
    # must not invent a path for it.
    oas = {"paths": {}}

    _document_locations_parameter_name(oas)

    assert oas == {"paths": {}}


def test_one_unloadable_edr_collection_does_not_hide_the_others(monkeypatch):
    """Only the EDR collection whose provider raises is left out.

    pygeoapi's get_oas drops the whole EDR section when any one provider
    raises, so water_chemistry failing R13 used to strip manual_waterlevels'
    query paths too.
    """
    import pygeoapi.plugin

    from core.pygeoapi import _drop_unloadable_edr_collections

    def load_plugin(kind, provider_def):
        if provider_def["table"] == "ogc_water_chemistry":
            raise ValueError("parameter 'CF' has more than one unit")
        return object()

    monkeypatch.setattr(pygeoapi.plugin, "load_plugin", load_plugin)
    settings = {
        "resources": {
            "manual_waterlevels": {
                "providers": [{"type": "edr", "table": "ogc_manual_waterlevels"}]
            },
            "water_chemistry": {
                "providers": [{"type": "edr", "table": "ogc_water_chemistry"}]
            },
            "water_wells": {
                "providers": [{"type": "feature", "table": "ogc_water_wells"}]
            },
        }
    }

    _drop_unloadable_edr_collections(settings)

    assert set(settings["resources"]) == {"manual_waterlevels", "water_wells"}


# ------------------------------------------------------ one unit per parameter


def _discovering_provider(edr_coverage_provider, monkeypatch, collection_id, rows):
    """A provider whose discovery query (get_fields) returns ``rows`` for its
    measured parameters, and nothing for its qualifiers."""
    provider = edr_coverage_provider(collection_id)
    provider._fields = {}
    monkeypatch.setattr(
        provider,
        "_fetch",
        lambda sql, params=None: (
            rows if "observation_parameter_name AS parameter_name" in sql else []
        ),
    )
    return provider


def _unit_row(name, symbol, row_count, label=None):
    """One row of get_fields' discovery query: a (parameter, unit) pair."""
    return {
        "parameter_name": name,
        "unit_symbol": symbol,
        "unit_label": label,
        "row_count": row_count,
    }


def test_a_parameter_with_more_than_one_unit_keeps_its_most_common_unit(
    edr_coverage_provider, monkeypatch, caplog
):
    """R13: the most common unit is published; other units' rows are skipped.

    A parameter with a single unit is untouched.
    """
    provider = _discovering_provider(
        edr_coverage_provider,
        monkeypatch,
        "water_chemistry",
        [
            _unit_row("CF", "mS/cm", 3, "millisiemens per centimeter"),
            _unit_row("CF", "µS/cm", 721, "microsiemens per centimeter"),
            _unit_row("Calcium", "mg/L", 50, "milligrams per liter"),
        ],
    )

    with caplog.at_level(logging.WARNING, logger="core.edr_provider"):
        fields = provider.get_fields()

    assert set(fields) == {"CF", "Calcium"}
    assert fields["CF"]["x-ogc-unit"] == "µS/cm"
    assert fields["Calcium"]["x-ogc-unit"] == "mg/L"
    assert provider._kept_units == {"CF": "µS/cm"}
    # the kept unit's label, not the skipped one's
    assert provider._unit_labels == {
        "CF": "microsiemens per centimeter",
        "Calcium": "milligrams per liter",
    }
    assert any(
        "'CF'" in r.getMessage() and "3 rows in 'mS/cm'" in r.getMessage()
        for r in caplog.records
    )


@pytest.mark.parametrize(
    "rows,kept",
    [
        # a tie goes to the first unit by name, the same on every request
        (
            [_unit_row("NO2", "mg/L", 5), _unit_row("NO2", "mg NO2/L", 5)],
            "mg NO2/L",
        ),
        # a null unit is a unit like any other, and loses a tie
        (
            [_unit_row("NO3", None, 5), _unit_row("NO3", "mg/L", 5)],
            "mg/L",
        ),
    ],
)
def test_the_kept_unit_is_deterministic(edr_coverage_provider, monkeypatch, rows, kept):
    provider = _discovering_provider(
        edr_coverage_provider, monkeypatch, "water_chemistry", rows
    )

    provider.get_fields()

    assert provider._kept_units == {rows[0]["parameter_name"]: kept}


def test_a_parameter_without_a_unit_column_is_published_without_a_unit(
    edr_coverage_provider, monkeypatch
):
    """The reason has no unit column: one unit (none), so nothing is skipped.

    The SQL selects NULL for it, which arrives as None -- it must not be
    published as an `x-ogc-unit` of None.
    """
    rows = {
        "observation_parameter_name": [_unit_row(LEVEL, "ft", 2, "feet")],
        "qualifier_parameter_name": [_unit_row(REASON, None, 2)],
    }
    provider = edr_coverage_provider("manual_waterlevels")
    provider._fields = {}
    # the discovery query for each parameter column, matched on its name column
    monkeypatch.setattr(
        provider,
        "_fetch",
        lambda sql, params=None: next(v for k, v in rows.items() if k in sql),
    )
    # the reason is categorical, so discovery also reads its lexicon category;
    # that lookup is not what this test is about
    monkeypatch.setattr(
        provider,
        "_create_lexicon_categories",
        lambda category: [{"id": "Site was dry", "label": {"en": "Site was dry"}}],
    )

    fields = provider.get_fields()

    assert set(fields) == {LEVEL, REASON}
    assert fields[LEVEL]["x-ogc-unit"] == "ft"
    assert "x-ogc-unit" not in fields[REASON]
    assert provider._kept_units == {}
    assert provider._unit_labels == {LEVEL: "feet"}


# Unit labels as the ogc_water_chemistry view maps them.
_UNIT_LABELS = {
    "mg/L": "milligrams per liter",
    "µS/cm": "microsiemens per centimeter",
    "mS/cm": "millisiemens per centimeter",
}


def _analyte(when, name, value, unit, qualifier=None):
    """One water_chemistry row: an analyte and its qualifier on the same row.

    ``when`` is a date: the view's collection_date is per date, and the
    collection's independent axis type is "date"."""
    return {
        "thing_id": 1,
        "longitude": -106.0,
        "latitude": 34.0,
        "collection_date": when,
        "observation_parameter_name": name,
        "observation_value": value,
        "observation_unit_symbol": unit,
        "observation_unit_label": _UNIT_LABELS.get(unit),
        "observation_qualifier_name": f"{name} qualifier",
        "observation_qualifier_value": qualifier,
    }


def test_off_unit_rows_are_left_out_of_coverages(edr_coverage_provider):
    """Only kept-unit rows are published, labelled with the kept unit -- even
    when an off-unit row comes first. The off-unit row's time step is not on
    the axis at all, as when _filters keeps it out of the query."""
    provider = edr_coverage_provider("water_chemistry")
    provider._kept_units = {"CF": "µS/cm"}

    coverages = provider._coverage_collection(
        [
            _analyte(date(2024, 1, 1), "CF", 3.0, "mS/cm"),
            _analyte(date(2024, 1, 2), "CF", 700.0, "µS/cm"),
            _analyte(date(2024, 1, 2), "Calcium", 12.0, "mg/L"),
        ]
    )

    assert coverages["parameters"]["CF"]["unit"]["symbol"] == "µS/cm"
    coverage = coverages["coverages"][0]
    assert coverage["domain"]["axes"]["t"]["values"] == ["2024-01-02"]
    assert coverage["ranges"]["CF"]["values"] == [700.0]
    assert coverage["ranges"]["Calcium"]["values"] == [12.0]


def test_an_off_unit_observation_takes_its_qualifier_with_it(
    edr_coverage_provider,
):
    """In a wide view the reason qualifies the level on its row: when the
    level is skipped for its unit, the reason is not published without it."""
    provider = edr_coverage_provider("manual_waterlevels")
    provider._kept_units = {LEVEL: "ft"}
    in_meters = _reading(datetime(2024, 1, 1), 1.5, "Site was pumped")
    in_meters["observation_unit_symbol"] = "m"
    in_meters["observation_unit_label"] = "meters"

    coverages = provider._coverage_collection(
        [in_meters, _reading(datetime(2024, 1, 2), 5.0, "Site was dry")]
    )

    coverage = coverages["coverages"][0]
    assert coverage["domain"]["axes"]["t"]["values"] == ["2024-01-02T00:00:00"]
    assert coverage["ranges"][LEVEL]["values"] == [5.0]
    assert coverage["ranges"][REASON]["values"] == ["Site was dry"]


def test_only_off_unit_rows_means_no_data(edr_coverage_provider):
    provider = edr_coverage_provider("water_chemistry")
    provider._kept_units = {"CF": "µS/cm"}

    with pytest.raises(ProviderNoDataError):
        provider._coverage_collection([_analyte(date(2024, 1, 1), "CF", 3.0, "mS/cm")])


_KEPT_UNIT_CLAUSE = (
    "NOT EXISTS (SELECT 1 FROM unnest(%s::text[], %s::text[]) "
    "AS kept_units(kept_parameter_name, kept_unit) "
    "WHERE kept_parameter_name = {name} "
    "AND kept_unit IS DISTINCT FROM {unit})"
)


def test_the_row_filter_skips_off_unit_rows(edr_coverage_provider):
    """/locations and the coverage queries drop a row when its parameter is
    off-unit, so a station with only off-unit rows is not listed."""
    provider = edr_coverage_provider("water_chemistry")
    provider._kept_units = {"NO3": "mg/L", "CF": "µS/cm"}

    clauses, params = provider._filters()

    assert clauses == [
        _KEPT_UNIT_CLAUSE.format(
            name="observation_parameter_name", unit="observation_unit_symbol"
        )
    ]
    assert params == [["CF", "NO3"], ["µS/cm", "mg/L"]]


def test_the_row_filter_drops_the_whole_row_in_a_wide_view(edr_coverage_provider):
    """An off-unit level drops its row -- reason included -- whatever
    parameter-name asks for. The reason column has no unit to check."""
    provider = edr_coverage_provider("manual_waterlevels")
    provider._kept_units = {LEVEL: "ft"}

    clauses, params = provider._filters(select_properties=[REASON])

    assert clauses == [
        _KEPT_UNIT_CLAUSE.format(
            name="observation_parameter_name", unit="observation_unit_symbol"
        ),
        "(observation_parameter_name = ANY(%s) "
        "OR qualifier_parameter_name = ANY(%s))",
    ]
    assert params == [[LEVEL], ["ft"], [REASON], [REASON]]


def test_without_parameter_name_or_kept_units_rows_are_not_filtered(
    edr_coverage_provider,
):
    assert edr_coverage_provider("water_chemistry")._filters() == ([], [])


# ------------------------------------------------------------ unit labels


def test_coverage_unit_has_symbol_and_label(edr_coverage_provider):
    """The unit's symbol and label come from their own view columns."""
    parameters = edr_coverage_provider("manual_waterlevels")._coverage_collection(
        [_reading(datetime(2024, 1, 1), 42.0, "Site was dry")]
    )["parameters"]

    assert parameters[LEVEL]["unit"] == {"symbol": "ft", "label": {"en": "feet"}}
    assert "unit" not in parameters[REASON]


def test_a_null_unit_symbol_leaves_unit_out(edr_coverage_provider):
    """A unitless ratio has no ``unit`` member: CoverageJSON allows leaving
    it out but not ``"symbol": null``."""
    parameters = edr_coverage_provider("water_chemistry")._coverage_collection(
        [_analyte(date(2024, 1, 1), "Sr87:Sr86", 0.7091, None)]
    )["parameters"]

    assert "unit" not in parameters["Sr87:Sr86"]


def test_a_unit_without_a_label_publishes_its_symbol(edr_coverage_provider):
    row = _analyte(date(2024, 1, 1), "Calcium", 12.0, "mg/L")
    row["observation_unit_label"] = None

    parameters = edr_coverage_provider("water_chemistry")._coverage_collection([row])[
        "parameters"
    ]

    assert parameters["Calcium"]["unit"] == {"symbol": "mg/L"}


def test_collection_page_unit_matches_the_coverage(edr_coverage_provider, monkeypatch):
    """parameter_names publishes the unit as the coverages do: a plain
    symbol string and the label, with no UCUM type claimed."""
    provider = edr_coverage_provider("manual_waterlevels")
    provider._unit_labels = {LEVEL: "feet"}
    monkeypatch.setattr(
        StationEDRProvider,
        "fields",
        property(
            lambda self: {
                LEVEL: {"type": "number", "x-ogc-unit": "ft"},
                REASON: {"type": "string"},
            }
        ),
    )

    parameters = provider.get_parameters()

    assert parameters[LEVEL]["unit"] == {"symbol": "ft", "label": {"en": "feet"}}
    assert "unit" not in parameters[REASON]


# ------------------------------------------------- not analyzed on this date

_QUALIFIER_CATEGORIES = [
    {"id": c, "label": {"en": c}}
    for c in (
        "Greater than the reported value",
        "Non-detect, below the dection limit",
        NOT_REPORTED,
    )
]


def _chemistry_provider(edr_coverage_provider, analytes):
    """A water_chemistry provider whose qualifiers have the contract's
    categories, as discovery would leave them."""
    provider = edr_coverage_provider("water_chemistry")
    provider._lexicon_categories = {
        f"{name} qualifier": _QUALIFIER_CATEGORIES for name in analytes
    }
    return provider


def test_an_analyte_with_no_reading_on_a_date_is_not_reported(edr_coverage_provider):
    may, june = date(2024, 5, 1), date(2024, 6, 1)
    provider = _chemistry_provider(edr_coverage_provider, ["Ca", "Mg"])

    ranges = provider._coverage_collection(
        [
            _analyte(may, "Ca", 52.1, "mg/L"),
            _analyte(may, "Mg", 10.3, "mg/L"),
            _analyte(june, "Ca", 48.0, "mg/L"),
        ]
    )["coverages"][0]["ranges"]

    assert ranges["Mg"]["values"] == [10.3, None]
    assert ranges["Mg qualifier"]["values"] == [None, NOT_REPORTED]
    # Ca was read on both dates; its unqualified readings stay null
    assert ranges["Ca qualifier"]["values"] == [None, None]


def test_a_null_reading_keeps_its_own_qualifier(edr_coverage_provider):
    """A reading stored as null with a qualifier is a reading: its slot is
    filled, so it is not overwritten with NOT_REPORTED."""
    provider = _chemistry_provider(edr_coverage_provider, ["As"])

    ranges = provider._coverage_collection(
        [
            _analyte(
                datetime(2024, 5, 1),
                "As",
                None,
                "mg/L",
                "Non-detect, below the detection limit",
            )
        ]
    )["coverages"][0]["ranges"]

    assert ranges["As"]["values"] == [None]
    assert ranges["As qualifier"]["values"] == ["Non-detect, below the detection limit"]


def test_not_reported_is_decided_per_axis_value(edr_coverage_provider):
    """Rows from two samples on one date share an axis value, so an analyte
    read in either sample is reported on that date."""
    when = date(2024, 5, 1)
    provider = _chemistry_provider(edr_coverage_provider, ["Ca", "Mg"])

    ranges = provider._coverage_collection(
        [_analyte(when, "Ca", 52.1, "mg/L"), _analyte(when, "Mg", 10.3, "mg/L")]
    )["coverages"][0]["ranges"]

    assert ranges["Ca qualifier"]["values"] == [None]
    assert ranges["Mg qualifier"]["values"] == [None]


def test_unselected_analytes_are_not_filled(edr_coverage_provider):
    """Only qualifiers in the response are filled: an analyte left out by
    parameter-name gets no range at all."""
    may, june = date(2024, 5, 1), date(2024, 6, 1)
    provider = _chemistry_provider(edr_coverage_provider, ["Ca", "Mg"])

    ranges = provider._coverage_collection(
        [
            _analyte(may, "Ca", 52.1, "mg/L"),
            _analyte(may, "Mg", 10.3, "mg/L"),
            _analyte(june, "Ca", 48.0, "mg/L"),
        ],
        select_properties=["Ca", "Ca qualifier"],
    )["coverages"][0]["ranges"]

    assert set(ranges) == {"Ca", "Ca qualifier"}


def test_a_qualifier_without_the_category_is_never_filled(edr_coverage_provider):
    """Water-level reasons do not include NOT_REPORTED, so a reason slot with
    no reading stays null."""
    provider = edr_coverage_provider("manual_waterlevels")
    provider._lexicon_categories = {
        REASON: [{"id": "Site was dry", "label": {"en": "Site was dry"}}]
    }
    other_level = "groundwater level way way way below ground surface"
    second = _reading(datetime(2024, 1, 2), 8000.0, "Site was dry")
    second["observation_parameter_name"] = other_level

    ranges = provider._coverage_collection(
        [_reading(datetime(2024, 1, 1), 42.0, "Site was dry"), second]
    )["coverages"][0]["ranges"]

    assert ranges[LEVEL]["values"] == [42.0, None]
    assert NOT_REPORTED not in ranges[REASON]["values"]


def _uncategorized_warnings(caplog) -> list[str]:
    return [
        r.getMessage()
        for r in caplog.records
        if r.name == "core.edr_provider"
        and r.levelno == logging.WARNING
        and "is not a term in lexicon category" in r.getMessage()
    ]


def test_an_uncategorized_value_is_logged_once_per_request(
    edr_coverage_provider, caplog
):
    """An unmapped legacy code on many readings logs one warning per
    (parameter, value) with a reading count, not one per reading."""
    provider = _chemistry_provider(edr_coverage_provider, ["As", "Pb"])
    rows = [
        _analyte(date(2024, 5, 1), "As", 0.001, "mg/L", "M"),
        _analyte(date(2024, 6, 1), "As", 0.002, "mg/L", "M"),
        _analyte(date(2024, 7, 1), "As", 0.003, "mg/L", "M"),
        _analyte(date(2024, 7, 1), "Pb", 0.004, "mg/L", "M"),
    ]
    rows[1]["thing_id"] = 2

    with caplog.at_level(logging.WARNING, logger="core.edr_provider"):
        coverages = provider._coverage_collection(rows)["coverages"]

    # still published as recorded
    assert [c["ranges"]["As qualifier"]["values"] for c in coverages] == [
        ["M", "M"],
        ["M"],
    ]

    assert _uncategorized_warnings(caplog) == [
        "ogc_water_chemistry: 'As qualifier' value 'M' is not a term in "
        "lexicon category 'edr_water_chemistry_qualifiers'; published as "
        "'M' in 3 reading(s) in this request, at things with ids 1, 2.",
        "ogc_water_chemistry: 'Pb qualifier' value 'M' is not a term in "
        "lexicon category 'edr_water_chemistry_qualifiers'; published as "
        "'M' in 1 reading(s) in this request, at things with ids 1.",
    ]


def test_an_uncategorized_value_names_every_thing(edr_coverage_provider, caplog):
    """Every thing carrying the value is named, uncapped and in numeric
    order (10 after 9, not after 1), so the log shows where the data is."""
    provider = _chemistry_provider(edr_coverage_provider, ["As"])
    rows = []
    for thing_id in range(1, 14):
        row = _analyte(date(2024, 5, 1), "As", 0.001, "mg/L", "M")
        row["thing_id"] = thing_id
        rows.append(row)

    with caplog.at_level(logging.WARNING, logger="core.edr_provider"):
        provider._coverage_collection(rows)

    assert _uncategorized_warnings(caplog) == [
        "ogc_water_chemistry: 'As qualifier' value 'M' is not a term in "
        "lexicon category 'edr_water_chemistry_qualifiers'; published as "
        "'M' in 13 reading(s) in this request, at things with ids "
        "1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13."
    ]


# ------------------------------------------------------ independent axis type


def _initialized_provider(monkeypatch, collection_id):
    """Run StationEDRProvider.__init__ for a collection, without discovery
    (which needs Postgres)."""
    monkeypatch.setattr(StationEDRProvider, "get_fields", lambda self: {})
    collection = next(c for c in EDR_COLLECTIONS if c["id"] == collection_id)
    return StationEDRProvider(
        {
            "name": "core.edr_provider.StationEDRProvider",
            "type": "edr",
            "id_field": "id",
            "table": collection["table"],
            "data": {},
            "parameter_columns": collection["parameter_columns"],
            "station_properties": collection["station_properties"],
            "independent_axis": collection["independent_axis"],
            "instance_field": None,
        }
    )


@pytest.mark.parametrize(
    "collection_id, raw, formatted",
    [
        # timestamped readings keep their time of day
        ("manual_waterlevels", datetime(2024, 1, 1, 9, 30), "2024-01-01T09:30:00"),
        # chemistry is per date (the view casts CollectionDate to a date)
        ("water_chemistry", date(2024, 5, 1), "2024-05-01"),
    ],
)
def test_axis_type_picks_the_axis_formatter(monkeypatch, collection_id, raw, formatted):
    """__init__ formats the t axis by the collection's independent_axis
    type: datetime.isoformat for "datetime", date.isoformat for "date"."""
    provider = _initialized_provider(monkeypatch, collection_id)

    assert provider.independent_axis_transformer(raw) == formatted


def test_every_edr_collection_declares_its_axis_type():
    """__init__ picks the axis formatter from this key, so a collection
    without it -- or with a type it does not handle -- cannot format its
    axis."""
    for collection in EDR_COLLECTIONS:
        assert collection["independent_axis"]["type"] in {
            "date",
            "datetime",
        }, collection["id"]


# --------------------------------------------------------- unlabelled units


def _unlabelled_unit_warnings(caplog) -> list[str]:
    return [
        r.getMessage()
        for r in caplog.records
        if r.name == "core.edr_provider" and "has no label of its own" in r.getMessage()
    ]


def test_an_unlabelled_unit_is_logged_once_naming_its_parameters(
    edr_coverage_provider, monkeypatch, caplog
):
    """A symbol whose label is the symbol itself -- a spelling the view
    passed through unmapped -- gets one warning listing every parameter
    using it, not one per parameter."""
    provider = _discovering_provider(
        edr_coverage_provider,
        monkeypatch,
        "water_chemistry",
        [
            _unit_row("Calcium", "ppm", 5, "ppm"),
            _unit_row("Sodium", "ppm", 3, "ppm"),
            _unit_row("Magnesium", "mg/L", 9, "milligrams per liter"),
        ],
    )

    with caplog.at_level(logging.WARNING, logger="core.edr_provider"):
        provider.get_fields()

    warnings = _unlabelled_unit_warnings(caplog)
    assert len(warnings) == 1
    assert "'ppm'" in warnings[0]
    assert "'Calcium', 'Sodium'" in warnings[0]
    assert "Magnesium" not in warnings[0]


def test_null_units_are_not_logged_as_unlabelled(
    edr_coverage_provider, monkeypatch, caplog
):
    """A qualifier has no unit columns, so discovery reads its symbol and
    label as NULL; a unitless ratio has a null symbol too. Neither is an
    unlabelled unit."""
    rows = {
        "observation_parameter_name": [
            _unit_row("Sr87:Sr86", None, 4),
            _unit_row("Calcium", "mg/L", 5, "milligrams per liter"),
        ],
        "observation_qualifier_name": [
            _unit_row("Sr87:Sr86 qualifier", None, 4),
            _unit_row("Calcium qualifier", None, 5),
        ],
    }
    provider = edr_coverage_provider("water_chemistry")
    provider._fields = {}
    monkeypatch.setattr(
        provider,
        "_fetch",
        lambda sql, params=None: next(
            (v for k, v in rows.items() if f"{k} AS parameter_name" in sql), []
        ),
    )
    monkeypatch.setattr(
        provider,
        "_create_lexicon_categories",
        lambda category: [{"id": NOT_REPORTED, "label": {"en": NOT_REPORTED}}],
    )

    with caplog.at_level(logging.WARNING, logger="core.edr_provider"):
        provider.get_fields()

    assert _unlabelled_unit_warnings(caplog) == []


# ------------------------------------------------------ discovery cache


def _counting_provider(
    edr_coverage_provider, monkeypatch, rows, calls, qualifier_rows=()
):
    """A water_chemistry provider whose discovery query returns ``rows`` for
    its measured parameters and ``qualifier_rows`` for its qualifiers,
    appending each discovery query to ``calls``."""
    provider = edr_coverage_provider("water_chemistry")
    provider._fields = {}

    def fetch(sql, params=None):
        calls.append(sql)
        if "observation_parameter_name AS parameter_name" in sql:
            return rows
        if "observation_qualifier_name AS parameter_name" in sql:
            return list(qualifier_rows)
        return []

    monkeypatch.setattr(provider, "_fetch", fetch)
    monkeypatch.setattr(
        provider,
        "_create_lexicon_categories",
        lambda category: [{"id": NOT_REPORTED, "label": {"en": NOT_REPORTED}}],
    )
    return provider


_CACHE_ROWS = [
    _unit_row("CF", "mS/cm", 3, "millisiemens per centimeter"),
    _unit_row("CF", "µS/cm", 721, "microsiemens per centimeter"),
    _unit_row("Calcium", "mg/L", 50, "milligrams per liter"),
]


def test_a_second_provider_within_the_ttl_reuses_the_discovery(
    edr_coverage_provider, monkeypatch
):
    """pygeoapi builds a provider per request; the second one for the same
    relation runs no discovery query, and gets every discovered map, not
    only the fields."""
    calls = []
    first = _counting_provider(
        edr_coverage_provider,
        monkeypatch,
        _CACHE_ROWS,
        calls,
        qualifier_rows=[_unit_row("Calcium qualifier", None, 50)],
    )
    first_fields = first.get_fields()
    assert calls
    assert set(first._lexicon_categories) == {"Calcium qualifier"}

    calls.clear()
    second = _counting_provider(edr_coverage_provider, monkeypatch, [], calls)
    assert second.get_fields() == first_fields
    assert calls == []
    assert second._kept_units == first._kept_units == {"CF": "µS/cm"}
    assert second._unit_labels == first._unit_labels
    assert second._lexicon_categories == first._lexicon_categories
    assert second._published_units == first._published_units


def test_a_unit_arriving_while_the_cache_is_warm_is_not_published(
    edr_coverage_provider, monkeypatch
):
    """Calcium was discovered with only mg/L rows, so it is not a mixed-unit
    parameter in _kept_units. A µg/L row reaching the view before the cached
    discovery expires must be skipped, not published as mg/L."""
    calls = []
    _counting_provider(
        edr_coverage_provider, monkeypatch, _CACHE_ROWS, calls
    ).get_fields()
    warm = _counting_provider(edr_coverage_provider, monkeypatch, [], calls)
    warm.get_fields()
    assert "Calcium" not in warm._kept_units

    def row(symbol):
        return {
            "observation_parameter_name": "Calcium",
            "observation_unit_symbol": symbol,
            "observation_qualifier_name": "Calcium qualifier",
        }

    assert not warm._is_off_unit(row("mg/L"))
    assert warm._is_off_unit(row("µg/L"))


def test_a_parameter_arriving_while_the_cache_is_warm_is_not_published(
    edr_coverage_provider, monkeypatch
):
    """A parameter the cached discovery never saw has no chosen unit, so its
    rows (mg/L and µg/L alike) would be published under the first row's
    unit. They are skipped, qualifier and all, until the cache expires."""
    calls = []
    _counting_provider(
        edr_coverage_provider, monkeypatch, _CACHE_ROWS, calls
    ).get_fields()
    warm = _counting_provider(edr_coverage_provider, monkeypatch, [], calls)
    warm.get_fields()

    for symbol in ("mg/L", "µg/L"):
        assert warm._is_off_unit(
            {
                "observation_parameter_name": "Sodium",
                "observation_unit_symbol": symbol,
                "observation_qualifier_name": "Sodium qualifier",
            }
        )


def test_a_failed_discovery_does_not_skip_undiscovered_parameters(
    edr_coverage_provider, monkeypatch
):
    """Without a complete discovery there is nothing to compare against, so
    rows are not skipped for being undiscovered."""
    provider = edr_coverage_provider("water_chemistry")
    provider._fields = {}

    def fail(sql, params=None):
        raise ProviderConnectionError("relation does not exist")

    monkeypatch.setattr(provider, "_fetch", fail)
    provider.get_fields()

    assert not provider._is_off_unit(
        {
            "observation_parameter_name": "Sodium",
            "observation_unit_symbol": "mg/L",
            "observation_qualifier_name": "Sodium qualifier",
        }
    )


def test_discovery_runs_again_once_the_ttl_has_passed(
    edr_coverage_provider, monkeypatch
):
    import core.edr_provider as edr_provider

    now = [1000.0]
    monkeypatch.setattr(edr_provider.time, "monotonic", lambda: now[0])

    calls = []
    _counting_provider(
        edr_coverage_provider, monkeypatch, _CACHE_ROWS, calls
    ).get_fields()

    now[0] += edr_provider.FIELD_CACHE_TTL_SECONDS - 1
    calls.clear()
    _counting_provider(edr_coverage_provider, monkeypatch, [], calls).get_fields()
    assert calls == []

    now[0] += 2
    rediscovered = _counting_provider(
        edr_coverage_provider,
        monkeypatch,
        [_unit_row("Sodium", "mg/L", 7, "milligrams per liter")],
        calls,
    )
    assert set(rediscovered.get_fields()) == {"Sodium"}
    assert calls


def test_mutating_a_returned_field_does_not_leak_into_the_next_call(
    edr_coverage_provider, monkeypatch
):
    """pygeoapi's get_collection_schema edits the returned dicts in place;
    neither the provider's own fields nor the cache may see it."""
    calls = []
    first = _counting_provider(edr_coverage_provider, monkeypatch, _CACHE_ROWS, calls)
    fields = first.get_fields()
    fields["CF"]["x-ogc-role"] = "primary-geometry"
    fields["CF"].pop("x-ogc-unit")
    first._kept_units["CF"] = "mS/cm"

    assert first.get_fields()["CF"]["x-ogc-unit"] == "µS/cm"
    assert "x-ogc-role" not in first.get_fields()["CF"]

    second = _counting_provider(edr_coverage_provider, monkeypatch, [], calls)
    assert second.get_fields()["CF"]["x-ogc-unit"] == "µS/cm"
    assert "x-ogc-role" not in second.get_fields()["CF"]
    assert second._kept_units == {"CF": "µS/cm"}


def test_a_failed_discovery_is_not_cached(edr_coverage_provider, monkeypatch):
    """The view may not exist yet (OpenAPI generation before migrate); the
    empty field set that leaves must not stick for the TTL."""
    missing = edr_coverage_provider("water_chemistry")
    missing._fields = {}

    def fail(sql, params=None):
        raise ProviderConnectionError("relation does not exist")

    monkeypatch.setattr(missing, "_fetch", fail)
    assert missing.get_fields() == {}

    calls = []
    later = _counting_provider(edr_coverage_provider, monkeypatch, _CACHE_ROWS, calls)
    assert set(later.get_fields()) == {"CF", "Calcium"}
    assert calls


def test_providers_for_other_databases_do_not_share_a_discovery(
    edr_coverage_provider, monkeypatch
):
    calls = []
    _counting_provider(
        edr_coverage_provider, monkeypatch, _CACHE_ROWS, calls
    ).get_fields()

    calls.clear()
    other = _counting_provider(edr_coverage_provider, monkeypatch, [], calls)
    other._conn_args = {"dbname": "another_database"}
    assert other.get_fields() == {}
    assert calls
