---
generated-by: claude-opus-5-5
generated-on: 2026-12-16
prompted-by: jirhiker
---

# Writing a data migration

Alembic changes schema. A **data migration** changes rows that already exist: a
backfill, a correction, a re-parenting. Each is one module in
`data_migrations/migrations/`, discovered by its module-level `MIGRATION`, and
recorded in `data_migration_history` once applied. They do not run on deploy;
see "Running one" below.

The design behind the scaffolding is in
[data-migration-scaffolding-discovery.md](data-migration-scaffolding-discovery.md)
(BDMS-1438).

## Start from the template

Copy `data_migrations/migrations/_template.py` to
`YYYYMMDD_NNNN_short_description.py`. The module name is the migration id; a
test checks they match. Then:

1. **Pin `alembic_revision`** to the schema revision the migration needs. Pin
   the revision that introduced what you depend on, not the head of the day, so
   an unrelated schema change cannot hold the run back.
2. **Fill in the docstring.** What is wrong and why, how rows are selected,
   what is left alone, whether a re-run is a no-op, and how to reverse it.
3. **Write `_plan`.** It only reads, and returns a `Plan` whose `rows` are
   frozen dataclass instances, one per change.
4. **Write `_apply`.** It makes exactly the changes in the plan, and never
   commits.
5. **Add tests** in `tests/test_data_migrations.py` (see below).

`planned_migration` turns those two functions into a `DataMigration` whose
`run` and `dry_run` share one code path:

```text
plan -> change report -> log -> [dry_run stops here and returns the plan]
     -> abort check -> apply -> flush -> verify -> log result
```

So a dry run executes exactly what the real run does up to the first write.
[20261001_0001](../data_migrations/migrations/20261001_0001_backfill_well_inventory_thing_release_status.py)
is the worked example.

## The helpers (`data_migrations/scaffold.py`)

| Helper | Use it for |
|---|---|
| `planned_migration(...)` | Building the migration. `report=`, `describe_row=` (one log line per row), `verify=` (runs after the flush, raises if a change did not take), `log_prefix=`, `rerun_safe=` |
| `Plan(rows, skipped=, warnings=, abort_reason=)` | What the migration would do. `skipped` and `warnings` are logged only. Set `abort_reason` to make `run` raise before any write while `dry_run` still reports everything |
| `ReportSpec(stem, row_type, columns=, include_mode=)` | The CSV change report. Columns are the dataclass fields of `row_type`, so an empty plan still writes a header |
| `apply_orm_updates(session, Model, {id: {attr: value}}, expect=)` | Changing rows on a versioned table. Locks the rows, re-checks `expect`, refuses a partial apply, flushes, and reads the values back |
| `assert_not_versioned(Model)` | Call before any Core `update()` or `delete()` |
| `batched(ids)` | Splitting long `IN` lists (pg8000 caps a statement at 32767 parameters) |

Log through `data_migrations.log.logger`, not `print` and not
`transfers.logger`.

## Rules

**The runner owns the transaction.** It commits your changes together with the
`data_migration_history` row. A commit inside `run` or `dry_run` raises
`MigrationCommitError`. Use `session.flush()` when you need ids. Three applied
migrations predate the check and are allowlisted in `runner.COMMITS_INSIDE_RUN`;
do not add to that list.

**Versioned tables take attribute assignment, never Core DML.** `Thing`,
`Location`, `Observation`, `Parameter`, `RegulatoryLimit`, `AquiferSystem` and
`GeologicFormation` are SQLAlchemy-Continuum versioned (`__versioned__` on the
model). Continuum builds `*_version` rows from the Session's unit of work at
flush time, and bulk Core `update()`/`delete()` never populates it, so those
changes would have no history, and the history is usually the only record of
the old values. Use `apply_orm_updates`. For tables that are not versioned,
Core is fine and faster: `session.execute(update(Model), rows)`.

**Do not use Continuum's `.revert()`** to undo a migration. It restores every
versioned column on the row, not just the ones the migration changed. Undo with
a second narrow migration.

**Every new migration is built with `planned_migration`.** That is what gives
it a dry run that runs the same code as the real run.
`test_every_new_migration_uses_the_scaffold` fails for any migration that is
not; the migrations registered before the scaffold are listed there as a frozen
set, and nothing may be added to it.

**`rerun_safe` only when a second run is a no-op.** The runner refuses
`--force` on an applied migration unless it is `rerun_safe` (or
`is_repeatable`). Set it when the selection excludes the rows the migration
already changed, as 20261001_0001 selects only Things still at `draft`. Do not
set it when the selection still matches afterwards: 20260914_0001 multiplies
casing diameters by 12, and a forced second run would do it again.

**Keep constants local.** A migration must reproduce the rule it ran with, so
copy a value (a cutoff, a unit factor, a status list) into the module rather
than importing one that may change.

**Leave applied migrations alone.** Their code is the record of what ran. A
correction is a new migration.

## Change reports

Reports go to `reports/` (gitignored), or to the directory in
`OCO_DATA_MIGRATION_REPORT_DIR`. File names are
`<stem>_<YYYY-MM-DDTHH_MM_SS_ffffffZ>.csv`, UTC, and are never overwritten.
A report is a filesystem write outside the transaction, so a dry run's report
survives the rollback.

The Data Migrations workflow does not keep `reports/`, so a production run
leaves only its job log. Review the dry run's report locally before the real
run.

## Tests

Follow the existing sections in `tests/test_data_migrations.py`: build the
rows the migration should change and the ones it must leave alone, call
`module.run(session)` and `module.dry_run(session)` directly, and point the
reports at `tmp_path` with
`monkeypatch.setenv("OCO_DATA_MIGRATION_REPORT_DIR", str(tmp_path))`. Cover at
least: the rows changed, the look-alike rows left alone, the dry run writing
nothing, and, for a `rerun_safe` migration, a second run changing nothing.

Modules whose names start with a digit are loaded with
`importlib.import_module("data_migrations.migrations.<module>")`.

## Running one

```bash
oco data-migrations list
oco data-migrations status
oco data-migrations run <id> --dry-run   # writes nothing, no history row
oco data-migrations run <id>
```

Against staging or production, use the manually dispatched **Data Migrations**
workflow (`.github/workflows/data_migrations.yml`), starting with
`action = status`. Prefer `action = run` with one id over `run-all`, which
applies every pending migration without a dry run.

## Plans that are not a list of row updates

Every new migration uses `planned_migration`; there is no plain-`DataMigration`
escape hatch. A plan's `rows` can be any dataclass, so a migration whose work is
not "set these columns on these rows" models each operation as a row (an
`action` field plus what it needs) and lets `_apply` dispatch on it. The report
then lists every operation. The older multi-pass migrations (20260905_0003,
20261002_0001) predate the scaffold and stay as they are.
