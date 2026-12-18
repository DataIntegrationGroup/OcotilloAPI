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
"""Wellntel analytics API proxy.

The Wellntel key must not reach the browser, so OcotilloUI asks this route and
the route asks Wellntel with ``WELLNTEL_API_KEY`` from the environment. It
mirrors Wellntel's own ``GET /readings`` paging (``count``, ``start``,
``order``) and returns the records unchanged, so the UI's client only swaps its
base URL and auth header.

No key configured answers ``503`` so the UI can tell "not set up" apart from
"Wellntel is down" (``502``).
"""

import logging
import os
from typing import Literal

import httpx
from fastapi import APIRouter, HTTPException, Query

from core.dependencies import amp_viewer_dependency

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/wellntel", tags=["wellntel"])

DEFAULT_WELLNTEL_API_URL = "https://connect.wellntel.com/analytics-api"
WELLNTEL_TIMEOUT = httpx.Timeout(20.0, connect=5.0)
MAX_COUNT = 1000


def wellntel_settings() -> tuple[str, str]:
    """Base URL and key, read per request so a redeploy is the only change needed."""
    url = os.getenv("WELLNTEL_API_URL") or DEFAULT_WELLNTEL_API_URL
    key = os.getenv("WELLNTEL_API_KEY", "").strip()
    return url.rstrip("/"), key


async def fetch_wellntel_readings(
    *,
    start: str,
    count: int,
    order: str,
    client: httpx.AsyncClient | None = None,
) -> list:
    """One page of Wellntel readings. `client` lets tests inject a mock transport."""
    base_url, key = wellntel_settings()
    if not key:
        raise HTTPException(
            status_code=503, detail="Wellntel is not configured on this server."
        )

    params = {"start": start, "count": count, "order": order}
    headers = {"accept": "application/json", "Authorization": f"Key {key}"}
    url = f"{base_url}/readings"

    try:
        if client is not None:
            response = await client.get(
                url, params=params, headers=headers, timeout=WELLNTEL_TIMEOUT
            )
        else:
            async with httpx.AsyncClient(timeout=WELLNTEL_TIMEOUT) as owned:
                response = await owned.get(url, params=params, headers=headers)
    except httpx.HTTPError as exc:
        logger.warning("wellntel readings request failed: %s", type(exc).__name__)
        raise HTTPException(
            status_code=502, detail="Could not reach Wellntel."
        ) from exc

    if response.status_code != 200:
        # Never echo the upstream body: it can carry account details.
        logger.warning("wellntel readings returned %s", response.status_code)
        raise HTTPException(
            status_code=502,
            detail=f"Wellntel answered {response.status_code}.",
        )

    try:
        payload = response.json()
    except ValueError as exc:
        raise HTTPException(
            status_code=502, detail="Wellntel sent a response that isn't JSON."
        ) from exc

    if not isinstance(payload, list):
        raise HTTPException(
            status_code=502, detail="Wellntel sent an unexpected response."
        )
    return payload


@router.get("/readings", summary="Wellntel readings (proxied)")
async def get_wellntel_readings(
    user: amp_viewer_dependency,
    start: str = Query(
        ...,
        description="Cursor, 'YYYY-MM-DD HH:MM:SS'. Readings at or after it.",
        min_length=1,
        max_length=32,
    ),
    count: int = Query(MAX_COUNT, ge=1, le=MAX_COUNT),
    order: Literal["ascending", "descending"] = "ascending",
) -> list:
    return await fetch_wellntel_readings(start=start, count=count, order=order)
