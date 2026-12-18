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

from core.dependencies import amp_viewer_function
from main import app
from services.sensor_health import (
    Source,
    SourceNotConfigured,
    SourceSensor,
    build_report,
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


def test_wellntel_keeps_a_silent_known_well():
    sensors = wellntel.sensors_from_records(
        [record(8, 41.2), record(4, 41.3), record(0, 41.25)]
    )
    by_name = {s.serial_no: s for s in sensors}
    assert by_name["Gaume Well"].point_id == "WL-0036"
    assert len(by_name["Gaume Well"].readings) == 3
    assert by_name["Moss Farms Well"].readings == []


def _source(id_, fetch):
    return Source(id=id_, label=id_.title(), fetch=fetch)


def test_report_evaluates_every_source_the_same_way_and_isolates_failures():
    async def good(now):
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

    async def unconfigured(now):
        raise SourceNotConfigured("No key.")

    async def broken(now):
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
    app.dependency_overrides[amp_viewer_function] = override_authentication()
    try:
        response = client.get("/sensor-health")
    finally:
        app.dependency_overrides = {}
    assert response.status_code == 200
    body = response.json()
    assert body["sensors"] == []
    assert {"id": "wellntel", "status": "not_configured"}.items() <= {
        k: v for k, v in body["sources"][0].items() if k in ("id", "status")
    }.items()
