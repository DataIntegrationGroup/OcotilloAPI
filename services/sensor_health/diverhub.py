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
"""Van Essen Divers on Diver-HUB as a sensor health source.

Uses the ingestion pipeline's ``DiverHubClient`` (``DIVERHUB_USERNAME`` and
``DIVERHUB_PASSWORD``), so login, token refresh and the ground-surface datum
are decided in one place. The client is synchronous; each monitoring point is
fetched on a worker thread so the report doesn't wait on them one by one.

Which wells we expect is every Diver-HUB monitoring point: a Diver that isn't on
Diver-HUB has no live data to judge. A point is matched to a Thing by name, the
same exact-identifier rule the San Acacia reconciler uses (``SO-0125``,
``so 0125`` and ``SO0125`` agree), and its active ``Pressure Transducer``
deployment supplies the serial, install date and recording interval. Diver-HUB
reports no battery, so that check reads unknown.
"""

import asyncio
import os
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

from domain.units import convert_cm_to_ft
from services.sensor_health import Deployed, SourceNotConfigured, SourceSensor

SENSOR_TYPES = ("Pressure Transducer",)
DEFAULT_INTERVAL_MINUTES = 60
# Diver data reaches Diver-HUB (and Ocotillo) about once a week, so a Diver is
# only late after ~10 days and not reporting after 3 weeks.
DELIVERY_MINUTES = 7 * 24 * 60
# Long enough to see past the 3-week "not reporting" line.
FETCH_DAYS = 35
MAX_WORKERS = 8
VENDOR_URL = "https://diver-hub.com"
UNLINKED_STEP = (
    "Diver-HUB reports this monitoring point, but no well with that PointID "
    "has an active Pressure Transducer deployment. Check the point's name in "
    "Diver-HUB or add the deployment in Ocotillo."
)


def _normalize(value: str | None) -> str:
    """Case, spacing and punctuation dropped; every other character must agree."""
    return "".join(c for c in (value or "") if c.isalnum()).upper()


def _parse_time(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _default_client():
    username = os.getenv("DIVERHUB_USERNAME", "").strip()
    password = os.getenv("DIVERHUB_PASSWORD", "").strip()
    if not (username and password):
        raise SourceNotConfigured("No Diver-HUB credentials on this server.")
    import requests

    from automated_ingestion.sources.san_acacia.client import DiverHubClient

    return DiverHubClient(requests.Session(), username, password, timeout=30)


def fetch_points(now: datetime, client=None) -> list[dict]:
    """Every monitoring point with its depth-to-water readings, in feet.

    Synchronous; ``fetch`` runs it off the event loop.
    """
    from automated_ingestion.sources.san_acacia.client import (
        GROUND_SURFACE_REFERENCE,
    )

    client = client or _default_client()
    points = [
        point
        for project in client.projects()
        for point in client.monitoring_points(project["id"])
    ]
    start = int((now - timedelta(days=FETCH_DAYS)).timestamp())
    end = int(now.timestamp())

    def readings(point: dict) -> list[tuple[datetime, float]]:
        out = []
        for record in client.water_levels(
            point["id"], start, end, reference=GROUND_SURFACE_REFERENCE
        ):
            when = _parse_time(record.get("dateAndTime"))
            feet = convert_cm_to_ft(record.get("level"))
            if when is not None and feet is not None:
                out.append((when, feet))
        return out

    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
        series = list(pool.map(readings, points))
    return [
        {"id": point["id"], "name": point["name"], "readings": points_readings}
        for point, points_readings in zip(points, series, strict=True)
    ]


def sensors_from_points(
    points: list[dict], deployed: list[Deployed]
) -> list[SourceSensor]:
    by_point: dict[str, list[Deployed]] = {}
    for deployment in deployed:
        by_point.setdefault(_normalize(deployment.point_id), []).append(deployment)

    sensors = []
    for point in sorted(points, key=lambda p: _normalize(p["name"])):
        matches = by_point.get(_normalize(point["name"]), [])
        # Two open transducers on one well is a question for the equipment
        # record; show the point unlinked rather than pick one.
        deployment = matches[0] if len(matches) == 1 else None
        readings = point["readings"]
        latest = max(readings, default=None)
        extras = [
            {"label": "Diver-HUB monitoring point", "value": point["name"]},
            {
                "label": "Latest depth to water",
                "value": f"{latest[1]:.2f} ft" if latest else "—",
            },
            {
                "label": f"Readings in last {FETCH_DAYS} days",
                "value": str(len(readings)),
            },
        ]
        if deployment and deployment.model:
            extras.insert(1, {"label": "Model", "value": deployment.model})
        sensors.append(
            SourceSensor(
                sensor_type=SENSOR_TYPES[0],
                serial_no=(
                    (deployment.serial_no or deployment.sensor_name)
                    if deployment
                    else point["name"]
                ),
                point_id=deployment.point_id if deployment else point["name"],
                thing_id=deployment.thing_id if deployment else None,
                readings=readings,
                vendor_name="Van Essen Diver-HUB",
                vendor_url=VENDOR_URL,
                interval_minutes=deployment.interval_minutes if deployment else None,
                fallback_interval_minutes=DEFAULT_INTERVAL_MINUTES,
                delivery_minutes=DELIVERY_MINUTES,
                unit="ft",
                installed_on=deployment.installed_on if deployment else None,
                next_step=(
                    None
                    if deployment
                    else (
                        "Two active Pressure Transducer deployments on this well; "
                        "close the one that is no longer there."
                        if matches
                        else UNLINKED_STEP
                    )
                ),
                vendor_extras=extras,
            )
        )
    return sensors


async def fetch(
    now: datetime,
    deployed: list[Deployed],
    client_factory: Callable | None = None,
) -> list[SourceSensor]:
    client = (client_factory or _default_client)()
    points = await asyncio.to_thread(fetch_points, now, client)
    return sensors_from_points(points, deployed)


# ============= EOF =============================================
