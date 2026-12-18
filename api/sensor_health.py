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
"""GET /sensor-health: one sensor-agnostic health report across every source.

Vendor credentials stay here; the UI renders what this returns and judges
nothing itself. A source without credentials, or one that fails, is listed in
``sources`` with its status and contributes no rows; the others still answer.

Gated on AMP.Editor, the same tier that opens HydroSync (the hydrograph
corrector) in Ocotillo UI: sensor health sits beside it as a field-staff tool,
not a viewer report.
"""

from datetime import UTC, datetime

from fastapi import APIRouter

from core.dependencies import amp_editor_dependency, session_dependency
from schemas.sensor_health import SensorHealthResponse
from services.sensor_health import build_report

router = APIRouter(prefix="/sensor-health", tags=["sensor-health"])


@router.get("", response_model=SensorHealthResponse, summary="Sensor health report")
async def get_sensor_health(
    user: amp_editor_dependency, session: session_dependency
) -> dict:
    return await build_report(session, datetime.now(UTC))
