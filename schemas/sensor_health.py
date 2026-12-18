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
"""Response shape for GET /sensor-health. Nothing in it is vendor-specific:
vendor detail travels only as ``vendor_extras`` label/value pairs."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel

HealthStatus = Literal["ok", "warning", "critical", "unknown"]


class SensorHealthCheck(BaseModel):
    key: Literal["reporting", "battery", "data"]
    label: str
    status: HealthStatus
    message: str


class DailyCount(BaseModel):
    date: str
    received: int


class VendorExtra(BaseModel):
    label: str
    value: str


class SensorHealthRow(BaseModel):
    source_id: str
    sensor_type: str
    serial_no: str
    point_id: str | None
    thing_id: int | None
    installed_on: str | None
    reporting_interval_minutes: int
    last_data_at: datetime | None
    battery_percent: float | None
    battery_voltage: float | None
    status: HealthStatus
    summary: str
    checks: list[SensorHealthCheck]
    daily_counts: list[DailyCount]
    next_step: str | None
    vendor_name: str
    vendor_url: str | None
    vendor_extras: list[VendorExtra]


class SensorHealthSource(BaseModel):
    id: str
    label: str
    status: Literal["ok", "not_configured", "error"]
    message: str | None
    sensor_count: int


class SensorHealthResponse(BaseModel):
    generated_at: datetime
    sources: list[SensorHealthSource]
    sensors: list[SensorHealthRow]
