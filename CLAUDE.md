# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

OcotilloAPI (also known as NMSampleLocations) is a FastAPI-based geospatial sample data management system for the New Mexico Bureau of Geology and Mineral Resources. It uses PostgreSQL with PostGIS for storing and querying spatial data related to sample locations, field observations, water chemistry, and more.

This project is **migrating data from the legacy AMPAPI system** (SQL Server, NM_Aquifer schema) to a new PostgreSQL + PostGIS stack. Transfer scripts in `transfers/` handle data conversion from legacy tables.

## Key Commands

### Environment Setup
```bash
# Install dependencies (requires uv package manager)
uv venv
source .venv/bin/activate  # On Mac/Linux
# Same sync CI runs. `cli` and `ingestion` are dependency groups the API never
# imports (kept out of the production export) but `oco` and the tests need --
# without them pytest fails on openpyxl/fsspec. `uv sync` uninstalls groups you
# don't request, so a bare `uv sync --locked` drops them. `--dev` is uv's default
# and `--all-extras` is a no-op (the project defines no extras); both are kept
# to match CI. See README "Setup" for the per-flag breakdown.
uv sync --locked --all-extras --dev --group cli --group ingestion

# Setup pre-commit hooks
pre-commit install

# Configure environment
cp .env.example .env
# Edit .env with database credentials
```

### Database Operations
```bash
# Run migrations
alembic upgrade head

# Create a new migration
alembic revision --autogenerate -m "description"

# Rollback one migration
alembic downgrade -1
```

### Development Server
```bash
# Local development (requires PostgreSQL + PostGIS installed)
uvicorn main:app --reload

# Docker (includes database)
docker compose up --build
```

### Testing
```bash
# Run all tests
uv run pytest

# Run specific test file
uv run pytest tests/test_sample.py

# Run specific test function
uv run pytest tests/test_sample.py::test_add_sample

# Run with coverage
uv run pytest --cov

# Set up test database (PostgreSQL with PostGIS required)
createdb -h localhost -U <user> ocotilloapi_test
psql -h localhost -U <user> -d ocotilloapi_test -c "CREATE EXTENSION IF NOT EXISTS postgis;"
```

**Test Database**: Tests automatically use `ocotilloapi_test` database. The test framework sets `POSTGRES_DB=ocotilloapi_test` in `tests/__init__.py` before importing the database engine.

**Environment Variables**: Tests read from `.env` file but override the database name:
```bash
POSTGRES_HOST=localhost
POSTGRES_PORT=5432
POSTGRES_USER=<username>
POSTGRES_PASSWORD=<password>
# POSTGRES_DB in .env is ignored during tests - always uses ocotilloapi_test
```

### Data Migration
Both legacy transfer drivers are **deprecated** (see `transfers/README.md`); they
raise `DeprecationWarning` and take no new migrations, but stay runnable for
backfills.
```bash
# NM_Aquifer (AMPAPI) -> new schema. Deprecated.
python -m transfers.transfer

# NM_Wells (geothermal) Phase-1 staging mirror. Deprecated.
python -m transfers.transfer_geothermal
```

## Architecture

### Data Model Hierarchy

The system follows a hierarchical structure for field data collection:

```
Location (geographic point)
  └── Thing (monitoring point at location: well, spring, etc.)
      └── FieldEvent (visit to a thing on a date)
          └── FieldActivity (specific activity during event: water level, chemistry, etc.)
              └── Sample (physical sample collected during activity)
                  └── Observation (measurement/result from sample: pH, groundwater level, etc.)
```

**Key Relationships:**
- Each level inherits context from parent (location → thing → event → activity → sample → observation)
- `Thing` has geometry (PostGIS Point, WGS84/SRID 4326) and attributes (depth, construction details)
- `FieldEvent` links participants (contacts) to field visits
- `Sample` can have depth intervals (`depth_top`, `depth_bottom`) and QC types
- `Observation` links to `Parameter` (from lexicon) and stores value/units

### Directory Structure

```
├── alembic/              # Database migrations
├── api/                  # Route handlers (one file per resource)
├── cli/                  # Ocotillo CLI commands (oco)
├── core/                 # Application configuration
│   ├── app.py            # FastAPI app initialization
│   ├── dependencies.py   # Dependency injection (auth, DB session)
│   └── permissions.py    # Authentication/authorization logic
├── db/                   # SQLAlchemy models (one file per table/resource)
│   ├── engine.py         # Database connection configuration
│   └── ...
├── domain/               # Business rules as plain functions (no DB, no HTTP)
├── schemas/              # Pydantic schemas (validation, serialization)
├── services/             # Orchestration: load, call domain rules, persist
├── tests/                # Pytest test suite
│   ├── conftest.py       # Shared fixtures (test data setup)
│   └── __init__.py       # Sets test database (ocotilloapi_test)
├── transfers/            # Data migration scripts from AMPAPI (SQL Server)
│   ├── transfer.py       # Main transfer orchestrator
│   ├── well_transfer.py  # Well/thing data migration
│   └── ...
└── main.py               # Application entry point
```

### Domain Rules

`domain/` holds business rules as plain functions over plain values -- unit
conversion, cross-column validation, deterministic naming. Modules there import
nothing from `api/`, `db/`, `schemas/`, or `services/`, and no `fastapi`,
`sqlalchemy`, `pydantic`, or `httpx`, so the rules are testable without a
database.

`services/` loads the data, calls the rule, and persists the result. Domain
errors subclass `ValueError` because the CSV importers treat a `ValueError`
raised on a row as a per-row validation failure.

Extraction is opportunistic, not a migration: move a rule into `domain/` when
you are already editing it and it is shared, subtle, or awkward to test in
place. Read **`ADR4.md`** before extending the layer.

### CSV importer field staff

The water level and well inventory importers read the same staff columns
(`field_staff`, `field_staff_2`, `field_staff_3`, and `measuring_person` aliased
`sampler`). The rules that need no database live in `domain/field_staff.py`; the
persistence they share -- creating `FieldEventParticipant` rows and picking the
one that goes on `sample.field_event_participant_id` -- lives in
`services/field_event_participant_helper.py`.

**A null `sample.field_event_participant_id` loses the collector outright.** No
other column records who took a measurement, so an importer that skips the link
drops the attribution silently. Well inventory did exactly that until
2026-09-14. Read **`docs/sample-collector-link.md`** before changing either
importer's staff handling, or before planning the backfill for the samples that
gap left behind.

### Chemistry isotope results

The `IsotopeResults` tab of the chemistry field spreadsheet loads into
`NMA_MinorTraceChemistry` through `oco water-chemistry isotope-upload` /
`isotope-sync-sheet` (`services/chemistry_isotopes.py`), separately from the
field-sheet and LIMS ingests because the results arrive later and from several
labs. It never creates a sample, and never writes the sample's single
`nma_WCLab_ID`, which the LIMS ingest relies on to adopt a sample. Read
**`docs/chemistry-isotope-ingest.md`** before changing it.

### Stratigraphic intervals

`stratigraphic_interval` (formerly `thing_geologic_formation_association`) is a
well's stratigraphic log: one row per depth interval, with an optional
formation, its own lithology, modifier, contributing-unit flag and source.
`NGWMN_Lithology` publishes only the interval's own logged lithology, never the
formation's. Read **`docs/stratigraphic-intervals.md`** before changing the
table, the view, or the `NMA_Stratigraphy` backfill.

### Data migrations

`data_migrations/migrations/` holds row-level fixes to data already in the
database, recorded in `data_migration_history` and run by hand (`oco
data-migrations`, or the Data Migrations workflow), never on deploy. **Every new
migration is built with `planned_migration`** (`data_migrations/scaffold.py`),
starting from `_template.py`; a test fails otherwise. It gives `run` and
`dry_run` one code path. The runner refuses a commit
inside `run`, and refuses `--force` on an applied migration not marked
`rerun_safe`. Read **`docs/data-migrations.md`** and
**`data_migrations/AGENTS.md`** before adding or changing one.

### Authentication & Authorization

The system uses **Authentik** for OAuth2 authentication with role-based access control:

**Permission Levels** (defined in `core/dependencies.py`):
- **Viewer**: Read-only access to all public entities
- **Editor**: Can modify existing records (includes Viewer permissions)
- **Admin**: Can create new records (includes Editor + Viewer permissions)

The hierarchy is enforced in code, via `authenticated(any_of=[...])` group lists —
`Admin` satisfies an editor- or viewer-gated route without needing all three
Authentik groups granted.

**AMP-Specific Roles**: `AMP.Admin`, `AMP.Editor`, `AMP.Viewer` for legacy
AMPAPI integration, dotted to match OcotilloUI. They replaced `AMPAdmin`,
`AMPEditor`, `AMPViewer`.

**Role families are orthogonal**: general `Admin` confers nothing in the AMP or
Lexicon families. Only tiers *within* a family nest.

**Transducer observation writes are `AMP.Admin`.** The hydrograph corrector's
publish and range-delete routes, and the per-reading edit and delete, all sit
on `amp_admin_dependency`; the reads stay on the viewer tier. They were gated on
a standalone `AMP.Staging` group while the workbench was validated, and that
group is gone. Read **`docs/hydrograph-correction-publish.md`** before changing
them.

**Authorization is opt-in per endpoint** — a `user: <role>_dependency` parameter
in the signature, not a router-level `dependencies=[...]`. Omitting it produces a
fully public endpoint with no error. `tests/test_authorization.py` holds the
allowlist of intentionally anonymous routes and fails on anything else. Note the
annotation must be a *type annotation* (`user: viewer_dependency`), never a
default value (`user=viewer_dependency`) — the latter silently disables the
dependency and FastAPI treats it as a query parameter.

**Development bypass**: `AUTHENTIK_DISABLE_AUTHENTICATION=1` is honored only when
`MODE=development`. Any other `MODE` (including unset) makes
`assert_auth_configuration()` abort startup.

**`@in_public_schema`** (`core/app.py`) controls anonymous OpenAPI visibility
only — it grants no access and removes no dependency. Apply it only to routes
that genuinely have none.

**`/ogcapi-internal` is gated outside `Depends()`.** It is a raw Starlette
Mount, so `core/internal_ogc_auth.py` gates it at the ASGI layer instead. It
accepts a bearer Authentik JWT carrying `OGC.Internal`, **or** a static API key
presented as a bearer token, as the Basic password, or as `?token=`. Only the
key digests are stored, as `label:sha256hex` entries in `INTERNAL_OGC_API_KEYS`
— sourced in deployed environments from the Secret Manager secret
`internal-ogc-api-keys` at deploy time, so revoking a key needs a redeploy.
Never a GitHub secret. The static keys exist because
ArcGIS Pro cannot send a bearer token at all and neither desktop client can
refresh an Authentik token. Read **`docs/internal-ogc-desktop-gis.md`** before
changing the credential paths.

**User-issued API keys** live in the `api_key` table and are the preferred
source. `/api_key` mints, lists, renames, and revokes them; revocation takes
effect on the next request, and every key expires (365 days, default and
ceiling). Only the SHA-256 digest is stored. The routes are gated on
`internal_ogc_dependency` — the `OGC.Internal` group — **not** on a general
role: a key is a pre-authorized stand-in for that group, so minting one is
exactly as privileged as holding it, and a lower gate would let a Viewer issue
themselves internal-mount access. Keys authorize `/ogcapi-internal` and nothing
else. Read **`docs/api-key-management.md`** before widening that scope.

**`/ogcapi-internal` carries landowner PII.** The `water_well_field_operations`
collection publishes contact name, organization, role, phone and email for well
owners and operators, plus staff-written access notes. Every credential the
mount accepts reaches it, the static keys included. It is internal-only with
**no public twin** — `ogc_water_well_field_operations` does not exist and must
never be created. The layer also honours `end_date` when reading history
tables, unlike `ogc_actively_monitored_wells`, so "may we sample here" cannot
outlive the permission that granted it. Read
**`docs/water-well-field-operations-layer.md`** before changing it, and
**`docs/water-well-field-operations-columns.md`** for where each column comes
from.

### OGC field descriptions

Per-column `title`/`description`/unit for every collection lives in
`core/ogc-field-descriptions.yml`, keyed by backing relation, and is published
on `/schema` and `/queryables` through `core/feature_provider.py` and a wrapper
over pygeoapi's queryables handler. The feature leans on unpinned behaviour of
the pinned pygeoapi version — most sharply, `BaseProvider.fields` returns
`self._fields` and never calls `get_fields()`. Read
**`docs/ogc-field-descriptions.md`** before changing field metadata or
upgrading pygeoapi.

### Database Configuration

The application supports two database modes (configured via `DB_DRIVER` in `.env`):

1. **Google Cloud SQL** (`DB_DRIVER=cloudsql`): Uses Cloud SQL Python Connector
2. **Standard PostgreSQL** (default): Direct pg8000/asyncpg connection

**Connection String Format** (standard mode):
```
postgresql+pg8000://{user}:{password}@{host}:{port}/{database}
```

### Spatial Data

- **Coordinate System**: WGS84 (SRID 4326) for all geometries
- **Geometry Types**: PostGIS `Point` for thing locations
- **Legacy Migration**: Transfer scripts convert from UTM (SRID 26913) to WGS84
- **GeoAlchemy2**: Used for SQLAlchemy ↔ PostGIS integration

### Refine UI list filters

Ocotillo UI passes DataGrid filters as repeated query parameters named `filter`, each containing JSON `{ "field", "operator", "value" }`. Association-backed columns (`contacts` on wells, `things` on contacts) are **virtual**: they map to EXISTS subqueries in `services/query_helper.py`, not to `ILIKE` on an ORM proxy.

Sorting the wells list by **Monitoring status** or **Well status** uses SQL subqueries on `StatusHistory`, not Python `@property` accessors, because `ORDER BY` must see database expressions.

Read **`docs/refine-json-filters-and-virtual-fields.md`** before changing filter behavior or adding virtual fields.

### Error Handling

All custom exceptions should use `PydanticStyleException` for consistent API error responses:

```python
from services.exceptions_helper import PydanticStyleException

raise PydanticStyleException(
    status_code=409,
    detail=[{
        "loc": ["body", "sample_name"],
        "msg": "Sample with sample_name X already exists.",
        "type": "value_error",
        "input": {"sample_name": "X"}
    }]
)
```

**Validation Strategy**:
- **422 errors**: Pydantic validation on incoming request data (automatic)
- **409 errors**: Database constraint violations (manual checks in endpoints)

## Model Change Workflow

For a dataset the system does not yet hold -- deciding where it belongs in the
Location/Thing/FieldEvent/Sample/Observation model, and what to build in what
order -- read **`docs/data-modeling-new-datasets.md`** first. The workflow below
covers changes to models that already exist.

When modifying data models:

1. **Update DB Model**: Revise model in `db/` directory
2. **Update Schemas**: Revise Pydantic schemas in `schemas/`
   - Add field validators using `@field_validator` or `@model_validator`
   - Input validation (422 errors) → Pydantic validators
   - Database validation (409 errors) → Manual checks in endpoint
3. **Create Migration**: `alembic revision --autogenerate -m "description"`
4. **Update Tests**:
   - Update fixtures in `tests/conftest.py`
   - Update POST test payloads and assertions
   - Update PATCH test payloads and assertions
   - Update GET test assertions
   - Add validation tests if needed
5. **Update Transfer Scripts**: Revise field mappings in `transfers/` (if migrating legacy data)

**Schema Conventions**:
- `Create` schemas: `<type>` for non-nullable, `<type> | None = None` for nullable
- `Update` schemas: All fields optional with `None` defaults
- `Response` schemas: `<type>` for non-nullable, `<type> | None` for nullable

## Testing Notes

- **Test Database**: Uses `ocotilloapi_test` (set automatically by `tests/__init__.py`)
- **Test Client**: `TestClient` from FastAPI (`tests/__init__.py`)
- **Authentication Override**: Tests bypass Authentik auth using `override_authentication()` fixture
- **Fixtures**: Session-scoped fixtures in `conftest.py` create test data
- **Cleanup Helpers**:
  - `cleanup_post_test(model, id)`: Delete records created by POST tests
  - `cleanup_patch_test(model, payload, original_data)`: Rollback PATCH test changes

## CI/CD

GitHub Actions workflows (`.github/workflows/`):
- **tests.yml**: Runs pytest with PostGIS Docker service container
- **format_code.yml**: Code formatting checks
- **release.yml**: Sentry release tracking

## Legacy System Migration

**Deprecated.** Both legacy drivers are frozen -- `transfers/transfer.py`
(NM_Aquifer/AMPAPI) and `transfers/transfer_geothermal.py` (NM_Wells, with
`nmw_mirror_transfer.py`, `nmw_sql_dump.py`, `export_nmw_csvs.py`). Entry points
raise `DeprecationWarning`. Do not add new migrations to either. They remain
runnable because live API routes still read the `NMA_*` and `NMW_*` tables.
Read **`transfers/README.md`** before touching this layer.

Their tests live in `tests/transfers/` and **do not gate CI** --
`.github/workflows/tests.yml` runs pytest with `--ignore=tests/transfers`, and
`transfers/*` is omitted from coverage in `pyproject.toml`. Run them by hand:
`uv run pytest tests/transfers`. Tests for the `NMA_*`/`NMW_*` ORM models
(`db/nma_legacy.py`, `db/nmw_legacy.py`) stay in `tests/` proper and still gate
CI, since live routes depend on those models.

Still live, *not* deprecated: `services/scoped_transfer.py` and the
`oco scoped-transfer` command, which import the individual NM_Aquifer
transferers directly.

**Source**: AMPAPI (SQL Server, `NM_Aquifer` schema)
**Target**: OcotilloAPI (PostgreSQL + PostGIS)

**Transfer Scripts** (`transfers/`):
- `well_transfer.py`: Migrates well/thing data with coordinate transformation
- `waterlevels_transfer.py`: Migrates groundwater level observations
- `contact_transfer.py`: Migrates contact records
- `link_ids_transfer.py`: Migrates legacy ID mappings

## Additional Resources

- **API Docs**: `http://localhost:8000/docs` (Swagger UI) or `/redoc` (ReDoc)
- **OGC API**: `http://localhost:8000/ogcapi` for OGC API - Features endpoints
- **CLI**: `oco --help` for Ocotillo CLI commands
- **Sentry**: Error tracking and performance monitoring integrated
