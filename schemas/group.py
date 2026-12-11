# ===============================================================================
# Copyright 2025 ross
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
from datetime import date, datetime

from geoalchemy2 import WKBElement
from geoalchemy2.shape import to_shape
from pydantic import BaseModel, field_validator, model_validator
from typing_extensions import Self

from core.enums import GroupType
from schemas import BaseCreateModel, BaseUpdateModel, BaseResponseModel
from services.validation.geospatial import validate_wkt_geometry


class ValidateGroup(BaseModel):
    project_area: str | None = None
    description: str | None = None
    parent_group_id: int | None = None
    group_type: GroupType | None = None
    start_date: date | None = None
    end_date: date | None = None

    @field_validator("start_date", "end_date", mode="before")
    @classmethod
    def dates_without_times(cls, value):
        if (
            isinstance(value, datetime)
            or (isinstance(value, str) and len(value) != 10)
            or (value is not None and not isinstance(value, (str, date)))
        ):
            raise ValueError("Dates must be in YYYY-MM-DD format without a time")
        return value

    @field_validator("project_area")
    def validate_area_is_wkt(cls, wkt):
        valid_wkt = validate_wkt_geometry(wkt)
        if "MULTIPOLYGON" not in valid_wkt:
            raise ValueError("WKT must be a valid MULTIPOLYGON")

        return valid_wkt


# -------- CREATE ----------
class CreateGroup(BaseCreateModel, ValidateGroup):
    """
    Schema for creating a group.
    """

    name: str

    @model_validator(mode="after")
    def validate_dates(self):
        if self.start_date and self.end_date and self.end_date < self.start_date:
            raise ValueError("end_date must be on or after start_date")
        return self


# -------- RESPONSE --------
class GroupResponse(BaseResponseModel):
    """
    Pydantic model for the response of a group.
    This model can be extended to include additional fields as needed.
    """

    name: str
    description: str | None
    project_area: str | None
    group_type: GroupType | None
    parent_group_id: int | None
    start_date: date | None
    end_date: date | None
    well_count: int = 0

    @model_validator(mode="before")
    def project_area_to_wkt(self: Self) -> Self:
        if isinstance(self.project_area, WKBElement):
            self.project_area = to_shape(self.project_area).wkt
        return self


# -------- UPDATE ----------
class UpdateGroup(BaseUpdateModel, ValidateGroup):
    """
    Pydantic model for updating a group.
    This model can be extended to include additional fields as needed.
    """

    name: str | None = None


# ============= EOF =============================================
