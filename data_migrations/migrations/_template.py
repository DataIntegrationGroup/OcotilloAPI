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
<One line: what this migration changes.>

Copy this file to ``YYYYMMDD_NNNN_short_description.py`` (the module name is the
migration id) and fill in each section. See ``docs/data-migrations.md``.

What is wrong, and why: <the bug or gap that left the data this way, with the
ticket key>.

Selection: <exactly which rows are changed, and how they are identified. Prefer
provenance (the importer's field activity, a legacy global id) over values that
can be edited.>

Left alone: <rows that look similar but are not touched, and why>.

Re-running: <why a second run is a no-op, if it is; then set rerun_safe=True.
If the selection still matches after the run, leave rerun_safe False.>

Reversal: <how to undo it, e.g. a second narrow migration cross-checked against
the change report and the *_version history. Not Continuum's .revert(), which
restores every versioned column on the row.>

Review the dry run before applying:

    oco data-migrations run YYYYMMDD_NNNN_short_description --dry-run
    oco data-migrations run YYYYMMDD_NNNN_short_description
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
from db.thing import Thing


@dataclass(frozen=True)
class PlannedChange:
    # One row of the change report per planned change; fields are its columns.
    thing_id: int
    name: str
    before: str | None
    after: str | None


def _plan(session: Session) -> Plan[PlannedChange]:
    """Read-only. Every row to change, with its before and after values."""
    things = session.scalars(
        select(Thing).where(Thing.id.is_(None)).order_by(Thing.id)  # TODO selection
    ).all()
    return Plan(
        [
            PlannedChange(t.id, t.name, t.release_status, t.release_status)
            for t in things
        ]
    )


def _apply(session: Session, plan: Plan[PlannedChange]) -> None:
    # Versioned tables (Thing, Location, Observation, ...): attribute assignment
    # through apply_orm_updates, so *_version rows are written. For other tables,
    # Core is fine for large batches, after assert_not_versioned(Model):
    #   session.execute(update(Model), [{"id": ..., "column": ...}, ...])
    # Never commit here: the runner commits with the history row.
    apply_orm_updates(
        session,
        Thing,
        {c.thing_id: {"release_status": c.after} for c in plan.rows},
        expect=None,  # the state each row must still be in, e.g. {"release_status": "draft"}
    )


MIGRATION = planned_migration(
    id="YYYYMMDD_NNNN_short_description",
    alembic_revision="REVISION_ID",  # the schema revision this migration assumes
    name="Short migration name",
    description="Why this data migration exists.",
    plan=_plan,
    apply=_apply,
    report=ReportSpec("short_description", PlannedChange),
    describe_row=lambda c: f"{c.name} id={c.thing_id} {c.before} -> {c.after}",
    rerun_safe=False,
)


# ============= EOF =============================================
