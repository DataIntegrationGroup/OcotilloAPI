"""BDMS-1686: wells with a blank WellData.DataSource that carry measurements
are transferred; bare ones are not."""

import pandas as pd
import pytest

import transfers.util as util


def _legacy_tables(**overrides) -> dict[str, pd.DataFrame]:
    tables = {
        "ProjectLocations": pd.DataFrame(
            {"PointID": ["WLN-1"], "ProjectName": ["Water Level Network"]}
        ),
        "WaterLevels": pd.DataFrame(
            {
                "PointID": ["WL-NMBGMR", "WL-USGS"],
                "MeasuringAgency": ["NMBGMR", "USGS"],
            }
        ),
        "WellPhotos": pd.DataFrame({"PointID": pd.Series([], dtype=str)}),
        "OwnerLink": pd.DataFrame({"LocationId": pd.Series([], dtype=str)}),
        "Location": pd.DataFrame(
            {
                "LocationId": pd.Series([], dtype=str),
                "PointID": pd.Series([], dtype=str),
            }
        ),
        "WaterLevelsContinuous_Pressure": pd.DataFrame({"PointID": ["CONT-1"]}),
        "WaterLevelsContinuous_Acoustic": pd.DataFrame(
            {"PointID": pd.Series([], dtype=str)}
        ),
        "Chemistry_SampleInfo": pd.DataFrame(
            {"LocationId": ["AAAAAAAA-0000-0000-0000-000000000001"]}
        ),
    }
    tables.update(overrides)
    return tables


@pytest.fixture
def legacy_tables(monkeypatch):
    tables = _legacy_tables()

    def fake_read_csv(name, *args, **kw):
        df = tables[name].copy()
        usecols = kw.get("usecols")
        return df[usecols] if usecols else df

    monkeypatch.setattr(util, "read_csv", fake_read_csv)
    return tables


def _wells(rows):
    return pd.DataFrame(rows, columns=["PointID", "DataSource", "LocationId"])


def test_blank_datasource_wells_with_measurements_are_transferred(legacy_tables):
    wells = _wells(
        [
            ("WL-NMBGMR", None, "loc-1"),
            ("CONT-1", "", "loc-2"),
            ("CHEM-1", None, "aaaaaaaa-0000-0000-0000-000000000001"),
            ("BARE-1", None, "loc-4"),
        ]
    )

    kept = set(util.get_transferable_wells(wells)["PointID"])

    assert kept == {"WL-NMBGMR", "CONT-1", "CHEM-1"}


def test_blank_datasource_well_with_only_usgs_levels_stays_out(legacy_tables):
    # USGS levels are not transferred, so the well would arrive empty.
    wells = _wells([("WL-USGS", None, "loc-1")])

    assert util.get_transferable_wells(wells).empty


def test_measurements_do_not_rescue_a_datasource_marked_no(legacy_tables):
    # A DataSource vetted "NO" is excluded on purpose; the new rule only
    # covers blanks.
    wells = _wells([("WL-NMBGMR", "Bernalillo County", "loc-1")])

    assert util.get_transferable_wells(wells).empty
