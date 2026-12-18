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
"""Sensor health: ask every source, evaluate every sensor the same way.

A source (one per vendor) returns ``SourceSensor`` records: readings plus what
the vendor knows. It never judges health. ``build_report`` runs the shared
rules in ``domain/sensor_health.py`` over every record, resolves PointIDs to
Things, and returns one sensor-agnostic report.

Adding a vendor is a new module with a ``fetch`` coroutine and an entry in
``SOURCES``; nothing else changes, the UI included.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from db.thing import Thing
from domain import sensor_health as rules

logger = logging.getLogger(__name__)


class SourceNotConfigured(Exception):
    """The source has no credentials on this server."""


@dataclass
class SourceSensor:
    sensor_type: str
    serial_no: str
    point_id: str | None
    readings: list[tuple[datetime, float]]
    vendor_name: str
    battery_percent: float | None = None
    interval_minutes: int | None = None
    fallback_interval_minutes: int = 60
    unit: str = ""
    installed_on: str | None = None
    next_step: str | None = None
    vendor_url: str | None = None
    vendor_extras: list[dict] = field(default_factory=list)


@dataclass
class Source:
    id: str
    label: str
    fetch: Callable[[datetime], Awaitable[list[SourceSensor]]]


def _sources() -> list[Source]:
    from services.sensor_health import wellntel

    return [
        Source(id="wellntel", label="Wellntel", fetch=wellntel.fetch),
    ]


async def _run_source(source: Source, now: datetime) -> tuple[dict, list]:
    try:
        sensors = await source.fetch(now)
    except SourceNotConfigured as exc:
        return {
            "id": source.id,
            "label": source.label,
            "status": "not_configured",
            "message": str(exc),
            "sensor_count": 0,
        }, []
    except Exception as exc:  # noqa: BLE001 -- one broken vendor must not hide the rest
        logger.warning("sensor health source %s failed: %s", source.id, exc)
        return {
            "id": source.id,
            "label": source.label,
            "status": "error",
            "message": f"Couldn't reach {source.label}.",
            "sensor_count": 0,
        }, []
    return {
        "id": source.id,
        "label": source.label,
        "status": "ok",
        "message": None,
        "sensor_count": len(sensors),
    }, sensors


def _thing_ids(session: Session, point_ids: set[str]) -> dict[str, int]:
    if not point_ids:
        return {}
    rows = session.execute(
        select(Thing.name, Thing.id).where(Thing.name.in_(point_ids))
    ).all()
    return {name: thing_id for name, thing_id in rows}


def evaluate_sensor(source_id: str, sensor: SourceSensor, now: datetime) -> dict:
    health = rules.evaluate(
        readings=sensor.readings,
        now=now,
        battery_percent=sensor.battery_percent,
        interval_minutes=sensor.interval_minutes,
        fallback_interval_minutes=sensor.fallback_interval_minutes,
        unit=sensor.unit,
    )
    return {
        "source_id": source_id,
        "sensor_type": sensor.sensor_type,
        "serial_no": sensor.serial_no,
        "point_id": sensor.point_id,
        "thing_id": None,
        "installed_on": sensor.installed_on,
        "battery_percent": sensor.battery_percent,
        "next_step": sensor.next_step,
        "vendor_name": sensor.vendor_name,
        "vendor_url": sensor.vendor_url,
        "vendor_extras": sensor.vendor_extras,
        **health,
    }


async def build_report(
    session: Session, now: datetime, sources: list[Source] | None = None
) -> dict:
    sources = _sources() if sources is None else sources
    results = await asyncio.gather(*(_run_source(s, now) for s in sources))

    rows = [
        evaluate_sensor(source["id"], sensor, now)
        for source, sensors in results
        for sensor in sensors
    ]
    things = _thing_ids(session, {r["point_id"] for r in rows if r["point_id"]})
    for row in rows:
        row["thing_id"] = things.get(row["point_id"])

    rows.sort(key=rules.sort_key)
    return {
        "generated_at": now,
        "sources": [source for source, _ in results],
        "sensors": rows,
    }
