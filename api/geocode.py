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
"""U.S. Census geocoder proxy for the map search box.

The Census ``onelineaddress`` service returns no ``Access-Control-Allow-Origin``
header, so a browser call is blocked by CORS and the map client cannot reach it
directly. This route forwards one query server-side and normalises the first
match into the shape the client's Photon results already use.

Ground truth (verified 2026-12-10): ``benchmark=Public_AR_Current`` returns
``result.addressMatches[]``, each carrying ``matchedAddress`` and
``coordinates.x/y`` (longitude/latitude). Census exposes no accuracy field, so
every row is reported as ``precision: "interpolated"`` and the client is the one
that labels it approximate.

No match, a timeout, a non-200 upstream and malformed JSON all answer ``200``
with ``{"match": null}``: the map needs to tell "no such address" apart from
"search is broken", and it can only do that if this service reports both without
raising.
"""

import logging
import time
from typing import Any

import httpx
from fastapi import APIRouter, Query, Response

from core.dependencies import viewer_dependency

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/geocode", tags=["geocode"])

CENSUS_URL = "https://geocoding.geo.census.gov/geocoder/locations/onelineaddress"
CENSUS_BENCHMARK = "Public_AR_Current"
# Raised callers get the whole budget; the map client races the same call
# against its own 1.5 s timer, so this is headroom for everything else.
CENSUS_TIMEOUT = httpx.Timeout(5.0, connect=2.0)


def normalize_census_match(payload: Any) -> dict | None:
    """Reduce a Census response to one client-shaped match, or None.

    Reads only ``matchedAddress`` and ``coordinates.x/y``. A payload missing
    either is treated as no match rather than raising: the service is the one
    thing here that can change shape without warning.
    """
    if not isinstance(payload, dict):
        return None

    result = payload.get("result")
    if not isinstance(result, dict):
        return None

    matches = result.get("addressMatches")
    if not isinstance(matches, list) or not matches:
        return None

    first = matches[0]
    if not isinstance(first, dict):
        return None

    label = first.get("matchedAddress")
    coordinates = first.get("coordinates")
    if not isinstance(label, str) or not label.strip():
        return None
    if not isinstance(coordinates, dict):
        return None

    lng = coordinates.get("x")
    lat = coordinates.get("y")
    if not isinstance(lng, (int, float)) or not isinstance(lat, (int, float)):
        return None

    return {
        "label": label,
        "center": [lng, lat],
        "source": "census",
        "precision": "interpolated",
    }


def _log_failure(outcome: str, address: str, started: float) -> None:
    """One warning per failed call — outcome, elapsed and length, never the address."""
    logger.warning(
        "census geocode %s after %.2fs (query length %d)",
        outcome,
        time.perf_counter() - started,
        len(address),
    )


async def request_census_match(
    address: str, client: httpx.AsyncClient | None = None
) -> dict | None:
    """Ask Census for `address` and return the normalised first match, or None.

    `client` exists so tests can inject an ``httpx.AsyncClient`` built on
    ``httpx.MockTransport``. One retry, and only for a connect error: a refused
    or unreachable connection is worth a second attempt, anything else already
    consumed budget.
    """
    params = {
        "address": address,
        "benchmark": CENSUS_BENCHMARK,
        "format": "json",
    }
    started = time.perf_counter()

    async def attempt() -> httpx.Response:
        if client is not None:
            return await client.get(CENSUS_URL, params=params, timeout=CENSUS_TIMEOUT)
        async with httpx.AsyncClient(timeout=CENSUS_TIMEOUT) as owned:
            return await owned.get(CENSUS_URL, params=params)

    response: httpx.Response | None = None
    for attempt_number in (1, 2):
        try:
            response = await attempt()
            break
        except httpx.ConnectError:
            if attempt_number == 2:
                _log_failure("connect_error", address, started)
                return None
        except httpx.TimeoutException:
            _log_failure("timeout", address, started)
            return None
        except httpx.HTTPError as exc:
            _log_failure(type(exc).__name__.lower(), address, started)
            return None

    if response is None:  # pragma: no cover - defensive, the loop always sets it
        _log_failure("no_response", address, started)
        return None

    if response.status_code != 200:
        _log_failure(f"upstream_{response.status_code}", address, started)
        return None

    try:
        payload = response.json()
    except ValueError:
        _log_failure("bad_json", address, started)
        return None

    match = normalize_census_match(payload)
    if match is None:
        logger.info("census geocode no_match (query length %d)", len(address))
    return match


@router.get("/address")
async def geocode_address(
    response: Response,
    _user: viewer_dependency,
    q: str = Query(min_length=3, max_length=200),
) -> dict:
    """Geocode one free-text address through Census.

    Always ``200``. ``{"match": null}`` covers no match and every upstream
    failure; the client treats both as "nothing from Census" and shows whatever
    Photon returned.
    """
    response.headers["Cache-Control"] = "no-store"
    return {"match": await request_census_match(q)}


# ============= EOF =============================================
