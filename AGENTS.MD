# AGENTS: High-Volume Transfer Playbook

This repo pushes millions of legacy rows through SQLAlchemy. When Codex or any other agent has to work on
these transfers, keep the following rules in mind to avoid hour-long runs:

## Branching
- **Always branch off `staging`**, never off `main` or `production`. This applies to every `chore/`, `fix/`,
  and `feat/` (feature) branch, including ticket branches named after a Jira key.
- Fetch first so the new branch starts from the current remote tip:
  `git fetch origin staging && git switch -c <branch> origin/staging`.
- Open the PR against `staging`. Promotion to `production` happens later via a separate promotion PR — see
  `docs/release-flow.md`.
- The only exception is `hotfix/vX.Y.Z`, which branches off a release tag (`hotfix-start.yml`), not `staging`.

## 1. Skip ORM object construction once volume climbs
- **Do not call `session.bulk_save_objects`** for high frequency tables (e.g., transducer observations,
  water-levels, chemistry results). It still instantiates every mapped class and kills throughput.
- Instead, build plain dictionaries/tuples and call `session.execute(insert(Model), data)` or the newer
  SQLAlchemy `session.execute(stmt, execution_options={"synchronize_session": False})`.
- If validation is required (Pydantic models, bound schemas), validate first and dump to dicts before the
  Core insert.
- Exception: Continuum-versioned models (`__versioned__`, e.g. `Thing`, `Location`, `Observation`) need the
  ORM unit of work to write their `*_version` history. In data migrations use `apply_orm_updates` (section 3).

  
## 2. Running pytest safely
- Activate the repo virtualenv before testing: `source .venv/bin/activate` from the project root so all
  dependencies (sqlalchemy, fastapi, etc.) are available.
- Load environment variables from `.env` so pytest sees the same DB creds the app uses. For quick shells:
  `set -a; source .env; set +a`, or use `ENV_FILE=.env pytest ...` with `python-dotenv` installed.
- Many tests expect a running Postgres bound to the vars in `.env`; confirm `POSTGRES_*` values point to the
  right instance before running destructive suites.
- When done, `deactivate` to exit the venv and avoid polluting other shells.

## 3. Data migrations use the scaffold
- Every new data migration in `data_migrations/migrations/` is built with `planned_migration` from
  `data_migrations/scaffold.py`, starting from `data_migrations/migrations/_template.py`. A test fails for any
  new migration that is not. Read **`data_migrations/AGENTS.md`** first; `docs/data-migrations.md` has the
  reasoning.
- Write a read-only `_plan` returning a `Plan` of frozen dataclass rows, and an `_apply` that makes exactly
  those changes. `run` and `dry_run` share that path, and the CSV change report comes from the row dataclass.
- Never commit inside a migration; the runner commits with the history row and raises on an inner commit.
- Versioned models (`Thing`, `Location`, `Observation`, anything with `__versioned__`) change through
  `apply_orm_updates`, never Core `update()`/`delete()` (section 1 does not apply to them), so `*_version`
  history is written.
- Prefer selections that exclude rows already changed, so a re-run is a no-op; mark those `rerun_safe=True`.
  The runner refuses `--force` on any other applied migration.

## 4. Do a cleanup and code analysis pass after code changes
- After completing any code modification, do a cleanup and code analysis pass adjusted to the size and risk of the change.
- Check for obvious regressions, dead code, inconsistent config/docs/tests, and adjacent issues introduced by the change.
- Fix any concrete issues you find in that pass instead of stopping at implementation.
- After code cleanup, run `black` on the touched Python files and run `flake8` on the touched Python files before wrapping up.
- Run targeted validation for the modified area after cleanup; use broader validation when the change affects shared boot, deploy, or database paths.

Following this playbook keeps ETL runs measured in seconds/minutes instead of hours. EOF

## Activate python venv
Always use `source .venv/bin/activate` to activate the venv running python
