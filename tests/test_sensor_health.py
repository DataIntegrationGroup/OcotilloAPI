# ===============================================================================
# Copyright 2026 ross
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
"""GET /sensor-health and its sources. Vendor calls go through
``httpx.MockTransport``; no live network."""

import asyncio
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from fastapi.routing import iter_route_contexts

from core.dependencies import amp_editor_function, amp_viewer_function
from db.engine import session_ctx
from main import app
from services.sensor_health import (
    Deployed,
    Source,
    SourceNotConfigured,
    SourceSensor,
    active_deployments,
    build_report,
    diverhub,
    wellntel,
)
from tests import client, override_authentication

NOW = datetime(2026, 12, 17, 12, 0, tzinfo=UTC)


def run(coro):
    return asyncio.run(coro)


def record(hours_ago, depth, well="Gaume Well"):
    when = (NOW - timedelta(hours=hours_ago)).strftime("%Y-%m-%d %H:%M:%S")
    return {"wellname": well, "timestamp": when, "depth": depth, "temperature": 700}


@pytest.fixture
def wellntel_key(monkeypatch):
    monkeypatch.setenv("WELLNTEL_API_KEY", "secret-key")
    monkeypatch.delenv("WELLNTEL_API_URL", raising=False)


def test_wellntel_pages_with_the_key_and_dedupes(wellntel_key):
    pages = [
        [record(8, 41.2), record(4, 41.3)],
        [record(4, 41.3), record(0, 41.25)],
        [],
    ]
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json=pages[len(seen) - 1])

    client_ = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    records = run(wellntel.fetch_readings(NOW - timedelta(days=14), client_))

    assert len(records) == 3
    assert seen[0].headers["Authorization"] == "Key secret-key"
    assert seen[0].url.params["order"] == "ascending"
    assert seen[1].url.params["start"] == pages[0][-1]["timestamp"]


def test_wellntel_without_a_key_is_not_configured(monkeypatch):
    monkeypatch.delenv("WELLNTEL_API_KEY", raising=False)
    with pytest.raises(SourceNotConfigured):
        run(wellntel.fetch_readings(NOW))


class FakeDiverHub:
    """Stands in for DiverHubClient: two projects' points, levels in cm."""

    def __init__(self, levels):
        self.levels = levels
        self.calls = []

    def projects(self):
        return [{"id": 1, "name": "San Acacia"}]

    def monitoring_points(self, project_id):
        return [{"id": 11, "name": "SO-0125"}, {"id": 12, "name": "SO 0999"}]

    def water_levels(self, point_id, start, end, reference):
        self.calls.append((point_id, start, end, reference))
        return iter(self.levels.get(point_id, []))


def test_diverhub_reads_every_point_in_feet_on_the_ground_datum():
    fake = FakeDiverHub({11: [{"dateAndTime": "2026-12-17T11:00:00", "level": 304.8}]})
    points = diverhub.fetch_points(NOW, fake)
    assert [p["name"] for p in points] == ["SO-0125", "SO 0999"]
    assert points[0]["readings"] == [(NOW - timedelta(hours=1), 10.0)]
    assert {c[3] for c in fake.calls} == {3}  # ground surface
    assert fake.calls[0][2] - fake.calls[0][1] == diverhub.FETCH_DAYS * 86400


def test_diverhub_matches_points_to_deployments_by_point_id():
    points = [
        {"id": 11, "name": "so 0125", "readings": [(NOW, 10.0)]},
        {"id": 12, "name": "SO-0999", "readings": []},
    ]
    sensors = diverhub.sensors_from_points(
        points, [deployed("SO-0125", "DI801-77", thing_id=125, interval=60)]
    )
    linked, unlinked = sensors
    assert (linked.point_id, linked.serial_no, linked.thing_id) == (
        "SO-0125",
        "DI801-77",
        125,
    )
    assert linked.interval_minutes == 60
    assert linked.delivery_minutes == 7 * 24 * 60
    assert linked.battery_percent is None
    assert unlinked.thing_id is None
    assert unlinked.next_step == diverhub.UNLINKED_STEP


def test_diverhub_without_credentials_is_not_configured(monkeypatch):
    monkeypatch.delenv("DIVERHUB_USERNAME", raising=False)
    with pytest.raises(SourceNotConfigured):
        run(diverhub.fetch(NOW, []))


def deployed(point_id, serial_no, thing_id=1, interval=None):
    return Deployed(
        point_id=point_id,
        thing_id=thing_id,
        sensor_name=f"sensor {serial_no}",
        serial_no=serial_no,
        model=None,
        installed_on="2025-01-01",
        interval_minutes=interval,
    )


def test_wellntel_matches_readings_to_deployments_from_the_database():
    sensors = wellntel.sensors_from_records(
        [
            record(8, 41.2),
            record(4, 41.3, well="gaume well "),
            record(0, 41.25),
            record(2, 12.0, well="Unknown Well"),
        ],
        [
            deployed("WL-0036", "Gaume Well", thing_id=36, interval=240),
            deployed("EB-165", "Moss Farms Well", thing_id=165),
        ],
    )
    by_point = {s.point_id: s for s in sensors}

    gaume = by_point["WL-0036"]
    assert gaume.thing_id == 36
    assert gaume.interval_minutes == 240
    assert len(gaume.readings) == 3  # case and whitespace don't matter

    # Deployed but silent: still a row, with no readings.
    assert by_point["EB-165"].readings == []

    # Reported by Wellntel but not deployed: a row that says how to link it.
    unlinked = by_point[None]
    assert unlinked.serial_no == "Unknown Well"
    assert unlinked.next_step == wellntel.UNLINKED_STEP


def test_wellntel_matches_on_reservoir_id_and_shows_vendor_fields():
    reading = {
        **record(1, 30.0, well="Somebody's Well"),
        "reservoirid": 4417,
        "batteryvoltage": 36,
        "rssi": -71,
        "givenname": "Pat",
        "surname": "Owner",
    }
    [sensor] = wellntel.sensors_from_records([reading], [deployed("SA-0240", "4417")])
    assert sensor.point_id == "SA-0240"
    assert len(sensor.readings) == 1
    extras = {e["label"]: e["value"] for e in sensor.vendor_extras}
    assert sensor.battery_voltage == 3.6
    assert extras["Signal (RSSI)"] == "-71"
    # The owner's name never leaves the source.
    assert "Pat" not in str(sensor.vendor_extras)


def test_wellntel_dedupes_on_the_reading_id(wellntel_key):
    pages = [[{**record(1, 30.0), "id": 9}, {**record(1, 30.0), "id": 9}], []]
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(200, json=pages[len(calls) - 1])

    client_ = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    assert len(run(wellntel.fetch_readings(NOW, client_))) == 1


def test_wellntel_matches_on_point_id_when_the_serial_differs():
    sensors = wellntel.sensors_from_records(
        [record(1, 30.0, well="SA-0240")], [deployed("SA-0240", "WN-123")]
    )
    assert [(s.point_id, len(s.readings)) for s in sensors] == [("SA-0240", 1)]


def test_active_deployments_reads_the_database(sensor_to_water_well_thing_deployment):
    with session_ctx() as session:
        rows = active_deployments(session, ("Pressure Transducer",))
        assert active_deployments(session, ()) == []
    mine = [
        r for r in rows if r.thing_id == sensor_to_water_well_thing_deployment.thing_id
    ]
    assert mine
    assert mine[0].point_id == "Test Well"
    assert mine[0].interval_minutes == 24 * 60
    assert mine[0].installed_on == "2023-01-01"


def _source(id_, fetch):
    return Source(id=id_, label=id_.title(), fetch=fetch)


def test_report_evaluates_every_source_the_same_way_and_isolates_failures():
    async def good(now, deployed):
        return [
            SourceSensor(
                sensor_type="Acoustic",
                serial_no="A-1",
                point_id=None,
                readings=[(now - timedelta(hours=h), 40.0) for h in (8, 4, 0)],
                vendor_name="Vendor A",
            ),
            SourceSensor(
                sensor_type="Pressure",
                serial_no="P-1",
                point_id=None,
                readings=[],
                vendor_name="Vendor B",
                battery_percent=50,
            ),
        ]

    async def unconfigured(now, deployed):
        raise SourceNotConfigured("No key.")

    async def broken(now, deployed):
        raise RuntimeError("boom")

    report = run(
        build_report(
            None,
            NOW,
            [
                _source("good", good),
                _source("unconfigured", unconfigured),
                _source("broken", broken),
            ],
        )
    )

    statuses = {s["id"]: s["status"] for s in report["sources"]}
    assert statuses == {
        "good": "ok",
        "unconfigured": "not_configured",
        "broken": "error",
    }
    # Problems first: the silent sensor leads.
    assert [r["serial_no"] for r in report["sensors"]] == ["P-1", "A-1"]
    assert report["sensors"][0]["status"] == "critical"
    assert report["sensors"][1]["status"] == "ok"


def test_route_answers_with_unconfigured_sources(monkeypatch):
    monkeypatch.delenv("WELLNTEL_API_KEY", raising=False)
    monkeypatch.delenv("DIVERHUB_USERNAME", raising=False)
    monkeypatch.delenv("DIVERHUB_PASSWORD", raising=False)
    app.dependency_overrides[amp_editor_function] = override_authentication()
    try:
        response = client.get("/sensor-health")
    finally:
        app.dependency_overrides = {}
    assert response.status_code == 200
    body = response.json()
    assert body["sensors"] == []
    assert {s["id"]: s["status"] for s in body["sources"]} == {
        "diverhub": "not_configured",
        "wellntel": "not_configured",
    }


def test_route_is_gated_on_amp_editor():
    """Sensor health shares HydroSync's gate: AMP.Editor, not AMP.Viewer."""
    route = next(
        r
        for r in iter_route_contexts(app.routes)
        if (r.path_format or r.path) == "/sensor-health"
    )
    calls = {d.call for d in route.dependant.dependencies}
    assert amp_editor_function in calls
    assert amp_viewer_function not in calls
