---
generated-by: claude-opus-5-5
generated-on: 2026-12-16
prompted-by: jirhiker
---

# AGENTS: writing a data migration

Read this before adding or changing anything under `data_migrations/`. The full
guide, with the reasoning, is `docs/data-migrations.md`.

## Use the scaffold. Always.

Every new migration is built with `planned_migration` from
`data_migrations/scaffold.py`. `tests/test_data_migration_scaffold.py::
test_every_new_migration_uses_the_scaffold` fails otherwise. Do not build a
plain `DataMigration`, and never add an id to `BEFORE_SCAFFOLD` in that test:
that set is frozen.

## Steps

1. Copy `migrations/_template.py` to
   `migrations/YYYYMMDD_NNNN_short_description.py`. Use today's date and the
   next free `NNNN` for that date. The module name is the migration `id`; a test
   checks they match.
2. Set `alembic_revision` to the schema revision that introduced what the
   migration depends on (look in `alembic/versions/`), not just the current head.
3. Fill in the module docstring: what is wrong and why (with the Jira key), the
   selection rule, what is left alone, whether a re-run is a no-op, how to
   reverse it, and the `oco data-migrations` commands.
4. `PlannedChange`: a frozen dataclass, one instance per change. Its fields,
   in order, are the CSV report's columns.
5. `_plan(session) -> Plan[PlannedChange]`: read only. Select by provenance (the
   importer's `FieldActivity.activity_type`, a legacy global id) rather than by
   values someone could have edited. Put notes in `Plan.skipped` /
   `Plan.warnings`; set `Plan.abort_reason` to stop `run` before any write.
6. `_apply(session, plan)`: make exactly the planned changes.
   - Versioned model (`Thing`, `Location`, `Observation`, `Parameter`,
     `RegulatoryLimit`, `AquiferSystem`, `GeologicFormation`, anything with
     `__versioned__`): use `apply_orm_updates(session, Model, {id: {attr:
     value}}, expect={...})`. Never Core `update()`/`delete()` on these: it
     skips the `*_version` history.
   - Non-versioned model: call `assert_not_versioned(Model)`, then Core is
     fine, e.g. `session.execute(update(Model), rows)`. Split long id lists
     with `batched(ids)`.
   - Never `session.commit()` or `session.rollback()`. Flush if you need ids.
     The runner raises `MigrationCommitError` on a commit.
7. `MIGRATION = planned_migration(...)` with `report=ReportSpec(stem,
   PlannedChange)` and a `describe_row` lambda for the log. Set
   `rerun_safe=True` only if the selection excludes rows already changed, so a
   second run finds nothing. Otherwise leave it `False`, and the runner refuses
   `--force` once it is applied.
8. Optional `verify=` callback: re-check after the flush and raise if anything
   did not take.
9. Expose `run = MIGRATION.run` and `dry_run = MIGRATION.dry_run` at module
   level so tests can call them directly.

## Rules

- Copy constants (cutoffs, unit factors, status lists) into the module. A
  migration must reproduce the rule it ran with, so do not import a value that
  may change.
- Never edit a migration that has been applied; write a new one. Code under
  `migrations/_superseded/` is not registered; leave it.
- Log with `from data_migrations.log import logger`. Not `print`, not
  `transfers.logger`.
- Plans that are not plain column updates still use the scaffold: make each
  operation a row with an `action` field and dispatch on it in `_apply`.
- Do not add to `runner.COMMITS_INSIDE_RUN`.

## Tests

Add a section to `tests/test_data_migrations.py`, loading the module with
`importlib.import_module("data_migrations.migrations.<module>")`. Point reports
at a temp dir with
`monkeypatch.setenv("OCO_DATA_MIGRATION_REPORT_DIR", str(tmp_path))`. Cover:

- the rows it changes;
- look-alike rows it must leave alone;
- `dry_run` changes nothing and writes a report;
- for `rerun_safe=True`, a second `run` changes nothing (see
  `test_backfill_thing_release_status_second_run_changes_nothing`).

Run `uv run pytest tests/test_data_migrations.py
tests/test_data_migration_scaffold.py`, then `black` and `flake8` on the files
you touched.

## Example

`migrations/20261001_0001_backfill_well_inventory_thing_release_status.py` is
the reference migration on the scaffold. The older migrations predate it; do
not copy their structure.

## Running

```bash
oco data-migrations run <id> --dry-run   # writes the CSV report, changes nothing
oco data-migrations run <id>
oco data-migrations status
```

Data migrations never run on deploy. Staging and production use the manually
dispatched Data Migrations workflow, which a person triggers. Do not trigger it
yourself.
