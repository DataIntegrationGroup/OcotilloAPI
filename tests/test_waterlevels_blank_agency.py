"""BDMS-1687: water levels with a blank MeasuringAgency are transferred, and
every transferred level records who supplied it."""

from types import SimpleNamespace

import pandas as pd
import pytest

import transfers.waterlevels_transfer as waterlevels_module
from transfers.util import filter_by_valid_measuring_agency
from transfers.waterlevels_transfer import WaterLevelTransferer

REPORTED = "Reported by person other than driller owner agency"


def test_blank_agency_levels_pass_the_agency_filter():
    df = pd.DataFrame(
        {
            "GlobalID": ["nmbgmr", "none", "empty", "usgs"],
            "MeasuringAgency": ["NMBGMR", None, "  ", "USGS"],
        }
    )

    kept = set(filter_by_valid_measuring_agency(df)["GlobalID"])

    assert kept == {"nmbgmr", "none", "empty"}


@pytest.fixture
def transferer(monkeypatch):
    t = WaterLevelTransferer.__new__(WaterLevelTransferer)
    t._lexicon_terms = {REPORTED, "Measured by NMBGMR staff"}
    codes = {
        "LU_DataSource:R": REPORTED,
        "LU_DataSource:S": "Measured by NMBGMR staff",
    }
    monkeypatch.setattr(
        waterlevels_module.lexicon_mapper,
        "map_value",
        lambda value, default=None: codes.get(value, default),
    )
    return t


def test_blank_agency_level_records_its_source(transferer):
    row = SimpleNamespace(MeasuringAgency=None, DataSource="R")

    provenance = transferer._make_sample_provenance_row(None, row, 7, "public")

    assert provenance == {
        "target_id": 7,
        "target_table": "sample",
        "field_name": None,
        "source_type": REPORTED,
        "source_reference": (
            "NM_Aquifer WaterLevels: MeasuringAgency=(blank); DataSource=R"
        ),
        "release_status": "public",
    }


def test_bureau_level_records_agency_and_source(transferer):
    row = SimpleNamespace(MeasuringAgency="NMBGMR", DataSource="S")

    provenance = transferer._make_sample_provenance_row(None, row, 8, "private")

    assert provenance["source_type"] == "Measured by NMBGMR staff"
    assert provenance["source_reference"] == (
        "NM_Aquifer WaterLevels: MeasuringAgency=NMBGMR; DataSource=S"
    )


def test_unknown_source_code_keeps_reference_but_no_lexicon_term(transferer):
    # An unmapped code must not reach the lexicon foreign key, or the whole
    # PointID group would fail to commit.
    row = SimpleNamespace(MeasuringAgency=None, DataSource="Q")

    provenance = transferer._make_sample_provenance_row(None, row, 9, "public")

    assert provenance["source_type"] is None
    assert provenance["source_reference"].endswith("DataSource=Q")


def test_level_without_agency_or_source_records_nothing(transferer):
    row = SimpleNamespace(MeasuringAgency=float("nan"), DataSource=None)

    assert transferer._make_sample_provenance_row(None, row, 10, "public") is None


def test_sample_provenance_row_persists_and_resolves(
    groundwater_level_sample, monkeypatch
):
    from db import DataProvenance
    from db.engine import session_ctx

    monkeypatch.setattr(
        waterlevels_module.lexicon_mapper,
        "map_value",
        lambda value, default=None: default,
    )
    transferer = WaterLevelTransferer.__new__(WaterLevelTransferer)
    row = SimpleNamespace(MeasuringAgency=None, DataSource="Q")

    with session_ctx() as session:
        values = transferer._make_sample_provenance_row(
            session, row, groundwater_level_sample.id, "draft"
        )
        provenance = DataProvenance(**values)
        session.add(provenance)
        session.commit()
        try:
            assert provenance.target.id == groundwater_level_sample.id
        finally:
            session.delete(provenance)
            session.commit()
