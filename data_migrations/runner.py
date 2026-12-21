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
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    MetaData,
    String,
    Table,
    event,
    func,
    select,
)
from sqlalchemy.orm import Session

from data_migrations.base import DataMigration
from data_migrations.log import ensure_logging, logger
from data_migrations.registry import get_migration, list_migrations

# Applied migrations that commit inside run(). They predate the commit check,
# and only run again under --force. New migrations must not be added here: the
# runner commits a migration's changes together with its history row, and a
# commit inside run() leaves changes applied with no history row if anything
# fails afterwards.
COMMITS_INSIDE_RUN = frozenset(
    {
        "20260205_0001_move_nma_location_notes",
        "20260714_0001_publish_project_areas",
        "20260905_0003_group_table_parity_with_staging",
    }
)

metadata = MetaData()
data_migration_history = Table(
    "data_migration_history",
    metadata,
    Column("id", String(100), nullable=False),
    Column("alembic_revision", String(100), nullable=False),
    Column("name", String(255), nullable=False),
    Column("is_repeatable", Boolean, nullable=False, default=False),
    Column("applied_at", DateTime(timezone=True), nullable=False),
    Column("checksum", String(64), nullable=True),
)


@dataclass(frozen=True)
class MigrationStatus:
    id: str
    alembic_revision: str
    name: str
    is_repeatable: bool
    applied_count: int
    last_applied_at: datetime | None


def ensure_history_table(session: Session) -> None:
    metadata.create_all(bind=session.get_bind(), tables=[data_migration_history])


def _applied_counts(session: Session) -> dict[str, int]:
    stmt = select(data_migration_history.c.id, func.count().label("count")).group_by(
        data_migration_history.c.id
    )
    return {row.id: int(row.count) for row in session.execute(stmt).all()}


def _last_applied_map(session: Session) -> dict[str, datetime]:
    stmt = select(
        data_migration_history.c.id,
        func.max(data_migration_history.c.applied_at).label("last_applied_at"),
    ).group_by(data_migration_history.c.id)
    return {row.id: row.last_applied_at for row in session.execute(stmt).all()}


def get_status(session: Session) -> list[MigrationStatus]:
    ensure_history_table(session)
    applied_counts = _applied_counts(session)
    last_applied = _last_applied_map(session)
    statuses = []
    for migration in list_migrations():
        statuses.append(
            MigrationStatus(
                id=migration.id,
                alembic_revision=migration.alembic_revision,
                name=migration.name,
                is_repeatable=migration.is_repeatable,
                applied_count=applied_counts.get(migration.id, 0),
                last_applied_at=last_applied.get(migration.id),
            )
        )
    return statuses


def _record_migration(session: Session, migration: DataMigration) -> None:
    session.execute(
        data_migration_history.insert().values(
            id=migration.id,
            alembic_revision=migration.alembic_revision,
            name=migration.name,
            is_repeatable=bool(migration.is_repeatable),
            applied_at=datetime.now(tz=timezone.utc),
        )
    )


def _is_applied(session: Session, migration: DataMigration) -> bool:
    stmt = (
        select(func.count())
        .select_from(data_migration_history)
        .where(data_migration_history.c.id == migration.id)
    )
    return session.execute(stmt).scalar_one() > 0


def _get_applied_alembic_revisions(session: Session) -> set[str]:
    root = Path(__file__).resolve().parents[1]
    cfg = Config(str(root / "alembic.ini"))
    cfg.set_main_option("script_location", str(root / "alembic"))

    connection = session.connection()
    context = MigrationContext.configure(connection)
    heads = context.get_current_heads()
    script = ScriptDirectory.from_config(cfg)

    applied: set[str] = set()
    for head in heads:
        for rev in script.iterate_revisions(head, "base"):
            applied.add(rev.revision)
    return applied


def _ensure_alembic_applied(
    session: Session,
    migration: DataMigration,
    applied_revisions: set[str] | None = None,
) -> None:
    if applied_revisions is None:
        applied_revisions = _get_applied_alembic_revisions(session)
    if migration.alembic_revision not in applied_revisions:
        raise ValueError(
            f"Alembic revision {migration.alembic_revision} not applied for "
            f"data migration {migration.id}"
        )


class MigrationCommitError(RuntimeError):
    """A migration committed inside run() or dry_run()."""


def _call_without_commit(session: Session, migration: DataMigration, fn) -> object:
    """Call fn(session), raising if it commits.

    The listener is removed before returning, so the runner's own commit of the
    history row afterwards is unaffected.
    """

    def _refuse_commit(_session: Session) -> None:
        raise MigrationCommitError(
            f"Data migration {migration.id} committed inside {fn.__name__}(). "
            "The runner owns the transaction: flush instead of committing."
        )

    event.listen(session, "before_commit", _refuse_commit)
    try:
        return fn(session)
    finally:
        event.remove(session, "before_commit", _refuse_commit)


def _is_rerun_safe(migration: DataMigration) -> bool:
    return migration.is_repeatable or migration.rerun_safe


def _refuse_unsafe_force(migration: DataMigration) -> None:
    raise ValueError(
        f"Refusing to force a re-run of data migration {migration.id}: it is "
        "already applied and not marked rerun_safe, so running it again could "
        "change the same rows a second time. Write a new migration instead."
    )


def run_migration(
    session: Session,
    migration: DataMigration,
    *,
    force: bool = False,
) -> bool:
    ensure_logging()
    ensure_history_table(session)
    applied_revisions = _get_applied_alembic_revisions(session)
    _ensure_alembic_applied(session, migration, applied_revisions=applied_revisions)

    if not migration.is_repeatable and _is_applied(session, migration):
        if not force:
            logger.info("Skipping data migration %s (already applied)", migration.id)
            return False
        if not migration.rerun_safe:
            _refuse_unsafe_force(migration)

    logger.info("Running data migration %s - %s", migration.id, migration.name)
    if migration.id in COMMITS_INSIDE_RUN:
        migration.run(session)
    else:
        _call_without_commit(session, migration, migration.run)
    _record_migration(session, migration)
    session.commit()
    return True


def run_migration_by_id(
    session: Session, migration_id: str, *, force: bool = False
) -> bool:
    migration = get_migration(migration_id)
    if migration is None:
        raise ValueError(f"Unknown data migration: {migration_id}")
    return run_migration(session, migration, force=force)


def dry_run_migration(session: Session, migration: DataMigration) -> None:
    """
    Report what a migration would change without writing anything.

    Rolls back afterwards so a preview can never leave state behind, and does
    not touch data_migration_history.
    """
    if migration.dry_run is None:
        raise ValueError(f"Data migration {migration.id} has no dry run")

    ensure_logging()
    _ensure_alembic_applied(session, migration)
    logger.info("Dry run of data migration %s - %s", migration.id, migration.name)
    try:
        _call_without_commit(session, migration, migration.dry_run)
    finally:
        session.rollback()


def dry_run_migration_by_id(session: Session, migration_id: str) -> None:
    migration = get_migration(migration_id)
    if migration is None:
        raise ValueError(f"Unknown data migration: {migration_id}")
    dry_run_migration(session, migration)


def run_all(
    session: Session,
    *,
    include_repeatable: bool = False,
    force: bool = False,
    allowed_alembic_revisions: set[str] | None = None,
) -> list[str]:
    ensure_logging()
    if allowed_alembic_revisions is None:
        allowed_alembic_revisions = _get_applied_alembic_revisions(session)
    migrations = list_migrations()

    # Check every forced re-run up front, so a refusal stops run-all before it
    # has applied (and committed) anything.
    if force:
        ensure_history_table(session)
        for migration in migrations:
            if (
                migration.alembic_revision in allowed_alembic_revisions
                and not _is_rerun_safe(migration)
                and _is_applied(session, migration)
            ):
                _refuse_unsafe_force(migration)

    ran = []
    for migration in migrations:
        if (
            allowed_alembic_revisions is not None
            and migration.alembic_revision not in allowed_alembic_revisions
        ):
            logger.info(
                "Skipping data migration %s (alembic revision %s not applied)",
                migration.id,
                migration.alembic_revision,
            )
            continue
        _ensure_alembic_applied(
            session, migration, applied_revisions=allowed_alembic_revisions
        )
        if migration.is_repeatable and not include_repeatable:
            logger.info(
                "Skipping repeatable migration %s (include_repeatable=false)",
                migration.id,
            )
            continue
        if run_migration(session, migration, force=force):
            ran.append(migration.id)
    return ran
