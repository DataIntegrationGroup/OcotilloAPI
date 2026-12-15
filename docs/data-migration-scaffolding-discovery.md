---
generated-by: claude-opus-5-5
generated-on: 2026-12-15
prompted-by: jirhiker
---

# Data migration scaffolding: discovery (BDMS-1438)

This is the output of the BDMS-1438 discovery. It audits what the migrations in
`data_migrations/migrations/` repeat, proposes shared helpers and a fuller
template, and breaks the implementation into follow-on tasks. Nothing here
changes code.

State audited: `staging` at `64563f9` (2026-12-15), 12 registered migrations
plus 3 in `_superseded/`. The ticket counted 8 migrations, 2 with a dry run;
there are now 12, 6 with a dry run.

## 1. What the package gives a migration today

- `base.py`: the `DataMigration` dataclass. `run(session)` is required;
  `dry_run(session)` is optional and its return value is ignored by the runner.
- `runner.py`: checks the pinned Alembic revision is applied, skips migrations
  already in `data_migration_history`, calls `run`, inserts the history row and
  commits. `dry_run_migration` calls `dry_run` and always rolls back.
- `migrations/_template.py`: an empty `run()` and a `MIGRATION` with the short
  id format `YYYYMMDD_0000`, which no migration uses (every id is the full module
  name).

Everything else each migration writes itself.

## 2. Audit

| Migration | Writes | Dry run | Output | Batching | Versioned table | Commits itself |
|---|---|---|---|---|---|---|
| 20260205_0001 move NMA location notes | Core insert `Notes`, Core update `Location` | no | none | own loop, 1000 | **`Location` via Core** | yes |
| 20260714_0001 publish project areas | Core update `Group` | no | none | - | - | yes |
| 20260819_0001 drop unknown alternate ids | Core **delete** `ThingIdLink` | **no** | `print` | - | - | no |
| 20260820_0001 acoustic data maturity | Core update `TransducerObservation` | no | `print` | - | - | no |
| 20260901_0001 lexicon category descriptions | Core update `LexiconCategory` | no | `print` | - | - | no |
| 20260905_0003 group table parity | ORM upsert + **delete** `Group` | yes | `logger` | - | - | yes |
| 20260914_0001 casing diameter ft to in | ORM `Thing` | yes | `logger` + CSV | - | `Thing` via ORM | no |
| 20260916_0001 seed EPA limits | ORM insert terms, parameters, limits | no | `print` | - | ORM | no |
| 20261001_0001 Thing release status | ORM `Thing` | yes | `logger` + CSV | - | `Thing` via ORM | no |
| 20261002_0001 OLWC depth and MP height | ORM `Thing`, `Observation`, `MeasuringPointHistory` | yes | `logger` + CSV | - | ORM | no |
| 20261105_0001 stratigraphic intervals | Core insert/update `StratigraphicInterval`, `Notes` | yes | `print` | - | - | no |
| 20261110_0001 water level release status | ORM `Observation`, `FOR UPDATE` | yes | `logger` + CSV | own helper, 5000 | `Observation` via ORM | no |

### Repeated scaffolding

1. **Plan, then dry run or apply.** Six migrations split a read-only `_plan()`
   from the writes, and their `dry_run` and `run` open with the same three lines
   (plan, write report, log plan). Since the runner already rolls back after a
   dry run, the split exists so `run` and `dry_run` describe the same set. It is
   rewritten every time, and the older migrations skip it.
2. **CSV change report.** `_write_change_report` appears four times (0914, 1001,
   1002, 1110), about 35 lines each, with the same docstring: `REPORT_DIR =
   Path("reports")` relative to the working directory, a UTC timestamp in the
   file name (1110 adds a `Z`, the others do not), a `DictWriter` whose columns
   repeat the plan dataclass field by field.
3. **Plan logging.** Each `_log_plan` logs one line per row, a summary count, a
   warning when nothing matched, and the report path. The per-row format and
   the summary are migration-specific; the frame is not.
4. **Guarded ORM apply on a versioned table.** 0914, 1001 and 1110 repeat the
   same block: load the planned ids, raise if the count differs from the plan,
   assign attributes, `flush()`, check the values took, log the count. 1110 also
   locks the rows (`with_for_update`), filters on the expected old value,
   batches the id list, and verifies by reading back from the database instead
   of the in-memory objects. 1002 checks by re-planning and expecting nothing
   left.
5. **"Why ORM and not Core" docstrings.** Four module docstrings explain that
   Continuum writes `*_version` rows only from the unit of work, so bulk Core DML
   skips history, and warn against `.revert()`. The rule is right and belongs in
   one place.
6. **Id batching.** 1110 batches `IN` lists at 5000 because pg8000 caps a
   statement at 32767 parameters; 0205 has its own 1000-row buffer. Every other
   migration builds unbounded `IN` lists, which is fine at today's sizes but not
   guaranteed.
7. **Output.** Five migrations `print`, five use `transfers.logger.logger`. The
   runner and the 2026-09 onward migrations import the logger from `transfers/`,
   a package now marked deprecated, and that import opens a log file under
   `transfers/logs/` as a side effect.

### Inconsistencies that are bugs or hazards, not just duplication

- **Three migrations commit inside `run`** (0205, 0714, 0905_0003). The runner
  commits the work together with the history row; committing earlier means a
  failure after the inner commit leaves changes applied with no history row, so
  the next run repeats them. 1110 has a comment saying the runner owns the
  transaction, which is the rule, but nothing enforces it.
- **0205 updates `Location`, a versioned table, with Core `update()`**, so those
  changes have no `location_version` rows. Recorded here so the helper can
  refuse the pattern, not to fix it.
- **0819 deletes rows with no dry run**, which `base.py` and
  `docs/data-modeling-new-datasets.md` say a deleting migration must have.
- **CSV reports are lost on the workflow.** The `Data Migrations` workflow runs
  `run` on a GitHub runner, and `reports/` is not uploaded, so production keeps
  only the job log. 1110's docstring calls this out. The workflow also has no
  dry-run action, so a dry run against production is a local CLI run.
- `data_migration_history.checksum` exists and is never written.

## 3. Top helper candidates

In order of value:

| # | Helper | Why | Benefit |
|---|---|---|---|
| 1 | `planned_migration(...)` factory: one code path for `run` and `dry_run` | The plan/report/log/apply shell is the most repeated block, and the older migrations show that without a scaffold authors skip the dry run | `dry_run` comes for free; `run` cannot drift from what `dry_run` showed |
| 2 | `write_change_report(...)` | Four near-identical copies; inconsistent stamps | One file-name format, columns from the dataclass, a single place to redirect output (tests, workflow artifact) |
| 3 | `apply_orm_updates(...)` for versioned tables | The most subtle repeated code: count guard, lock, expected-old-value filter, flush, read-back check | Correct history rows by default; the 1110 version (the most careful) becomes the baseline for everyone |
| 4 | `assert_not_versioned(Model)` / `core_update(...)` | 0205 shows the Core-on-versioned mistake is easy to make | Fails loudly instead of silently skipping history |
| 5 | `batched(ids, size)` | Copied once, needed anywhere ids get large | Trivial, removes a footgun |
| 6 | A `data_migrations` logger | `print` vs `transfers.logger`, deprecated-package coupling | One output channel the workflow log captures |

### Do not generalize

- **Multi-table planning with deferred closures** (1002: `_setter`/`_inserter`,
  `_plan_history_split`). The plan is a list of heterogeneous operations across
  three tables. The factory should accept it (any plan object works), but there
  should be no helper for building such plans.
- **Snapshot parity with multi-pass writes** (0905_0003): upsert, re-parent by
  name, then prune safely. One-off logic.
- **Bulk Core insert with `RETURNING`** on non-versioned tables (1105). Core is
  the right call there; the helper should not push it to the ORM.
- **Seeding from `core/*.json`** (0901, 0916). Two cases, both small; a helper
  would hide the "do not overwrite edits" rule each one states.
- **Abort semantics.** 1110 aborts the whole run when one class of row is
  present. Support it as a hook (`plan.abort_reason`), but leave the decision of
  what aborts to the migration.
- **Re-plan-to-verify** (1002). Valid, but only cheap when the plan is cheap;
  keep it opt-in through a `verify` callback rather than the default.

## 4. Proposed design

### Where the code lives

`data_migrations/scaffold.py`, next to `base.py`. These are orchestration
helpers that use the session, so `domain/` (no SQLAlchemy) is the wrong place
for them and `services/` is for API-facing orchestration. Pure rules a migration
uses (unit conversion, name classification) still go in `domain/` per ADR4.

### API

```python
# data_migrations/scaffold.py
from dataclasses import dataclass, field
from typing import Callable, Generic, Iterable, Iterator, Literal, Sequence, TypeVar

Mode = Literal["dry_run", "run"]
Row = TypeVar("Row")

log = logging.getLogger("data_migrations")

REPORT_DIR_ENV = "OCO_DATA_MIGRATION_REPORT_DIR"  # default: ./reports


@dataclass
class Plan(Generic[Row]):
    """What a migration would do. Built read-only; never written to."""
    rows: list[Row]                      # one entry per change, usually a frozen dataclass
    skipped: list[str] = field(default_factory=list)   # human notes, logged and reported
    warnings: list[str] = field(default_factory=list)
    abort_reason: str | None = None      # set -> run raises before any write; dry run logs it


def planned_migration(
    *,
    id: str,
    alembic_revision: str,
    name: str,
    description: str,
    plan: Callable[[Session], Plan[Row]],
    apply: Callable[[Session, Plan[Row]], None],
    report: str | None = None,                    # report file stem; None = no CSV
    describe_row: Callable[[Row], str] = str,     # one log line per row
    verify: Callable[[Session, Plan[Row]], None] | None = None,
    is_repeatable: bool = False,
) -> DataMigration:
    """Build a DataMigration whose run and dry_run share one code path.

        plan -> write report -> log -> [dry_run: return plan]
             -> abort check -> apply -> flush -> verify -> log result

    apply must not commit or roll back; the runner owns the transaction and
    commits the changes together with the data_migration_history row.
    """


def write_change_report(
    stem: str, rows: Sequence[Row], *, mode: Mode, columns: Sequence[str] | None = None
) -> Path:
    """CSV at <REPORT_DIR>/<stem>_<YYYY-MM-DDTHH_MM_SSZ>.csv, with a `mode` column.

    Columns default to the dataclass fields of the rows. A filesystem write,
    deliberately outside the transaction: a dry run's report survives rollback.
    """


def apply_orm_updates(
    session: Session,
    model: type[Base],
    changes: Mapping[int, Mapping[str, object]],   # id -> {attr: new value}
    *,
    expect: Mapping[str, object] | None = None,    # e.g. {"release_status": "draft"}
    lock: bool = True,
    batch_size: int = ID_BATCH_SIZE,
) -> int:
    """Attribute-assign changes so Continuum writes *_version rows.

    Loads the ids (batched, SELECT ... FOR UPDATE when lock, filtered on expect),
    raises if any planned row is missing or no longer matches expect, assigns,
    flushes, then re-reads the columns from the database and raises if any value
    did not take. Returns the number of rows changed.
    """


def assert_not_versioned(model: type[Base]) -> None:
    """Raise if model is Continuum-versioned. Call before Core update()/delete()."""


ID_BATCH_SIZE = 5000  # pg8000 caps a statement at 32767 bind parameters

def batched(ids: Iterable[int], size: int = ID_BATCH_SIZE) -> Iterator[list[int]]: ...
```

`DataMigration` itself does not change, so the runner, registry, CLI and the
12 existing migrations keep working untouched. `planned_migration` is a
constructor for it, not a subclass.

### How dry_run and run share one path

```python
def _execute(session, mode):
    p = plan(session)
    path = write_change_report(report, p.rows, mode=mode) if report else None
    _log_plan(name, p, describe_row, path, mode)
    if mode == "dry_run":
        return p
    if p.abort_reason:
        raise ValueError(f"{p.abort_reason}. Nothing was changed; see {path}")
    if not p.rows:
        return None
    apply(session, p)
    session.flush()
    if verify:
        verify(session, p)
    log.info("%s - applied %d changes; report: %s", name, len(p.rows), path)

return DataMigration(..., run=lambda s: _execute(s, "run"),
                     dry_run=lambda s: _execute(s, "dry_run"))
```

The dry run executes exactly the code the real run does up to the first write.
The runner's `session.rollback()` after a dry run stays as the backstop.

### What a migration author writes

The 20261001_0001 Thing release status backfill, rewritten on the helpers
(about 60 lines instead of 250, docstring aside):

```python
@dataclass(frozen=True)
class PlannedChange:
    thing_id: int
    well_name: str
    location_id: int
    release_status_before: str
    release_status_after: str


def _plan(session: Session) -> Plan[PlannedChange]:
    things = session.scalars(select(Thing).join(...).where(...)).all()
    rows = [
        PlannedChange(t.id, t.name, loc.id, t.release_status, loc.release_status)
        for t in things
        if (loc := t.current_location) and loc.release_status in COPYABLE_STATUSES
    ]
    return Plan(rows, warnings=[] if rows else ["no Things matched"])


def _apply(session: Session, plan: Plan[PlannedChange]) -> None:
    apply_orm_updates(
        session,
        Thing,
        {r.thing_id: {"release_status": r.release_status_after} for r in plan.rows},
        expect={"release_status": DRAFT},
    )


MIGRATION = planned_migration(
    id="20261001_0001_backfill_well_inventory_thing_release_status",
    alembic_revision="a3b4c5d6e7f8",
    name="Backfill well inventory Thing release status from its Location",
    description="...",
    plan=_plan,
    apply=_apply,
    report="backfill_thing_release_status",
    describe_row=lambda r: f"{r.well_name} id={r.thing_id} "
                           f"{r.release_status_before} -> {r.release_status_after}",
)
```

### Template

`_template.py` becomes the example above with placeholders: a module docstring
with the headings every good migration here already has (what is wrong and why,
how rows are selected, what is never touched, how to reverse it), a frozen
`PlannedChange`, `_plan`, `_apply`, and a `planned_migration(...)` call. The id
placeholder changes to the full module name. A short comment points to
`docs/data-migrations.md` for the cases the factory does not fit, where a plain
`DataMigration(run=..., dry_run=...)` is still allowed.

### Runner changes (small)

- Log through the `data_migrations` logger, not `transfers.logger`.
- Detect a migration that committed on its own: compare a sentinel (for example
  `session.in_transaction()` plus a savepoint marker, or a `before_commit`
  session event set for the duration of `run`) and raise. This makes the "the
  runner owns the transaction" rule enforceable instead of a comment. The three
  old migrations that commit are applied; the check only needs to hold for new
  ones, so a `before_commit` listener that raises is enough.

## 5. Validation refactor: recommendation

Per the release runbooks, every migration from 20260901_0001 on is recorded as
applied on production except **20261105_0001** (stratigraphic intervals), which
is pending its production run (BDMS-1640). The four older ones (0205, 0714,
0819, 0820) predate the runbooks; confirm them with a workflow `status` run
before task D starts.

**Refactor 20261001_0001 and 20260914_0001 onto the helpers.** They are near
twins (single versioned table, ORM attribute assignment, CSV report), small, and
fully covered by tests in `tests/test_data_migrations.py` that pin their
behaviour and report contents. Both are recorded as applied on production, so the refactor
cannot change what any database has; the reason to touch applied code is that
they are the closest existing proof that the helpers fit, and they would
become the reference examples the docs point to. Keep their CSV column names
identical so the tests pass unchanged apart from the report-dir setup.

**Leave alone:**

| Migration | Why |
|---|---|
| 20261105_0001 | Not yet applied on production. Freeze its code until BDMS-1640 runs it; the code that was reviewed for the release is the code that should run. |
| 20261110_0001 | The most careful implementation and the source of the `apply_orm_updates` design; it is also the record of exactly what ran in production run 43979027365. Lift its logic into the helper, do not rewrite it. |
| 20261002_0001 | Heterogeneous multi-table plan (see "Do not generalize"). |
| 20260905_0003 | One-off snapshot parity logic. |
| 20260205, 0714, 0819, 0820, 0901, 0916 | Small, applied (or long since run), nothing to gain. Their hazards (inner commits, Core on `Location`, delete with no dry run) are fixed going forward by the helpers and runner check, not by editing history. |
| `_superseded/` | Not registered. |

## 6. Test and doc changes

**Tests**

- New `tests/test_data_migration_scaffold.py`:
  - `write_change_report`: columns from dataclass fields, `mode` column, `Z`
    stamp, honours `OCO_DATA_MIGRATION_REPORT_DIR`.
  - `batched`: boundaries.
  - `apply_orm_updates`: writes `thing_version` rows; raises on a missing id;
    raises when `expect` no longer matches (row changed after planning); batches
    over `ID_BATCH_SIZE` ids.
  - `assert_not_versioned`: raises for `Thing`, passes for `Notes`.
  - `planned_migration`: dry run returns the plan and writes nothing; run with
    `abort_reason` raises before `apply` is called; run with an empty plan does
    not call `apply`; `verify` runs after flush.
  - Runner: a migration that commits inside `run` raises.
- `tests/test_data_migrations.py`: point the two refactored migrations' tests at
  the env var (or keep `monkeypatch.setattr(module, "REPORT_DIR", ...)` working
  through a module-level alias). No assertions change.
- A structural test over the registry: every migration whose id sorts after the
  scaffold lands must provide `dry_run`; the existing ones without it are listed
  in an explicit allowlist (the same pattern as `tests/test_authorization.py`).
- `tests/test_data_migrations_cli.py`: unchanged.

**Docs**

- New `docs/data-migrations.md`: authoring guide. The template walk-through, the
  ORM-vs-Core rule for versioned tables (moved out of four module docstrings),
  the transaction rule, the report and where it ends up, the dry-run-locally
  then `run` via workflow procedure from 1110's docstring, and when a plain
  `DataMigration` is the right call.
- `docs/data-modeling-new-datasets.md` "Data migrations" section: point to the
  new guide and replace the bullet list with a one-line summary.
- `CLAUDE.md`: a short "Data migrations" paragraph with a "read
  `docs/data-migrations.md` before adding one" pointer, matching the other
  areas.

## 7. Follow-on tasks

| Task | Contents | LOE |
|---|---|---|
| A. Scaffold helpers | `data_migrations/scaffold.py` (factory, report, `apply_orm_updates`, `assert_not_versioned`, `batched`, logger) and its tests | M |
| B. Runner hardening | `data_migrations` logger instead of `transfers.logger`; raise on a commit inside `run`; dry-run allowlist test | S |
| C. Template and docs | New `_template.py`, `docs/data-migrations.md`, update `data-modeling-new-datasets.md` and `CLAUDE.md` | S |
| D. Validation refactor | Move 20261001_0001 and 20260914_0001 onto the helpers; existing tests stay green | S |
| E. Workflow (optional, CI) | Upload `reports/` as a workflow artifact so production runs keep the CSV; add a `dry-run` action | S |

A, B and C can land as one PR or three. D depends on A. E is independent and
touches `.github/workflows/`, so it should be its own ticket.
