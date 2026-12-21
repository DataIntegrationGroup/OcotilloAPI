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
"""
Copy the Location's release status onto every well (Thing) the well inventory
CSV importer left at ``draft``.

The importer turned ``public_availability_acknowledgement`` into a release
status for the Location only. The Thing stayed at the ``CreateWell`` default of
``draft``, and most visibility filters check the Thing, so a well stayed hidden
even when its owner had agreed to make it public. The importer was fixed to set
the same status on both; this corrects the Things it already created.

Things are identified by provenance, as in
``20260914_0001_convert_well_inventory_casing_diameter``: the importer stamps a
``FieldActivity`` with ``activity_type = 'well inventory'`` on every well it
creates. Only Things still at ``draft`` whose current Location is ``public`` or
``private`` are changed. A Thing someone has already moved off ``draft`` keeps
its status, and a ``draft`` Location has nothing to copy.

A Thing someone set back to ``draft`` on purpose is overwritten too: nothing
here tries to tell it apart from one the importer left there. Review the change
report the dry run writes before applying.

There is no CUTOFF, unlike the casing diameter migration. Copying a status is
safe to repeat, and Things imported after the fix already match their Location,
so they fall out of the selector on their own.

The current Location is resolved with ``Thing.current_location``, the same
property the API uses, so the migration and the app agree on which Location a
Thing is at.

Things are changed through ``apply_orm_updates`` (``data_migrations/scaffold.py``),
which assigns attributes rather than issuing a bulk Core ``update()``. ``Thing``
is SQLAlchemy-Continuum versioned, and Continuum only writes ``thing_version``
rows from the Session's unit of work. That history is the only record of the
old values, and therefore the reversal path.

Safe to re-run (``rerun_safe=True``): only Things still at ``draft`` are
selected, and ``apply_orm_updates`` re-checks ``draft`` under a row lock at
apply time, so a second run finds nothing to change.

There is no reverse migration. To undo, write a second narrow migration setting
the same Things back to ``draft``, cross-checked against ``thing_version`` and
the change report. Do not use Continuum's ``.revert()``: it restores every
versioned column on the row, not just this one.

Review the dry run before applying:

    oco data-migrations run 20261001_0001_backfill_well_inventory_thing_release_status --dry-run
    oco data-migrations run 20261001_0001_backfill_well_inventory_thing_release_status
    oco data-migrations status
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from data_migrations.scaffold import (
    Plan,
    ReportSpec,
    apply_orm_updates,
    planned_migration,
)
from db.field import FieldActivity, FieldEvent
from db.thing import Thing

# The activity type the well inventory importer stamps on every well it creates.
WELL_INVENTORY_ACTIVITY_TYPE = "well inventory"
WELL_THING_TYPE = "water well"

DRAFT = "draft"
# Kept local rather than imported from domain.wells: a migration must reproduce
# the rule it ran with, and cannot track a moving import.
COPYABLE_STATUSES = ("public", "private")


@dataclass(frozen=True)
class PlannedChange:
    # Field order is the change report's column order.
    well_name: str
    thing_id: int
    location_id: int
    release_status_before: str
    release_status_after: str


def _plan(session: Session) -> Plan[PlannedChange]:
    """Read-only. The Things to change, with their before and after statuses."""
    things = session.scalars(
        select(Thing)
        .join(FieldEvent, FieldEvent.thing_id == Thing.id)
        .join(FieldActivity, FieldActivity.field_event_id == FieldEvent.id)
        .where(
            FieldActivity.activity_type == WELL_INVENTORY_ACTIVITY_TYPE,
            Thing.thing_type == WELL_THING_TYPE,
            Thing.release_status == DRAFT,
        )
        .distinct()
        .order_by(Thing.id.asc())
    ).all()

    changes = []
    for thing in things:
        location = thing.current_location
        if location is None or location.release_status not in COPYABLE_STATUSES:
            continue
        changes.append(
            PlannedChange(
                well_name=thing.name,
                thing_id=thing.id,
                location_id=location.id,
                release_status_before=thing.release_status,
                release_status_after=location.release_status,
            )
        )

    return Plan(changes)


def _apply(session: Session, plan: Plan[PlannedChange]) -> None:
    apply_orm_updates(
        session,
        Thing,
        {c.thing_id: {"release_status": c.release_status_after} for c in plan.rows},
        expect={"release_status": DRAFT},
    )


MIGRATION = planned_migration(
    id="20261001_0001_backfill_well_inventory_thing_release_status",
    alembic_revision="a3b4c5d6e7f8",
    name="Backfill well inventory Thing release status from its Location",
    description=(
        "The well inventory CSV importer set the release status from "
        "public_availability_acknowledgement on the Location only, leaving "
        "every Thing it created at draft. Copies the current Location's "
        "public or private status onto Things carrying a 'well inventory' "
        "field activity that are still draft."
    ),
    plan=_plan,
    apply=_apply,
    report=ReportSpec("backfill_thing_release_status", PlannedChange),
    describe_row=lambda c: (
        f"{c.well_name:<20} id={c.thing_id:<7} "
        f"{c.release_status_before} -> {c.release_status_after}"
    ),
    log_prefix="thing release status",
    rerun_safe=True,
)

run = MIGRATION.run
dry_run = MIGRATION.dry_run


# ============= EOF =============================================
