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
Merge the duplicate projects production kept after the group-parity migration.

``20260905_0003_group_table_parity_with_staging`` brought production's
``group`` table to staging's *names*, but it never deletes a group that holds
wells, prunes only a short reviewed list, and created staging's renamed
survivors (``Sacramento Mountains``, ``San Acacia Reach``) as new empty rows
beside production's originals. The BDMS-1143 consolidation that removed these
duplicates on staging (``_superseded/20260810_0001``) never ran on production.

This migration finishes that job for production, from a read-only report taken
against production on 2026-12-17 (104 groups). Two passes:

1. Merge. Each folded row's wells are linked to the survivor -- the row that
   carries staging's name -- and the folded row is deleted. A well already in
   the survivor is not linked twice.
2. Delete. Geographic Area rows staging already deleted, all holding no wells:
   the empty copies of projects that live under another name, and the areas the
   webmap no longer has.

Every row is selected by ``(name, group_type)``, exactly and case-sensitively
(``water Level Network`` and ``Water Level Network`` differ only in case), and
must also carry the id and well count recorded in the report. Ids are not
stable across environments, so an id is a check, never a selector.

All or nothing. If any row that is present has drifted from the report -- a
different id, a different well count, child groups, or a folded row whose
survivor is missing -- ``run`` raises before writing anything. A row that is
absent is skipped: that is what staging, a fresh database, and a second run
look like, so the migration is a no-op there.

Dropped with their rows, on purpose: the boundaries on the deleted Geographic
Areas. Each is either a copy of a boundary the survivor already holds, or one
staging removed because the webmap no longer serves it. ``Southern Sacramento
Mountains`` (92) is the latter; staging's ``Sacramento Mountains`` has no
boundary either.

Review the dry run before applying:

    oco data-migrations run 20261217_0001_merge_production_duplicate_projects --dry-run
"""

from __future__ import annotations

from dataclasses import dataclass, field

from sqlalchemy import delete, func, insert, select
from sqlalchemy.orm import Session

from data_migrations.base import DataMigration
from db.group import Group, GroupThingAssociation
from transfers.logger import logger

MONITORING_PLAN = "Monitoring Plan"
GEOGRAPHIC_AREA = "Geographic Area"


@dataclass(frozen=True)
class GroupRef:
    """A production group as the 2026-12-17 report recorded it."""

    name: str
    group_type: str | None
    expected_id: int
    expected_wells: int | None  # None: not checked (a survivor that is still live)


@dataclass(frozen=True)
class Merge:
    survivor: GroupRef
    folded: tuple[GroupRef, ...]


MERGES: tuple[Merge, ...] = (
    Merge(
        survivor=GroupRef("Tiffany Fire", MONITORING_PLAN, 119, None),
        folded=(
            # Identical membership: the same 277 wells in both.
            GroupRef("Tiffany Fire Restoration", MONITORING_PLAN, 20, 277),
            GroupRef("Tiffany Fire Recovery", MONITORING_PLAN, 47, 277),
        ),
    ),
    Merge(
        # Created empty by the parity migration on 2026-09-23.
        survivor=GroupRef("Sacramento Mountains", MONITORING_PLAN, 140, None),
        folded=(
            GroupRef("Sacramento Mtns", MONITORING_PLAN, 5, 493),
            # Every one of its wells is also in Sacramento Mtns.
            GroupRef("SM Watershed", MONITORING_PLAN, 8, 492),
            GroupRef("Southern Sacramento Mountains", GEOGRAPHIC_AREA, 92, 0),
        ),
    ),
    Merge(
        # Created by the parity migration on 2026-09-23, carries the boundary.
        survivor=GroupRef("San Acacia Reach", MONITORING_PLAN, 141, None),
        folded=(GroupRef("San Acacia", MONITORING_PLAN, 56, 47),),
    ),
    Merge(
        survivor=GroupRef("Water Level Network", MONITORING_PLAN, 39, None),
        folded=(GroupRef("water Level Network", MONITORING_PLAN, 125, 1),),
    ),
)

DELETES: tuple[GroupRef, ...] = (
    # Empty Geographic Area copies of a project that lives under another name.
    GroupRef("Pueblo of Picuris", GEOGRAPHIC_AREA, 79, 0),  # Picuris Pueblo
    GroupRef("Arroyo Seco Area", GEOGRAPHIC_AREA, 80, 0),  # Arroyo Seco
    GroupRef("Arroyo Hondo Area", GEOGRAPHIC_AREA, 81, 0),  # Arroyo Hondo
    # Sandia and N. Manzano Mtns.
    GroupRef("Sandia and northern Manzano Mountains", GEOGRAPHIC_AREA, 105, 0),
    GroupRef("central and western Dona Ana County", GEOGRAPHIC_AREA, 114, 0),
    # Beside Monitoring Plan 'Animas River' (27), which holds the wells and the
    # boundary. The parity pass keyed groups by name alone and never saw it.
    GroupRef("Animas River", GEOGRAPHIC_AREA, 95, 0),
    # Areas the webmap no longer serves; staging deleted them. Approved for
    # deletion on production 2026-12-17.
    GroupRef("Hydrogeology of Aztec Quadrangle", GEOGRAPHIC_AREA, 100, 0),
    GroupRef("Ambrosia Lake", GEOGRAPHIC_AREA, 101, 0),
    GroupRef("Arroyo Chico-Torreon Wash", GEOGRAPHIC_AREA, 102, 0),
    GroupRef("north-eastern Socorro County", GEOGRAPHIC_AREA, 103, 0),
    GroupRef("eastern Valencia County", GEOGRAPHIC_AREA, 104, 0),
    GroupRef("Guadalupe County", GEOGRAPHIC_AREA, 107, 0),
    GroupRef("De Baca County", GEOGRAPHIC_AREA, 111, 0),
    GroupRef("Lea County", GEOGRAPHIC_AREA, 112, 0),
    GroupRef("Grant County", GEOGRAPHIC_AREA, 115, 0),
)


class DuplicateProjectDrift(RuntimeError):
    """Production no longer matches the report this migration was written from."""


@dataclass(frozen=True)
class PlannedMerge:
    survivor_id: int
    survivor_name: str
    folded_id: int
    folded_name: str
    wells_linked: int  # new links on the survivor
    wells_already_there: int


@dataclass
class Plan:
    merges: list[PlannedMerge] = field(default_factory=list)
    deletes: list[tuple[int, str]] = field(default_factory=list)
    absent: list[str] = field(default_factory=list)
    drift: list[str] = field(default_factory=list)


def _label(ref: GroupRef) -> str:
    return f"{ref.name!r} ({ref.group_type or 'NULL'})"


def _find(session: Session, ref: GroupRef) -> list[int]:
    stmt = select(Group.id).where(Group.name == ref.name)
    stmt = stmt.where(
        Group.group_type.is_(None)
        if ref.group_type is None
        else Group.group_type == ref.group_type
    )
    return list(session.scalars(stmt).all())


def _thing_ids(session: Session, group_id: int) -> set[int]:
    return set(
        session.scalars(
            select(GroupThingAssociation.thing_id).where(
                GroupThingAssociation.group_id == group_id
            )
        ).all()
    )


def _children(session: Session, group_id: int) -> int:
    return session.scalar(
        select(func.count()).select_from(Group).where(Group.parent_group_id == group_id)
    )


def _check(session: Session, ref: GroupRef, plan: Plan) -> int | None:
    """Return the row's id if it is present and matches the report."""
    ids = _find(session, ref)
    if not ids:
        return None
    group_id = ids[0]
    problems = []
    if group_id != ref.expected_id:
        problems.append(f"id is {group_id}, report recorded {ref.expected_id}")
    if ref.expected_wells is not None:
        wells = len(_thing_ids(session, group_id))
        if wells != ref.expected_wells:
            problems.append(
                f"holds {wells} wells, report recorded {ref.expected_wells}"
            )
    if problems:
        plan.drift.append(f"{_label(ref)}: " + "; ".join(problems))
        return None
    return group_id


def build_plan(session: Session) -> Plan:
    """Resolve both passes against live data. Writes nothing."""
    plan = Plan()

    for merge in MERGES:
        survivor_ids = _find(session, merge.survivor)
        present = [ref for ref in merge.folded if _find(session, ref)]
        if not present:
            plan.absent.extend(_label(ref) for ref in merge.folded)
            continue
        if not survivor_ids:
            plan.drift.append(
                f"survivor {_label(merge.survivor)} is missing, but "
                + ", ".join(_label(ref) for ref in present)
                + " would be folded into it"
            )
            continue
        survivor_id = _check(session, merge.survivor, plan)
        if survivor_id is None:
            continue
        survivor_things = _thing_ids(session, survivor_id)
        for ref in merge.folded:
            folded_id = _check(session, ref, plan)
            if folded_id is None:
                if not _find(session, ref):
                    plan.absent.append(_label(ref))
                continue
            if _children(session, folded_id):
                plan.drift.append(f"{_label(ref)} has child groups")
                continue
            folded_things = _thing_ids(session, folded_id)
            plan.merges.append(
                PlannedMerge(
                    survivor_id=survivor_id,
                    survivor_name=merge.survivor.name,
                    folded_id=folded_id,
                    folded_name=ref.name,
                    wells_linked=len(folded_things - survivor_things),
                    wells_already_there=len(folded_things & survivor_things),
                )
            )
            # A later folded row of the same merge sees the links this one adds.
            survivor_things |= folded_things

    for ref in DELETES:
        if ref.expected_wells != 0:
            plan.drift.append(f"{_label(ref)}: a delete must expect 0 wells")
            continue
        group_id = _check(session, ref, plan)
        if group_id is None:
            if not _find(session, ref):
                plan.absent.append(_label(ref))
            continue
        if _children(session, group_id):
            plan.drift.append(f"{_label(ref)} has child groups")
            continue
        plan.deletes.append((group_id, ref.name))

    return plan


def _log_plan(plan: Plan) -> None:
    logger.info(
        "duplicate projects: merge=%d delete=%d absent=%d drift=%d",
        len(plan.merges),
        len(plan.deletes),
        len(plan.absent),
        len(plan.drift),
    )
    for m in plan.merges:
        logger.info(
            "  merge   %s (%d) -> %s (%d): link %d wells, %d already there",
            m.folded_name,
            m.folded_id,
            m.survivor_name,
            m.survivor_id,
            m.wells_linked,
            m.wells_already_there,
        )
    for group_id, name in plan.deletes:
        logger.info("  delete  %s (%d)", name, group_id)
    for label in plan.absent:
        logger.info("  absent  %s", label)
    for problem in plan.drift:
        logger.warning("  DRIFT   %s", problem)


def dry_run(session: Session) -> Plan:
    plan = build_plan(session)
    _log_plan(plan)
    return plan


def run(session: Session) -> None:
    plan = build_plan(session)
    _log_plan(plan)
    if plan.drift:
        raise DuplicateProjectDrift(
            "production has drifted from the 2026-12-17 report; nothing was "
            "written. Re-run the report and update this migration: "
            + " | ".join(plan.drift)
        )

    for m in plan.merges:
        survivor_things = _thing_ids(session, m.survivor_id)
        new_links = sorted(_thing_ids(session, m.folded_id) - survivor_things)
        if new_links:
            session.execute(
                insert(GroupThingAssociation),
                [{"group_id": m.survivor_id, "thing_id": t} for t in new_links],
            )
        # ON DELETE CASCADE removes the folded row's own association rows.
        session.execute(delete(Group).where(Group.id == m.folded_id))

    delete_ids = [group_id for group_id, _ in plan.deletes]
    if delete_ids:
        session.execute(delete(Group).where(Group.id.in_(delete_ids)))

    session.commit()


MIGRATION = DataMigration(
    id="20261217_0001_merge_production_duplicate_projects",
    alembic_revision="d6e7f8a9b0c1",
    name="Merge production's duplicate projects",
    description=(
        "Folds production's leftover duplicate project groups into the row "
        "carrying staging's name, moving their wells, and deletes the empty "
        "Geographic Areas staging already removed. Refuses on any drift from "
        "the 2026-12-17 production report; a no-op where the rows are absent."
    ),
    run=run,
    is_repeatable=False,
    dry_run=dry_run,
)
