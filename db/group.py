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
from datetime import date
from typing import Optional, List, TYPE_CHECKING

from geoalchemy2 import Geometry, WKBElement
from sqlalchemy import String, Integer, ForeignKey, Index, UniqueConstraint
from sqlalchemy.ext.associationproxy import association_proxy, AssociationProxy
from sqlalchemy.orm import relationship, Mapped, mapped_column
from sqlalchemy_utils import TSVectorType

from core.constants import SRID_WGS84
from db.base import Base, AutoBaseMixin, ReleaseMixin, lexicon_term

if TYPE_CHECKING:
    from db.thing import Thing


class Group(Base, AutoBaseMixin, ReleaseMixin):
    # --- Column Definitions ---
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    description: Mapped[str] = mapped_column(String(255), nullable=True)
    start_date: Mapped[Optional[date]] = mapped_column(nullable=True)
    end_date: Mapped[Optional[date]] = mapped_column(nullable=True)
    project_area: Mapped[Optional[WKBElement]] = mapped_column(
        Geometry(geometry_type="MULTIPOLYGON", srid=SRID_WGS84, spatial_index=True)
    )
    group_type: Mapped[Optional[str]] = lexicon_term(nullable=True)
    search_vector: Mapped[TSVectorType] = mapped_column(
        TSVectorType("name", "description", "group_type")
    )

    # Foreign Keys
    parent_group_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("group.id", ondelete="CASCADE"), nullable=True
    )

    # --- Relationships ---
    # One-To-Many (Association Object): A Group has many members (Things).
    # The GroupThingAssociation table manages this many-to-many relationship.
    thing_associations: Mapped[List["GroupThingAssociation"]] = relationship(
        "GroupThingAssociation", back_populates="group", cascade="all, delete-orphan"
    )

    # --- Association Proxies ---
    # Many-To-Many Proxy: Provides direct access to the Thing objects in this group.
    things: AssociationProxy[List["Thing"]] = association_proxy(
        "thing_associations", "thing"
    )

    __table_args__ = (
        UniqueConstraint("name", "group_type", name="uq_group_name_type"),
    )


class GroupThingAssociation(Base, AutoBaseMixin):
    group_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("group.id", ondelete="CASCADE"), nullable=False
    )
    thing_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("thing.id", ondelete="CASCADE"), nullable=False
    )

    # --- Relationship Definitions ---
    # Many-To-One: This association links to one Thing.
    thing: Mapped["Thing"] = relationship("Thing", back_populates="group_associations")

    # Many-To-One: This association links to one Group.
    group: Mapped["Group"] = relationship("Group", back_populates="thing_associations")

    # Postgres does not index foreign keys on its own, and the
    # ogc_internal_water_well_field_operations LATERAL looks this table up once
    # per well.
    __table_args__ = (Index("ix_group_thing_association_thing_id", "thing_id"),)


# ============= EOF =============================================
