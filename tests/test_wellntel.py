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
"""Tests for the Wellntel readings proxy. No live network: the upstream call
goes through ``httpx.MockTransport``."""

import asyncio

import httpx
import pytest
from fastapi import HTTPException

from api.wellntel import DEFAULT_WELLNTEL_API_URL, fetch_wellntel_readings
from core.dependencies import amp_viewer_function
from main import app
from tests import client, override_authentication

RECORDS = [
    {"wellname": "Gaume Well", "timestamp": "2026-12-17 08:00:00", "depth": 41.2},
    {"wellname": "Gaume Well", "timestamp": "2026-12-17 12:00:00", "depth": 41.3},
]


def run(coro):
    return asyncio.run(coro)


def mock_client(handler) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


@pytest.fixture
def wellntel_key(monkeypatch):
    monkeypatch.setenv("WELLNTEL_API_KEY", "secret-key")
    monkeypatch.delenv("WELLNTEL_API_URL", raising=False)


def test_forwards_paging_and_key_and_returns_records(wellntel_key):
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url.copy_with(query=None))
        seen["params"] = dict(request.url.params)
        seen["auth"] = request.headers.get("Authorization")
        return httpx.Response(200, json=RECORDS)

    result = run(
        fetch_wellntel_readings(
            start="2026-12-03 00:00:00",
            count=1000,
            order="ascending",
            client=mock_client(handler),
        )
    )

    assert result == RECORDS
    assert seen["url"] == f"{DEFAULT_WELLNTEL_API_URL}/readings"
    assert seen["params"] == {
        "start": "2026-12-03 00:00:00",
        "count": "1000",
        "order": "ascending",
    }
    assert seen["auth"] == "Key secret-key"


def test_no_key_is_503(monkeypatch):
    monkeypatch.delenv("WELLNTEL_API_KEY", raising=False)
    with pytest.raises(HTTPException) as exc:
        run(fetch_wellntel_readings(start="x", count=1, order="ascending"))
    assert exc.value.status_code == 503


def test_upstream_error_is_502_without_echoing_the_body(wellntel_key):
    client_ = mock_client(lambda r: httpx.Response(401, text="account 123 secret"))
    with pytest.raises(HTTPException) as exc:
        run(
            fetch_wellntel_readings(
                start="x", count=1, order="ascending", client=client_
            )
        )
    assert exc.value.status_code == 502
    assert "secret" not in exc.value.detail


def test_unreachable_upstream_is_502(wellntel_key):
    def handler(request):
        raise httpx.ConnectError("down", request=request)

    with pytest.raises(HTTPException) as exc:
        run(
            fetch_wellntel_readings(
                start="x", count=1, order="ascending", client=mock_client(handler)
            )
        )
    assert exc.value.status_code == 502


def test_non_list_payload_is_502(wellntel_key):
    client_ = mock_client(lambda r: httpx.Response(200, json={"error": "nope"}))
    with pytest.raises(HTTPException) as exc:
        run(
            fetch_wellntel_readings(
                start="x", count=1, order="ascending", client=client_
            )
        )
    assert exc.value.status_code == 502


def test_route_without_a_key_answers_503(monkeypatch):
    monkeypatch.delenv("WELLNTEL_API_KEY", raising=False)
    app.dependency_overrides[amp_viewer_function] = override_authentication()
    try:
        response = client.get(
            "/wellntel/readings", params={"start": "2026-12-03 00:00:00"}
        )
    finally:
        app.dependency_overrides = {}
    assert response.status_code == 503


def test_route_rejects_an_oversized_page():
    app.dependency_overrides[amp_viewer_function] = override_authentication()
    try:
        response = client.get(
            "/wellntel/readings", params={"start": "x", "count": 5000}
        )
    finally:
        app.dependency_overrides = {}
    assert response.status_code == 422
