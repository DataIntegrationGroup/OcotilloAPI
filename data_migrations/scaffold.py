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
"""Shared scaffolding for data migrations.

A migration built with ``planned_migration`` supplies two functions: ``plan``,
which reads the database and returns what it would change, and ``apply``,
which makes those changes. The factory wires them into one code path that both
``run`` and ``dry_run`` go through, so a dry run executes exactly what the real
run does up to the first write:

    plan -> change report -> log -> [dry_run stops here and returns the plan]
         -> abort check -> apply -> flush -> verify -> log result

The other helpers cover what migrations kept rewriting: the CSV change report,
the guarded attribute-assignment update on Continuum-versioned tables, and id
batching. See ``docs/data-migrations.md`` for how to use them and when a plain
``DataMigration`` is the better fit.
"""

from __future__ import annotations

import csv
import dataclasses
import math
import os
from dataclasses import dataclass, field
from datetime import datetime, timezone
from numbers import Number
from pathlib import Path
from typing import (
    Callable,
    Generic,
    Iterable,
    Iterator,
    Literal,
    Mapping,
    Sequence,
    TypeVar,
)

from sqlalchemy import select
from sqlalchemy.orm import Session

from data_migrations.base import DataMigration
from data_migrations.log import logger

Mode = Literal["dry_run", "run"]
Row = TypeVar("Row")

# Where change reports go. Relative paths resolve against the working directory.
REPORT_DIR_ENV = "OCO_DATA_MIGRATION_REPORT_DIR"
DEFAULT_REPORT_DIR = Path("reports")

# pg8000 caps a statement at 32767 bind parameters, so long id lists are split.
ID_BATCH_SIZE = 5000


def batched(ids: Iterable[int], size: int = ID_BATCH_SIZE) -> Iterator[list[int]]:
    """Yield ``ids`` in lists of at most ``size``."""
    if size < 1:
        raise ValueError("batch size must be at least 1")
    batch: list[int] = []
    for item in ids:
        batch.append(item)
        if len(batch) == size:
            yield batch
            batch = []
    if batch:
        yield batch


@dataclass
class Plan(Generic[Row]):
    """What a migration would do. Built read-only; ``apply`` consumes it.

    Iterating a plan, or taking its ``len``, goes over ``rows``.
    """

    # One entry per change, usually a frozen dataclass. These go in the report.
    rows: list[Row]
    # Human notes. Logged only; to put a skipped item in the report, make it a
    # row with an action column instead.
    skipped: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    # When set, run raises before any write. A dry run logs it and returns.
    abort_reason: str | None = None

    def __iter__(self) -> Iterator[Row]:
        return iter(self.rows)

    def __len__(self) -> int:
        return len(self.rows)


@dataclass(frozen=True)
class ReportSpec:
    """How to write a migration's CSV change report."""

    # File name prefix: <stem>_<UTC stamp>.csv
    stem: str
    # A dataclass. Its fields, in order, are the CSV columns, so an empty plan
    # still writes a header.
    row_type: type
    # Overrides the columns taken from row_type (a subset, or another order).
    columns: Sequence[str] | None = None
    # Adds a leading ``mode`` column (dry_run or run).
    include_mode: bool = False

    def fieldnames(self) -> list[str]:
        if self.columns is not None:
            return list(self.columns)
        if not dataclasses.is_dataclass(self.row_type):
            raise TypeError(
                f"ReportSpec.row_type must be a dataclass, got {self.row_type!r}"
            )
        return [f.name for f in dataclasses.fields(self.row_type)]


def report_dir() -> Path:
    return Path(os.environ.get(REPORT_DIR_ENV) or DEFAULT_REPORT_DIR)


def write_change_report(spec: ReportSpec, rows: Sequence[Row], *, mode: Mode) -> Path:
    """Write ``rows`` to <report dir>/<stem>_<YYYY-MM-DDTHH_MM_SS_ffffffZ>.csv.

    A plain filesystem write, deliberately outside the database transaction: a
    dry run's report survives the rollback, which makes it the durable record
    of what was planned. Every call leaves its own file. The stamp carries
    microseconds and the file is opened exclusively, so two runs can never
    overwrite each other's report; a clash raises ``FileExistsError``.
    """
    directory = report_dir()
    directory.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H_%M_%S_%fZ")
    path = directory / f"{spec.stem}_{stamp}.csv"

    columns = spec.fieldnames()
    fieldnames = (["mode"] if spec.include_mode else []) + columns
    with path.open("x", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            record = {name: getattr(row, name) for name in columns}
            if spec.include_mode:
                record["mode"] = mode
            writer.writerow(record)
    return path


def is_versioned(model: type) -> bool:
    """True for SQLAlchemy-Continuum versioned models (``__versioned__``)."""
    return hasattr(model, "__versioned__")


def assert_not_versioned(model: type) -> None:
    """Raise if ``model`` is Continuum-versioned.

    Call before a Core ``update()`` or ``delete()``. Continuum writes
    ``*_version`` rows only from the Session's unit of work, so bulk Core DML on
    a versioned table changes rows with no history, and the history is the only
    record of the old values. Use ``apply_orm_updates`` for those tables.
    """
    if is_versioned(model):
        raise TypeError(
            f"{model.__name__} is Continuum-versioned; Core DML would skip its "
            "version history. Use apply_orm_updates instead."
        )


def _same(a: object, b: object) -> bool:
    if (
        isinstance(a, Number)
        and isinstance(b, Number)
        and not isinstance(a, bool)
        and not isinstance(b, bool)
    ):
        return math.isclose(float(a), float(b), rel_tol=1e-9, abs_tol=1e-12)
    return a == b


def apply_orm_updates(
    session: Session,
    model: type,
    changes: Mapping[int, Mapping[str, object]],
    *,
    expect: Mapping[str, object] | None = None,
    lock: bool = True,
    batch_size: int = ID_BATCH_SIZE,
) -> int:
    """Set new values on rows by attribute assignment, so history is written.

    ``changes`` maps a primary key ``id`` to ``{attribute: new value}``.
    ``expect`` is the state every row must still be in, e.g.
    ``{"release_status": "draft"}``. Rows are loaded in batches, locked with
    ``SELECT ... FOR UPDATE`` when ``lock``, and filtered on ``expect``; if any
    planned row is missing or has moved on, nothing is assigned and this raises,
    because a partial apply would leave the change report describing rows that
    never changed. After assigning, it flushes and re-reads the columns from the
    database, raising if a value did not take.

    Does not commit. The runner commits the changes together with the
    ``data_migration_history`` row. Returns the number of rows changed.
    """
    if not changes:
        return 0

    expect = dict(expect or {})
    ids = sorted(changes)
    attributes = sorted({name for values in changes.values() for name in values})
    for name in [*attributes, *expect]:
        if not hasattr(model, name):
            raise AttributeError(f"{model.__name__} has no attribute {name!r}")

    loaded = []
    for batch in batched(ids, batch_size):
        stmt = select(model).where(
            model.id.in_(batch),
            *(getattr(model, name) == value for name, value in expect.items()),
        )
        if lock:
            stmt = stmt.with_for_update(of=model)
        loaded.extend(session.scalars(stmt))

    if len(loaded) != len(ids):
        found = {obj.id for obj in loaded}
        missing = [str(i) for i in ids if i not in found]
        condition = f" matching {expect}" if expect else ""
        raise ValueError(
            f"{model.__name__}: expected {len(ids)} rows{condition} to change, "
            f"loaded {len(loaded)}; missing or changed since planning: "
            f"{', '.join(missing[:20])}{' ...' if len(missing) > 20 else ''}. "
            "Nothing was changed."
        )

    for obj in loaded:
        for name, value in changes[obj.id].items():
            setattr(obj, name, value)
    session.flush()

    # Read back from the database, not the in-memory objects, so this checks
    # what the flush actually wrote.
    columns = [getattr(model, name) for name in attributes]
    written: dict[int, tuple] = {}
    for batch in batched(ids, batch_size):
        for row in session.execute(
            select(model.id, *columns).where(model.id.in_(batch))
        ):
            written[row[0]] = tuple(row[1:])

    unchanged = []
    for row_id in ids:
        values = dict(zip(attributes, written.get(row_id, ())))
        for name, value in changes[row_id].items():
            if name not in values or not _same(values[name], value):
                unchanged.append(f"{row_id}.{name}")
    if unchanged:
        raise ValueError(
            f"{model.__name__}: not changed after flush: {', '.join(unchanged[:20])}"
        )
    return len(loaded)


def _log_plan(
    prefix: str,
    plan: Plan,
    describe_row: Callable[[object], str],
    report: Path | None,
    mode: Mode,
) -> None:
    logger.info("%s - %s, %d planned changes", prefix, mode, len(plan.rows))
    for row in plan.rows:
        logger.info("%s   %s", prefix, describe_row(row))
    for note in plan.skipped:
        logger.info("%s   skipped: %s", prefix, note)
    for warning in plan.warnings:
        logger.warning("%s - %s", prefix, warning)
    if not plan.rows:
        logger.warning("%s - nothing to change", prefix)
    if plan.abort_reason:
        logger.error("%s - run aborts: %s", prefix, plan.abort_reason)
    if report is not None:
        logger.info("%s - change report: %s", prefix, report)


def is_scaffolded(migration: DataMigration) -> bool:
    """True when ``migration`` was built by ``planned_migration``."""
    return getattr(migration.run, "__module__", None) == __name__


def planned_migration(
    *,
    id: str,
    alembic_revision: str,
    name: str,
    description: str,
    plan: Callable[[Session], Plan[Row]],
    apply: Callable[[Session, Plan[Row]], None],
    report: ReportSpec | None = None,
    describe_row: Callable[[Row], str] = str,
    verify: Callable[[Session, Plan[Row]], None] | None = None,
    log_prefix: str | None = None,
    is_repeatable: bool = False,
    rerun_safe: bool = False,
) -> DataMigration:
    """Build a ``DataMigration`` whose ``run`` and ``dry_run`` share one path.

    ``plan(session)`` must only read. ``apply(session, plan)`` makes the
    changes and must not commit or roll back: the runner owns the transaction
    and commits the changes together with the ``data_migration_history`` row.
    ``apply`` is not called for an empty plan. ``verify(session, plan)``, when
    given, runs after the flush and should raise if the changes did not take.

    ``dry_run`` returns the plan; ``run`` returns None.
    """
    prefix = log_prefix or id

    def _execute(session: Session, mode: Mode) -> Plan[Row] | None:
        planned = plan(session)
        path = (
            write_change_report(report, planned.rows, mode=mode)
            if report is not None
            else None
        )
        _log_plan(prefix, planned, describe_row, path, mode)
        if mode == "dry_run":
            return planned

        if planned.abort_reason:
            where = f"; see {path}" if path is not None else ""
            raise ValueError(
                f"{prefix}: {planned.abort_reason}. Nothing was changed{where}"
            )
        if not planned.rows:
            return None

        apply(session, planned)
        session.flush()
        if verify is not None:
            verify(session, planned)
        logger.info("%s - applied %d changes", prefix, len(planned.rows))
        return None

    def run(session: Session) -> None:
        _execute(session, "run")

    def dry_run(session: Session) -> Plan[Row]:
        return _execute(session, "dry_run")

    return DataMigration(
        id=id,
        alembic_revision=alembic_revision,
        name=name,
        description=description,
        run=run,
        is_repeatable=is_repeatable,
        rerun_safe=rerun_safe,
        dry_run=dry_run,
    )


# ============= EOF =============================================
