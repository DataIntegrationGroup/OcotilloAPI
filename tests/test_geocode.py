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
"""Tests for the Census geocoder proxy (BDMS-1648).

The HTTP call is exercised through ``httpx.MockTransport`` injected into
``request_census_match`` — no monkeypatching, no live network. The recorded
sample in ``tests/data/census_sample_100.json`` is the 100-row NM address sample
of 2026-12-02 replayed against Census once on 2026-12-10: 80 of the 100 match,
which is the same 80 the sample CSV had recorded.
"""

import asyncio
import json
from pathlib import Path

import httpx
import pytest

from api.geocode import (
    CENSUS_BENCHMARK,
    CENSUS_URL,
    normalize_census_match,
    request_census_match,
)
from api.geocode import router as geocode_router
from core.dependencies import viewer_function
from main import app
from tests import client, override_authentication

DATA_PATH = Path(__file__).parent / "data" / "census_sample_100.json"
SAMPLE_QUERY = "3308 N Fowler St, Hobbs, NM 88240"
MATCHED_ADDRESS = "3308 N FOWLER ST, HOBBS, NM, 88240"

MATCH_PAYLOAD = {
    "result": {
        "addressMatches": [
            {
                "matchedAddress": MATCHED_ADDRESS,
                "coordinates": {"x": -103.134427, "y": 32.749044},
                "addressComponents": {
                    "fromAddress": "3308",
                    "streetName": "FOWLER",
                    "suffixType": "ST",
                    "city": "HOBBS",
                    "state": "NM",
                    "zip": "88240",
                },
            }
        ]
    }
}


@pytest.fixture(scope="module", autouse=True)
def override_dependencies_fixture():
    app.dependency_overrides[viewer_function] = override_authentication()
    yield
    app.dependency_overrides = {}


def _client(handler) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def _match(payload, handler=None) -> dict | None:
    def respond(request: httpx.Request) -> httpx.Response:
        if handler is not None:
            return handler(request)
        return httpx.Response(200, json=payload)

    return asyncio.run(request_census_match(SAMPLE_QUERY, client=_client(respond)))


# ---------------------------------------------------------------- normalisation
def test_first_address_match_is_normalised():
    match = _match(MATCH_PAYLOAD)

    assert match == {
        "label": MATCHED_ADDRESS,
        "center": [-103.134427, 32.749044],
        "source": "census",
        "precision": "interpolated",
    }


def test_sends_the_benchmark_and_format_census_expects():
    seen: list[httpx.Request] = []

    def capture(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=MATCH_PAYLOAD)

    asyncio.run(request_census_match(SAMPLE_QUERY, client=_client(capture)))

    assert len(seen) == 1
    assert str(seen[0].url.copy_with(query=None)) == CENSUS_URL
    assert seen[0].url.params["address"] == SAMPLE_QUERY
    assert seen[0].url.params["benchmark"] == CENSUS_BENCHMARK
    assert seen[0].url.params["format"] == "json"


def test_no_match_is_none():
    assert _match({"result": {"addressMatches": []}}) is None


def test_missing_result_key_is_none():
    assert _match({}) is None
    assert normalize_census_match(None) is None
    assert (
        normalize_census_match(
            {"result": {"addressMatches": [{"matchedAddress": "x"}]}}
        )
        is None
    )


# ------------------------------------------------------------------- failures
def test_timeout_is_none():
    def timeout(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("census did not answer")

    assert _match(None, handler=timeout) is None


def test_connect_error_is_retried_once_then_none():
    calls: list[int] = []

    def refuse(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        raise httpx.ConnectError("connection refused")

    assert _match(None, handler=refuse) is None
    assert len(calls) == 2


def test_upstream_500_is_none():
    assert (
        _match(None, handler=lambda request: httpx.Response(500, text="boom")) is None
    )


def test_malformed_json_is_none():
    assert (
        _match(
            None,
            handler=lambda request: httpx.Response(
                200, content=b"<html>not json</html>"
            ),
        )
        is None
    )


def test_failure_logs_one_warning_without_the_address(caplog):
    with caplog.at_level("WARNING"):
        assert (
            _match(None, handler=lambda request: httpx.Response(503, text="down"))
            is None
        )

    warnings = [record for record in caplog.records if record.levelname == "WARNING"]
    assert len(warnings) == 1
    assert "upstream_503" in caplog.text
    assert "query length %d" % len(SAMPLE_QUERY) in caplog.text
    assert "Fowler" not in caplog.text
    assert SAMPLE_QUERY not in caplog.text


# ---------------------------------------------------------------------- routes
def test_route_rejects_a_query_shorter_than_three_characters():
    response = client.get("/geocode/address", params={"q": "ab"})
    assert response.status_code == 422


def test_route_is_registered_and_documented():
    # Authenticated routes are documented at /openapi-auth.json, not the public
    # /openapi.json the unauthenticated docs page reads.
    paths = client.get("/openapi-auth.json").json()["paths"]
    assert "/geocode/address" in paths
    assert "get" in paths["/geocode/address"]


def test_route_is_behind_viewer_authentication():
    """The map is authenticated, so the proxy is too.

    Asserted on the router rather than a live request: `.env` enables
    `authentication_disabled()` on this host, so an unauthenticated call here
    would reach Census instead of proving anything about the guard.
    """
    route = next(r for r in geocode_router.routes if r.path == "/geocode/address")
    assert viewer_function in [
        dependency.call for dependency in route.dependant.dependencies
    ]


# ---------------------------------------------------------------------- replay
def test_replaying_the_100_recorded_payloads_normalises_80():
    recorded = json.loads(DATA_PATH.read_text())
    assert len(recorded) == 100

    matches = [normalize_census_match(entry) for entry in recorded]
    normalised = [match for match in matches if match is not None]

    assert len(normalised) == 80
    for match in normalised:
        assert match["source"] == "census"
        assert match["precision"] == "interpolated"
        assert match["label"].strip()
        assert len(match["center"]) == 2

    # The replay must agree with what the sample CSV recorded at collection time.
    for entry, match in zip(recorded, matches):
        assert (match is not None) == entry["csv_census_match"]


# ============= EOF =============================================
