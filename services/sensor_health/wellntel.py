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
"""Wellntel acoustic sensors as a sensor health source.

Reads the analytics API's ``GET /readings`` with ``WELLNTEL_API_KEY`` from the
environment, the same cursor paging wellpy and OcotilloUI's client use, and
groups readings by well. The API reports no battery, so that check reads
unknown. Health itself is judged by the shared rules, not here.
"""

import os
from datetime import UTC, datetime, timedelta

import httpx

from domain.sensor_health import LOOKBACK_DAYS
from services.sensor_health import SourceNotConfigured, SourceSensor

DEFAULT_API_URL = "https://connect.wellntel.com/analytics-api"
TIMEOUT = httpx.Timeout(20.0, connect=5.0)
PAGE_SIZE = 1000
MAX_PAGES = 50
SENSOR_TYPE = "Wellntel acoustic"

# wellpy's POINTID_MAP, as OcotilloUI's client carries it. Until deployments
# record the Wellntel well name, it is also the only list of wells we expect,
# so a well that went silent for the whole window still gets a row.
POINT_ID_MAP = {
    "Gaume Well": "WL-0036",
    "Eileen Dodds Well": "SA-0240",
    "Moss Farms Well": "EB-165",
}

DT_FMT = "%Y-%m-%d %H:%M:%S"


def _settings() -> tuple[str, str]:
    url = (os.getenv("WELLNTEL_API_URL") or DEFAULT_API_URL).rstrip("/")
    return url, os.getenv("WELLNTEL_API_KEY", "").strip()


def _parse_time(raw: str) -> datetime | None:
    for fmt in (DT_FMT, "%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%S"):
        try:
            parsed = datetime.strptime(raw, fmt)  # noqa: DTZ007 -- tz set below
        except (TypeError, ValueError):
            continue
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)
    return None


async def fetch_readings(
    start: datetime, client: httpx.AsyncClient | None = None
) -> list[dict]:
    """All readings since ``start``, deduplicated. Raises on any HTTP failure."""
    base_url, key = _settings()
    if not key:
        raise SourceNotConfigured("No Wellntel API key on this server.")

    headers = {"accept": "application/json", "Authorization": f"Key {key}"}
    owned = client is None
    client = client or httpx.AsyncClient(timeout=TIMEOUT)
    try:
        seen: set[tuple[str, str]] = set()
        records: list[dict] = []
        cursor = start.astimezone(UTC).strftime(DT_FMT)
        previous = None
        for _ in range(MAX_PAGES):
            response = await client.get(
                f"{base_url}/readings",
                params={"count": PAGE_SIZE, "start": cursor, "order": "ascending"},
                headers=headers,
            )
            response.raise_for_status()
            page = response.json()
            if not isinstance(page, list) or not page:
                break
            for record in page:
                key_ = (record.get("wellname"), record.get("timestamp"))
                if None in key_ or key_ in seen:
                    continue
                seen.add(key_)
                records.append(record)
            next_cursor = page[-1].get("timestamp")
            if not next_cursor or next_cursor in (cursor, previous):
                break
            previous, cursor = cursor, next_cursor
        return records
    finally:
        if owned:
            await client.aclose()


def sensors_from_records(records: list[dict]) -> list[SourceSensor]:
    by_well: dict[str, list[tuple[datetime, float, float | None]]] = {
        name: [] for name in POINT_ID_MAP
    }
    for record in records:
        when = _parse_time(record.get("timestamp"))
        try:
            depth = float(record.get("depth"))
        except (TypeError, ValueError):
            continue
        if when is None:
            continue
        temp = record.get("temperature")
        by_well.setdefault(record["wellname"], []).append(
            (when, depth, float(temp) if isinstance(temp, (int, float)) else None)
        )

    sensors = []
    for name in sorted(by_well):
        points = sorted(by_well[name])
        latest = points[-1] if points else None
        temp_c = (
            ((latest[2] / 10 - 32) * 5 / 9)
            if latest and latest[2] is not None
            else None
        )
        sensors.append(
            SourceSensor(
                sensor_type=SENSOR_TYPE,
                serial_no=name,
                point_id=POINT_ID_MAP.get(name, name),
                readings=[(t, d) for t, d, _ in points],
                vendor_name="Wellntel",
                fallback_interval_minutes=4 * 60,
                unit="ft",
                vendor_extras=[
                    {"label": "Wellntel well name", "value": name},
                    {
                        "label": "Latest depth to water",
                        "value": f"{latest[1]} ft" if latest else "—",
                    },
                    {
                        "label": "Latest temperature",
                        "value": f"{temp_c:.1f} °C" if temp_c is not None else "—",
                    },
                    {
                        "label": f"Readings in last {LOOKBACK_DAYS} days",
                        "value": str(len(points)),
                    },
                ],
            )
        )
    return sensors


async def fetch(now: datetime) -> list[SourceSensor]:
    records = await fetch_readings(now - timedelta(days=LOOKBACK_DAYS))
    return sensors_from_records(records)
