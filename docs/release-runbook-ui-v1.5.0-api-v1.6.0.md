---
generated-by: claude-opus-5-5
generated-on: 2026-12-16
prompted-by: jakeross
---

# Release runbook: Release 1.5 (OcotilloUI v1.5.0 + OcotilloAPI v1.6.0)

This is the step-by-step checklist for Release 1.5. It follows the same shape as
[`release-runbook-ui-v1.4.0-api-v1.5.0.md`](release-runbook-ui-v1.4.0-api-v1.5.0.md),
and it is written for someone who has **never run a release here before**.
Follow it top to bottom, in order. Do not skip a step because it looks obvious,
and do not reorder steps.

**This release is not like the last one.** Release 1.4 had no schema
migrations, so rolling back was a traffic switch. Release 1.5 carries **ten
Alembic revisions**, one of which renames a table. Once the deploy's migration
step has run, the old API code no longer works against the database. Read
section 0 in full before release day.

**If anything does not match what this document says will happen, stop and ask
in the release channel before doing anything else.** Stopping costs nothing.
Guessing in production can cost a lot.

For background on the branches and workflows, read
[`release-flow.md`](release-flow.md) once before release day.

---

## 0. What is shipping, and what needs care

| Repo | Production now | Shipping | How the version is set |
|---|---|---|---|
| OcotilloUI | `1.4.1` (hotfix, 2026-11-05) | **`1.5.0`** | By hand, in a PR that edits `package.json` ([OcotilloUI#439](https://github.com/DataIntegrationGroup/OcotilloUI/pull/439), section 3.1) |
| OcotilloAPI | `v1.5.0` (2026-10-21) | **`v1.6.0`** | Automatically, by release-please, from the commit titles |

Checked on 2026-12-14 against API `staging` at `a80b3ec3` and UI `staging` at
`dd2365e1`, and re-checked on 2026-12-15 against API `staging` at `b3fef09f` and
UI `staging` at `eff43081`. Between those two checks, API #1085 and #1089 and UI
#427, #437, #438, #440 and #442 merged into `staging`; they are covered below.
API #1104 (BDMS-1666, chemistry lookup indexes) was added to the release on
2026-12-15 after that check, and is covered below too. So is API #1090
(BDMS-1596, `review_state`), which was on the hold list but merged on
2026-12-15 at 11:59 PST and was kept in the release; and API #1106 (BDMS-1668,
EDR field cache, code only) and #1107 (CI only). Checked again at API
`staging` `64563f9`. Anything merged after that is not covered.

- **API.** `.release-please-manifest.json` on `production` is `1.5.0`. Since
  then `staging` has 39 `feat:` commits and no breaking-change markers (`!:` or
  `BREAKING CHANGE`), so release-please will cut **`v1.6.0`**. If the Release PR
  in step 4.4 shows any number other than `1.6.0`, stop and ask.
- **UI.** The UI has no version tags or GitHub releases, only
  `ocotillodev-deploy-*` deploy tags. `package.json` reads `1.4.1` on both
  `staging` and `production`, so the footer will keep saying `v1.4.1` unless
  [OcotilloUI#439](https://github.com/DataIntegrationGroup/OcotilloUI/pull/439)
  merges first.

### API changes (`staging` vs `production`: 386 commits, 78 merges)

Data model and migrations:

- **Stratigraphic intervals** (#1043, BDMS-1554): `thing_geologic_formation_association`
  is renamed to `stratigraphic_interval` and gains lithology, lithologic
  modifier, contributing unit, source and the legacy `GlobalID`.
  `NGWMN_Lithology` is rebuilt on it. Data comes from data migration
  `20261105_0001_backfill_stratigraphic_intervals` (section 6).
- **`release_level`** alongside `release_status` on 35 tables (#1052,
  BDMS-1382). Backfilled from `release_status` inside the migration.
- **`permission_grant` table** (#1025, #1039; BDMS-1532, BDMS-1534). Data model
  and validation only; nothing reads it yet.
- **Tritium** on the minor-chemistry OGC layers (#1007, BDMS-1499).
- **EDR**: the `waterlevels` EDR collection is replaced by
  **`manual_waterlevels`**, backed by the new `ogc_manual_waterlevels` view
  (#1062, BDMS-1599), and the water-chemistry views gain a `name` column. This
  changes a public URL. See "External consumers" below.
- **GiST indexes** on the point column of the OGC materialized views (#1079,
  BDMS-1612; discovery in #1077, BDMS-1609).
- **EDR `water_chemistry` rebuilt** (#1085, BDMS-1631): revision
  `04d4b3a71a68` drops the `ogc_water_chemistry` / `ogc_internal_water_chemistry`
  materialized views and recreates them as plain views, with qualifiers,
  radionuclides, field parameters, unit symbol and label, and well properties
  on each reading. The collection's time axis is now `collection_date` (a
  date). Revision `a7ee91cd499a` adds unit symbol and label to the
  `ogc_manual_waterlevels` views. `core/lexicon.json` gains the category
  `edr_water_chemistry_qualifiers` and its three terms, which only
  `oco initialize-lexicon` inserts (section 5).
- **Census geocode proxy** (#1089, BDMS-1648): new route
  `GET /geocode/address?q=`, viewer-gated, forwarding to the US Census
  geocoder. The new UI's address search calls it. No new secret or environment
  variable.
- **Chemistry lookup indexes** (#1104, BDMS-1666): revision `1c2af6c27829`
  adds five plain B-tree indexes, on `chemistry_sample_info_id` in
  `NMA_MajorChemistry`, `NMA_MinorTraceChemistry` and `NMA_Radionuclides`, and
  on `thing_id` in `NMA_Chemistry_SampleInfo` and
  `location_thing_association`. A single-well `water_chemistry`
  `locations/{id}` request should drop from about 1.6 s to under 100 ms. No
  data change.
- **`review_state`** (#1090, BDMS-1596): revision `b1c2d3e4f5a6` adds a
  non-null `review_state` (`provisional` / `approved` / `unknown`) to
  `observation`, `transducer_observation` and `transducer_observation_block`,
  and backfills it from `data_maturity`, `review_status` and `release_status`.
  It seeds its own `review_state` lexicon category and `unknown` term. Like
  `73d27e78571a`, it **raises on any value it does not map**; run the
  pre-check in 2.4b. On staging it took 2 min 17 s (`CD (Staging)` run for
  #1090, about 4.1 M `transducer_observation` rows).
- **EDR field cache** (#1106, BDMS-1668): the EDR provider caches discovered
  fields per collection instead of re-scanning the view on every request. Code
  only.
- **Smoke test** gains four anonymous checks (#1100): `manual_waterlevels`
  listed, the 1,000-feature cap, a bbox query, and `/ngwmn/lithology`.

Fixes:

- Public `/ogcapi` pages are **capped at 1,000 features**, and a larger `limit`
  now gets a `400` (#1076, BDMS-1608). The internal mount keeps 10,000. This is
  the BDMS-1607 outage fix.
- pygeoapi runtime files are written atomically, so all gunicorn workers boot
  reliably (#1082, BDMS-1647).
- HydroSync `replace_overlapping` now replaces only the readings inside the
  upload's span, splitting or narrowing blocks at the edges instead of deleting
  whole blocks (#1040, #1042; BDMS-1541).
- The well-inventory and water-level CSV importers now set the observation's
  release status (#1053, #1055; BDMS-1559, BDMS-1560).
- NGWMN feed: matches the legacy AMPAPI feed and omits null-depth water levels
  (#1048).
- Wells list: site-name filter (#1088, BDMS-1524) and created-at / first-visit
  date filters (#1064, BDMS-1523). Pagination compatibility with the FastAPI
  upgrade (#1022, BDMS-1526).
- Lexicon: two new organizations, "Anthony Water & Sanitation District" and
  "Bramasole Farm" (#1057).

CI and docs only (no runtime effect): rate-limiting options (#1078,
BDMS-1610), ingestion guides (#1086, #1087), ADR6 and permission-grant
vocabulary docs, Dagster+ runner pinning (#1045, #1065), dependency bumps.

### UI changes (`staging` vs `production`: 118 files)

- The wells list column **"Completed" is renamed "Drill Date"** (#433,
  BDMS-1530), in the list and in the map CSV export.
- In **Settings → internal collections**, the CSV button is disabled for the
  water chemistry and water levels collections, which cannot export (#432,
  BDMS-1536), and for `manual_waterlevels` (#440).
- **Projects, contacts and wells list roll-up** (#427, BDMS-1515): projects
  move from `/ocotillo/well/projects` to **`/ocotillo/projects`** (old
  bookmarks break), with create and edit (create is admin-only, edit is
  editor), and the contacts and wells lists are reworked.
- **Census address search** (#438, BDMS-1648): digit-leading searches also ask
  the API's `/geocode/address`. If that call fails or times out (1.5 s), the
  search falls back to the existing Photon results, so the UI still works
  against API `v1.5.0`.
- **"Water Quality Report" is renamed "Water Monitoring Report"** (#442,
  BDMS-1641).
- A render-diff test harness for field compilation notes (#437, BDMS-1633a).
  Tests only.
- Field compilation notes PDF split into modules (#441, BDMS-1633b), merged
  2026-12-15 during the freeze. A refactor with no intended output change; the
  #437 render-diff fixtures cover it. Generate one field compilation notes PDF
  in 3.5 and 8.1.

This is a much bigger UI release than the 12-14 draft of this runbook
described. The API side is still the risky one.

### What this release does *not* have

- **No new secrets and no new environment variables** in either repo.
  `.env.example` changed only in comments and local-development defaults.
- **No Authentik group changes.** `permission_grant` is a table only; no route
  is gated on it yet.
- **No API route was removed** that either UI version calls. One was added,
  `/geocode/address`, and the new UI degrades to Photon-only address search
  without it. So the production UI (`1.4.1`) works against API `v1.6.0`, and
  the new UI works against `v1.5.0`.
- **No new `oco` commands are needed** beyond `oco initialize-lexicon` and the
  data-migration dry run (sections 5 and 6).
- **Smoke test grew** (#1100): `scripts/smoke_test.py` now runs **17 checks**,
  11 of them anonymous (the deploy's smoke step runs those 11).

### What this release *does* have that needs care

1. **Eleven Alembic revisions, run by the deploy in one transaction.** They are,
   in order: `cab78adfe059` (tritium) → `c89d6680bff6` (permission_grant) →
   `7480e4ee69dc` (stratigraphic_interval rename) → `73d27e78571a`
   (release_level) → `7ae4753c9b3e` (manual water-level views) →
   `469c72f7c334` (chemistry view `name`) → `21069ed8c72c` (GiST indexes) →
   `04d4b3a71a68` (water chemistry views rebuilt) → `a7ee91cd499a` (manual
   water-level unit symbol and label) → `1c2af6c27829` (chemistry lookup
   indexes) → `b1c2d3e4f5a6` (`review_state`, which rewrites every
   `transducer_observation` row: about 2.5 minutes on production's 4.4 M
   rows, on top of `release_level`'s 3). `04d4b3a71a68` and `a7ee91cd499a` ran green on staging in the
   `CD (Staging)` run for #1085 (`df14ffd`); `1c2af6c27829` runs in the
   `CD (Staging)` run for #1104. Its plain `CREATE INDEX` statements hold a
   lock that blocks writes to the four chemistry tables and
   `location_thing_association` until the whole transaction commits; reads
   are not blocked by it.
   `alembic/env.py` wraps the whole run in a single `begin_transaction()`. So:
   - **If any revision fails, all of them roll back.** Production stays on the
     old schema and the old code keeps serving. This is the good case.
   - **While the step runs, it holds exclusive locks** on every table it alters,
     including `observation`, `thing`, `location` and `transducer_observation`,
     until it commits. Requests touching those tables wait. On staging the
     `release_level` revision alone took about **3 minutes** (CD_staging run
     for #1052, 2026-11-23); the others took seconds. Expect the API to stall,
     and some requests to time out, for **3 to 10 minutes**. That is why the
     status page entry in 2.5 says so.
2. **The `release_level` revision refuses to run on unexpected data.** It maps
   `public`, `private`, `draft` and `provisional` and raises on any other
   `release_status`, including `NULL`. Staging passed; production has never been
   checked. Run the pre-check in 2.4.
3. **Rollback is no longer a traffic switch.** After the migration step, `v1.5.0`
   code queries a table that no longer exists. Section 9 has the real procedure.
4. **One data migration to apply by hand** (section 6):
   `20261105_0001_backfill_stratigraphic_intervals`. The other new one,
   `20261110_0001_backfill_imported_water_level_release_status`, **was already
   applied to production** by the Data Migrations run of 2026-11-16
   ([run 43979027365](https://github.com/DataIntegrationGroup/OcotilloAPI/actions/runs/43979027365),
   1,128 readings changed). Do not apply it again.
5. **`oco initialize-lexicon` must run against production** after the deploy
   (section 5), to add the two new organizations, one new groundwater-level
   reason, and the `edr_water_chemistry_qualifiers` category with its three
   terms. The Alembic revisions seed their own terms; these are only in
   `core/lexicon.json`. Until it runs, the EDR `water_chemistry` qualifier
   parameter publishes with no categories and logs a warning.
6. **The public EDR collection is renamed.** `/ogcapi/collections/waterlevels`
   becomes `/ogcapi/collections/manual_waterlevels`, and transducer readings are
   no longer in it. Together with the 1,000-feature cap, this can break external
   scripts. Say so in the release notes (section 11).
7. **The Dagster+ prod code location redeploys on the promotion merge**, before
   the Alembic step runs. See 4.2.
8. **Fixed UI gap: the CSV button for `manual_waterlevels`.** UI #432 disables
   CSV for collection ids `water_chemistry` and `waterlevels`. The API now names
   that collection `manual_waterlevels`, so on the internal-collections panel its
   CSV button is enabled and fails the same way BDMS-1536 reported.
   [OcotilloUI#440](https://github.com/DataIntegrationGroup/OcotilloUI/pull/440)
   fixes it and merged on 2026-12-15, so this gap is closed.

### External consumers

- `/ogcapi/collections/waterlevels` (public and internal) → **`manual_waterlevels`**.
  The old id returns `404`.
- Public `/ogcapi/.../items?limit=` above 1,000 → `400`. Clients must page.
- EDR `water_chemistry`: same id, new shape. The time axis is
  `collection_date` (date, not datetime), parameters carry unit symbol and
  label, and qualifiers are a separate parameter. See
  `docs/ogc-waterchemistry-data-contract.md`.
- NGWMN lithology (`NGWMN_Lithology`) gains about three times as many intervals
  after the data migration (staging: 993 → 4,265 legacy rows covered) and now
  reports lithology per interval.

---

## 1. Roles

Fill these in before release day.

| Role | Who | What they do |
|---|---|---|
| Release driver | `<you>` | Runs every step in this document and posts each step in the release channel |
| Deployer (approver) | `<senior engineer>` | Approves the production API deploy in GitHub (4.6). Must be a required reviewer on the `production` environment. |
| Database owner | `<senior engineer>` | Runs the pre-check (2.4), takes the backup (4.1), runs `initialize-lexicon` (5) and the dry run (6.1). Needs Cloud SQL credentials for production. |
| Rollback decider | `<lead>` | Makes the call to roll back (section 9). The release driver never rolls back alone. |

Release channel: `<#channel>`. Post a one-line message at the start and end of
every numbered section.

---

## 2. The day before

### 2.1 Check your access

The Database owner does the one-time setup in 2.8 first; 2.4 depends on it.

- [ ] **GitHub**: you can merge PRs into `staging` and `production` in both
      `DataIntegrationGroup/OcotilloUI` and `DataIntegrationGroup/OcotilloAPI`.
- [ ] **GitHub Actions**: you can run workflows manually in OcotilloAPI (the
      Data Migrations workflow).
- [ ] **gcloud**: you can list App Engine versions:

      ```bash
      gcloud auth login
      gcloud app versions list --service=ocotillo-api --project=waterdatainitiative-271000
      gcloud app versions list --service=ocotillo     --project=waterdatainitiative-271000
      ```

- [ ] **Database owner**: has done the one-time setup in 2.8 and
      `uv run oco db-info` prints `Database: ocotillo`.

### 2.2 Write down what is serving now (your rollback targets)

```bash
gcloud app versions list --service=ocotillo-api --project=waterdatainitiative-271000 \
  --sort-by=~version.createTime --limit=5
gcloud app versions list --service=ocotillo --project=waterdatainitiative-271000 \
  --sort-by=~version.createTime --limit=5
```

The row with `TRAFFIC_SPLIT` = `1.00` is serving. Record it:

- API serving version: `______`
- UI serving version: `______`

Both deploy workflows delete old versions. If the version you recorded is the
oldest in its list, tell the Deployer before release day.

### 2.3 Check the data-migration status on production

OcotilloAPI → **Actions** → **Data Migrations** → **Run workflow**, with
**Use workflow from** = `production`, **environment** = `production`,
**action** = `status`.

> The workflow lists only the migrations present on the branch you pick. On
> `production` today that list ends at `20261002_0001_…`. The two November ids
> appear once the promotion lands, so 6.2 repeats this check from the new
> `production`.

Expect every listed id to be **applied**, ending with:

```
20261001_0001_backfill_well_inventory_thing_release_status: applied
20261002_0001_correct_olwc_well_depth_and_mp_height: applied
```

If anything is **pending**, stop and tell the Database owner.

### 2.4 Pre-check production for the `release_level` revision (Database owner)

This is read-only. It finds any row the `release_level` migration would refuse,
which would fail the deploy at step 4.7, and prints the sizes of the two
biggest tables so you can judge the lock window in section 0.

From the production shell set up in 2.8, at the repository root:

```bash
uv run python - <<'PY'
from sqlalchemy import text
from db.engine import session_ctx

# Every table 73d27e78571a adds release_level to, by its name on production
# today (stratigraphic_interval is still thing_geologic_formation_association).
TABLES = [
    "address", "analysis_method", "aquifer_system", "aquifer_type", "asset",
    "contact", "data_provenance", "deployment", "email", "field_activity",
    "field_event", "field_event_participant", "geologic_formation", "group",
    "location", "measuring_point_history", "monitoring_frequency_history",
    "notes", "observation", "parameter", "permission_history", "phone",
    "regulatory_limit", "sample", "sensor", "status_history",
    "thing_geologic_formation_association", "thing",
    "thing_aquifer_association", "thing_id_link", "transducer_observation",
    "transducer_observation_block", "well_casing_material", "well_purpose",
    "well_screen",
]
with session_ctx() as s:
    print("database:", s.execute(text("SELECT current_database()")).scalar())
    bad = 0
    for t in TABLES:
        for status, n in s.execute(text(
            f'SELECT release_status, count(*) FROM "{t}" '
            "WHERE release_status IS NULL OR release_status NOT IN "
            "('public', 'private', 'draft', 'provisional') GROUP BY 1"
        )).all():
            print(f"BLOCKER {t}: release_status={status!r} rows={n}")
            bad += 1
    for name, rows in s.execute(text(
        "SELECT relname, n_live_tup FROM pg_stat_user_tables "
        "WHERE relname IN ('observation', 'transducer_observation') ORDER BY 1"
    )).all():
        print(f"size {name}: {rows}")
    print("OK: no blockers" if bad == 0 else f"{bad} blocker(s): no-go")
PY
```

**Expected: `database: ocotillo` and `OK: no blockers`.** Any `BLOCKER` line
is a no-go for the release as planned. Post it in the channel; the fix is a
decision (correct the rows, or extend the migration), not something to do on
release day.

Run it again with the staging settings (`CLOUD_SQL_DATABASE=ocotillo-staging`)
to get staging's table sizes. If production is much larger than staging, widen
the maintenance window in 2.5.

### 2.4b Pre-check production for the `review_state` revision (Database owner)

Read-only. Revision `b1c2d3e4f5a6` raises, and the whole Alembic step rolls
back, if it finds a `transducer_observation.data_maturity` other than
`approved`, `provisional` or `NULL`; a `transducer_observation_block.review_status`
other than `approved` or `not reviewed` (`NULL` included); or an
`observation.release_status` outside `provisional`, `published`, `final`,
`draft`, `public` and `private` (`NULL` included). From the production shell in
2.8, at the repository root:

```bash
bash release_scripts/review-state-precheck.sh
```

The script is not in the repository (`release_scripts/` is gitignored); ask the
release driver for it, or run the three `SELECT … GROUP BY` queries above by
hand. **Expected: `OK: no blockers` for `ocotillo`.** Any `BLOCKER` line is a
no-go, handled like a 2.4 blocker.

### 2.5 Announce the freeze and the maintenance

**1. Release channel.** "Merge freeze on `staging` in OcotilloUI and
OcotilloAPI from `<time>` until Release 1.5 is done." Open PRs that are **not**
in this release and must wait include API #1091. (API #1089
and UI #427, #437 and #438 were on this list in the first draft; they merged on
2026-12-14 and are now in the release. API #1090 and UI #441 merged on
2026-12-15 during the freeze and were kept.)

**2. Imports.** Ask whoever runs the well-inventory and water-level CSV imports
not to import into production between the promotion (4.2) and the end of
section 6.

**3. Status page, <https://ocotillo.openstatus.dev>.** Create a
**maintenance** in the OpenStatus dashboard (<https://app.openstatus.dev>):

- **Title:** `Ocotillo release 1.5`
- **Start / end:** the agreed window. Allow at least 3 hours.
- **Affected:** the OcotilloAPI production monitor (and the UI, if listed)
- **Message:**

  > We are releasing an update to Ocotillo (web app v1.5.0, API v1.6.0) during
  > this window. Expect the API to be slow or briefly unavailable for up to 10
  > minutes while the database is upgraded, and please hold HydroSync publishing
  > and data imports until the window ends. Note for OGC API users: the
  > `waterlevels` EDR collection becomes `manual_waterlevels`, and public
  > feature pages are limited to 1,000 items.

Post it at least one working day ahead, then check it shows on the public page.

### 2.6 Set up the staging smoke test

Unchanged from the last release. Follow
[2.6 in the 1.4 runbook](release-runbook-ui-v1.4.0-api-v1.5.0.md#26-set-up-the-staging-smoke-test):
confirm you are in `OGC.Internal`, install `uv`, mint a staging API key named
`release-1.5-smoke-<your name>`, practise copying an Authentik token, and dry
run 3.3 today. It must end `17 passed, 0 failed, 0 skipped`.

### 2.7 Check the Dagster+ schedule (Database owner or ingestion owner)

In Dagster+ **prod**, open the `ocotillo-automated-ingestion` code location
and check that `san_acacia_weekly_schedule` (Mondays 05:00) is **stopped**, or
that the release does not span its next tick. Its default is stopped. See 4.2
for why.

### 2.8 Set up a production shell (Database owner, one time)

Sections 2.4, 5, 6.1 and 9 run `oco`, `alembic` and Python against the
production database from your machine. They connect the way the deploy does,
through the Cloud SQL Python Connector, so no proxy or IP allowlist is needed.

1. Clone and install, with every dependency group (`oco`'s data-migration
   commands need the `cli` group):

   ```bash
   git clone https://github.com/DataIntegrationGroup/OcotilloAPI.git
   cd OcotilloAPI
   uv sync --locked --all-extras --dev --group cli --group ingestion
   ```

2. Give the connector your Google identity:

   ```bash
   gcloud auth application-default login
   ```

3. Set the connection in your shell, **not** in `.env`. Exported variables win
   over `.env` (`load_dotenv` does not override them), so your local
   development settings stay untouched and closing the shell disconnects you.
   Ask the Deployer for the instance connection name (`project:region:instance`;
   it is the `CLOUD_SQL_INSTANCE_NAME` secret of the `production` environment).

   ```bash
   export DB_DRIVER=cloudsql
   export CLOUD_SQL_INSTANCE_NAME='<project:region:instance>'
   export CLOUD_SQL_DATABASE=ocotillo
   export CLOUD_SQL_USER='<your IAM database user>'
   export CLOUD_SQL_IAM_AUTH=true
   ```

4. Check where you are connected. Do this at the start of every session in
   this runbook:

   ```bash
   uv run oco db-info
   ```

   It must print `Database: ocotillo`. If it prints `ocotillo-staging` or a
   local database, stop.

5. Check your database user can do what the runbook asks of it. Section 5 and
   the dry run only insert and read, but the rollback in section 9 runs
   `alembic downgrade`, which needs to own the tables. If the second line
   below prints `False`, the downgrade has to run as the deploy's database
   user instead; agree with the Deployer **now** how that would be done.

   ```bash
   uv run python - <<'PY'
   from sqlalchemy import text
   from db.engine import session_ctx
   with session_ctx() as s:
       print(s.execute(text("SELECT current_user")).scalar())
       print(s.execute(text(
           "SELECT pg_has_role(current_user, tableowner, 'MEMBER') "
           "FROM pg_tables WHERE tablename = 'thing'"
       )).scalar())
   PY
   ```

### 2.9 Check the third-party services the UI calls

Added after Release 1.5 ([BDMS-1679](https://nmbgmr.atlassian.net/browse/BDMS-1679)):
OSE renamed its ArcGIS Points of Diversion service, the old URL started
answering HTTP 200 with an `error` body, and the well page's OSE POD card broke.
No smoke test, Cypress run or click-through caught it, because none of them
call anything outside our own API.

From an OcotilloUI checkout of `staging` (needs OcotilloUI#445 or later):

```bash
git fetch origin && git checkout --detach origin/staging
npm run check:external-services
```

Every **critical** line must read `PASS`. It checks the OSE POD layer, USGS
water data (OGC API), USGS elevation, the National Map basemaps, OpenFreeMap
styles and glyphs, and the ST2 FROST server. `WARN` lines (outbound links,
keyed APIs) are worth a look but don't block. A `FAIL` means a page is broken
for users right now, release or not: open a ticket, and if the fix is a URL
change, most of these URLs can be overridden through a `VITE_*` variable
without a code change.

Run it again in 8.1.

---

## 3. Release day: verify staging

### 3.1 Merge the UI version bump

> **Already done:** #439 merged on 2026-12-15 (UI `staging` `8554bdf`;
> `package.json` reads `1.5.0`). Skip to 3.2.

1. Open [OcotilloUI#439](https://github.com/DataIntegrationGroup/OcotilloUI/pull/439)
   (`chore(release): bump version to 1.5.0`, labelled `skip-bdms-check`).
2. The diff must show **only** `package.json` and `package-lock.json`,
   `1.4.1` → `1.5.0`. If you see anything else, stop.
3. Wait for Lint, Vitest, Cypress, PR Build Test and PR Title to pass. Get one
   approval and merge it.
4. Watch `CD deploy staging to GAE` for the merge commit until it is green.

### 3.2 Confirm CI is green on both `staging` branches

- <https://github.com/DataIntegrationGroup/OcotilloUI/commits/staging>: top
  commit is the merge of 3.1, green.
- <https://github.com/DataIntegrationGroup/OcotilloAPI/commits/staging>: top
  commit green, and its `CD_staging` run green, including **Smoke test the
  deployed service**.

If either is red, stop.

### 3.3 Smoke test the staging API

Same as the last release
([3.3](release-runbook-ui-v1.4.0-api-v1.5.0.md#33-smoke-test-the-staging-api)):

```bash
cd OcotilloAPI
git fetch origin && git checkout --detach origin/staging
uv sync --locked
read -s -p "Staging API key: " SMOKE_API_KEY && export SMOKE_API_KEY && echo
read -s -p "Authentik token: " SMOKE_TOKEN && export SMOKE_TOKEN && echo
uv run python -m scripts.smoke_test \
  --base-url https://ocotillo-api-staging.newmexicowaterdata.org \
  --env-file /dev/null \
  --strict
unset SMOKE_API_KEY SMOKE_TOKEN
```

Expect `17 passed, 0 failed, 0 skipped`. The table "Reading the result" in the
1.4 runbook still applies.

### 3.4 Check the new API features on staging

```bash
B=https://ocotillo-api-staging.newmexicowaterdata.org
# manual_waterlevels is listed; waterlevels is not
curl -s "$B/ogcapi/collections?f=json" | jq -r '.collections[].id' | grep -E 'waterlevels$'
# a page over the cap is refused
curl -s -o /dev/null -w '%{http_code}\n' "$B/ogcapi/collections/actively_monitored_wells/items?limit=1001"
```

Expect `manual_waterlevels` alone from the first command and `400` from the
second.

### 3.5 Click through the staging UI

Open <https://ocotillo-staging.newmexicowaterdata.org> in a private window:

- [ ] The side-navigation footer reads **v1.5.0**
- [ ] Sign-in works and lands on the dashboard
- [ ] Wells list shows a **Drill Date** column (no "Completed"); sort and
      filter by site name work
- [ ] A well detail page loads with its map
- [ ] Well **AR-0102** (`/ocotillo/well/show/1443`): the **OSE POD
      Information** card shows POD details for `SJ-03683`, not "Error fetching
      OSE POD info." (BDMS-1679)
- [ ] A well with a USGS site number: the **USGS** card shows site details
- [ ] Side navigation **Projects** opens `/ocotillo/projects`, and a project
      detail page loads
- [ ] Contacts list loads and filters
- [ ] Address search with a street address (e.g. `1801 Mountain Rd NW
      Albuquerque`) returns a Census match
- [ ] HydroSync opens
- [ ] **Collections** (`/ocotillo/collections`, not Settings), internal
      collections: CSV is disabled for water chemistry and
      `manual_waterlevels` (#440)
- [ ] A Water Monitoring Report (formerly Water Quality Report) generates
- [ ] A field compilation notes PDF generates and looks as before (#441)

Do not publish HydroSync data on staging just to test it.

---

## 4. Ship the API (`v1.6.0`)

The API ships first. The UI change does not depend on it, but every hard step
in this release is on the API side, and you want the UI to stay put while you
watch it.

### 4.1 Take the backup (Database owner)

```bash
gcloud sql backups create --instance=dataservices \
  --project=waterdatainitiative-271000 \
  --description="pre-release-1.5 (API v1.6.0)"
```

Record the backup id: `______`. This is the last-resort rollback for both the
schema and the data migration.

### 4.2 Open and merge the promotion PR

1. <https://github.com/DataIntegrationGroup/OcotilloAPI/compare/production...staging>
   → **Create pull request**.
2. Title exactly: `chore: merge staging into production`.
3. Body: "Release 1.5: promotes staging to production. release-please will cut
   v1.6.0. Runbook: `docs/release-runbook-ui-v1.5.0-api-v1.6.0.md`."
4. **Files changed** should include:
   - **eleven** new files under `alembic/versions/` (`cab78adfe059`,
     `c89d6680bff6`, `7480e4ee69dc`, `73d27e78571a`, `7ae4753c9b3e`,
     `469c72f7c334`, `21069ed8c72c`, `04d4b3a71a68`, `a7ee91cd499a`,
     `1c2af6c27829`, `b1c2d3e4f5a6`)
   - **two** new files under `data_migrations/migrations/` (`20261105_0001_…`,
     `20261110_0001_…`)
   - `db/thing_geologic_formation_association.py` and `db/permission.py`
     deleted

   Any other new Alembic revision means something merged after this runbook
   was written. Stop.
5. Wait for green checks, get one approval, then merge with **Create a merge
   commit**. Never squash a promotion.

**What fires on this merge.** Besides release-please, the push to `production`
starts **CD (Dagster+ prod)**, because `db/`, `pyproject.toml` and `uv.lock`
changed. That code location now runs the new ORM models against a database
that is still on the old schema until 4.7. Its only schedule is weekly and
stopped by default (2.7), so nothing should run in that window. Do not
trigger Dagster jobs by hand until section 4 is done. The release-please run
in 4.4 changes `pyproject.toml` and `uv.lock` again, so expect a second
Dagster+ deploy then too.

### 4.3 Watch the Dagster+ deploy

OcotilloAPI → **Actions** → **CD (Dagster+ prod)**. It should go green. This
is the first production run since the runners were pinned to
`ubuntu-24.04` (#1045). A failure here does not block the API release; post it
and carry on.

### 4.4 Watch release-please open and merge the Release PR

As in the last release
([4.3](release-runbook-ui-v1.4.0-api-v1.5.0.md#43-watch-release-please-open-and-merge-the-release-pr)):

1. Run 1 opens `chore(production): release 1.6.0` and squash-merges it. Check
   the title says **1.6.0**, `CHANGELOG.md` gains a `1.6.0` section, and
   `pyproject.toml` and `.release-please-manifest.json` say `1.6.0`.
2. Run 2 creates the tag `v1.6.0` and a GitHub Release, then starts
   `deploy-production` and `forward-merge`.

If the step warns `FORWARD_MERGE_TOKEN is not set`, merge the Release PR by
hand, and then a **different** Deployer must approve 4.6. If no Release PR
appears within about 5 minutes, stop. Never create the tag by hand.

**What actually happened in Release 1.5:** the "Merge the Release PR" step
failed with `the base branch policy prohibits the merge`. The `production`
ruleset requires one approving review, and the workflow's `gh pr merge` can't
supply it. The Release PR is authored by `github-actions[bot]`, so a Deployer
can approve it themselves: approve, then **Squash and merge** by hand. Run 2
(tag, deploy, back-merge) then starts normally. Jake also turned off
`prevent_self_review` on the API `production` environment on 2026-12-16, so
the person who merges the Release PR can approve 4.6.

### 4.5 Check the tag

<https://github.com/DataIntegrationGroup/OcotilloAPI/releases>: `v1.6.0` is
the latest release. Post the link.

### 4.6 Approve the deploy (Deployer)

`deploy-production` waits for review. The Deployer opens the run → **Review
deployments** → `production` → **Approve and deploy**.

**Before approving**, say "API stall starts now" in the channel. The next step
takes the locks described in section 0.

### 4.7 Watch the deploy steps

| Step | What it does | If it fails |
|---|---|---|
| Validate release tag | checks the tag looks like `v1.6.0` | stop, ask |
| Run Alembic migrations (`alembic upgrade head`) | **The eleven revisions, in one transaction.** Expect 3 to 10 minutes. The API may stall meanwhile. | Everything rolled back; `v1.5.0` still serving on the old schema. **Stop and post the log.** Do not re-run. A `release_status value(s) not handled` error means 2.4 was skipped or data changed since; a `data_maturity` / `review_status` / `release_status value(s) not handled by this migration` error means the same for 2.4b. |
| Report pending data migrations | warns, never fails | Expect a warning naming `20261105_0001_backfill_stratigraphic_intervals`. That is correct. |
| Render App Engine configs | | stop, ask |
| Deploy to Google Cloud | `gcloud app deploy` | **Now the bad window:** schema is new, `v1.5.0` code still serves and its stratigraphy queries fail. Go to section 9 immediately. |
| Clean up oldest versions | deletes one non-serving version | not blocking; tell the Deployer |
| Smoke test the deployed service | waits up to 180 s, then checks `/health`, `/docs`, public collections, that `/ogcapi-internal` refuses anonymous callers, and that `/health` reports **1.6.0** | new version is serving; go to section 9 |

When the Alembic step goes green, say "API stall over" in the channel.

### 4.8 Check production yourself

```bash
B=https://ocotillo-api.newmexicowaterdata.org
curl -s "$B/health"
curl -s "$B/ogcapi/collections?f=json" | jq -r '.collections[].id' | grep -E 'waterlevels$'
gcloud app versions list --service=ocotillo-api --project=waterdatainitiative-271000 \
  --sort-by=~version.createTime --limit=3
```

Expect `1.6.0` and a healthy database, `manual_waterlevels` alone, and the
newest version at `TRAFFIC_SPLIT` `1.00`. Open `$B/docs` and check it says
`1.6.0`.

Post "4 done, API v1.6.0 live".

### 4.9 API back-merge (`production → staging`)

Merge the automatic `chore: merge … into staging` PR once CI is green, with
**Create a merge commit**. If CI never starts, close and reopen it once.
Conflicts are acceptable only in `CHANGELOG.md`, `pyproject.toml`,
`.release-please-manifest.json` and `uv.lock`. This can run in parallel with
sections 5 and 6. Don't leave it open overnight.

---

## 5. Seed the lexicon: `oco initialize-lexicon` (Database owner)

`core/lexicon.json` gained one category and six terms that no Alembic
revision inserts:

| Term | Category |
|---|---|
| Anthony Water & Sanitation District | organization |
| Bramasole Farm | organization |
| Reported unit is not a length unit | groundwater_level_reason |
| Greater than the reported value | edr_water_chemistry_qualifiers (new) |
| Non-detect, below the detection limit | edr_water_chemistry_qualifiers (new) |
| Not analyzed on this date | edr_water_chemistry_qualifiers (new) |

The API validates request bodies against `lexicon.json` but the database
enforces foreign keys against `lexicon_term`. Until this runs, a contact or
import naming either organization passes validation and then fails on insert.

In the production shell from 2.8, switch the checkout to the release tag
first, so the seed reads the released `lexicon.json`:

```bash
git fetch --tags && git checkout --detach v1.6.0
uv sync --locked --all-extras --dev --group cli --group ingestion
uv run oco db-info              # must print Database: ocotillo
uv run oco initialize-lexicon
```

It takes under a second and prints nothing on success. It only inserts:
missing categories, missing terms, missing term-category links, and a category
description where the current one is `NULL`. It never changes a term's
definition and never deletes anything, so re-running it is harmless.

Verify:

```bash
uv run python - <<'PY'
from sqlalchemy import text
from db.engine import session_ctx
with session_ctx() as s:
    print(s.execute(text(
        "SELECT term FROM lexicon_term WHERE term IN ("
        "'Anthony Water & Sanitation District', 'Bramasole Farm', "
        "'Reported unit is not a length unit', "
        "'Greater than the reported value', "
        "'Non-detect, below the detection limit', "
        "'Not analyzed on this date')"
    )).scalars().all())
PY
```

Expect all six terms in the list.

---

## 6. API data migration (manual)

One data migration ships in this release. It needs the `stratigraphic_interval`
columns that revision `7480e4ee69dc` added, so it can only run after 4.7.

| Id | What it changes | How big |
|---|---|---|
| `20261105_0001_backfill_stratigraphic_intervals` | Walks `NMA_Stratigraphy`. Fills lithology, modifier, contributing unit and source on the existing intervals it matches ("adopted"), inserts the intervals the February transfer missed, and adds `StratNotes` as notes. Never overwrites a value already present. Re-running is a no-op. | On staging: 993 adopted, 3,272 inserted (335 without a formation). Took about 5 minutes. |

`20261110_0001_backfill_imported_water_level_release_status` is already applied
on production (section 0, item 4). If 6.2 shows it as **pending**, stop: that
contradicts the run log, and it must not run again without the Database owner.

### 6.1 Dry run (Database owner)

```bash
# same production shell and v1.6.0 checkout as section 5
uv run oco db-info              # Database: ocotillo
uv run oco data-migrations run 20261105_0001_backfill_stratigraphic_intervals --dry-run
```

It writes a change report CSV under `reports/`. Compare the adopted / inserted
/ skipped counts with the staging numbers above, read the lists of unknown
formation codes and lithology codes, and post "go" or "no go" in the channel.
**Do not start 6.3 without a "go".**

### 6.2 Status

Data Migrations workflow, **Use workflow from** = `production`,
**environment** = `production`, **action** = `status`. Expect:

- `20261105_0001_backfill_stratigraphic_intervals`: **pending**
- `20261110_0001_backfill_imported_water_level_release_status`: **applied**
- everything else: **applied**

### 6.3 Run it

Data Migrations workflow:

- Use workflow from: `production`
- environment: `production`
- action: **`run`**
- migration_id: `20261105_0001_backfill_stratigraphic_intervals`
- include_repeatable: unchecked
- force: **unchecked**

Never use `run-all`. Copy the whole "Apply migrations" step log into the
release ticket. The CSV report is thrown away with the runner. If the run
fails, do not re-run it; post the log and stop.

### 6.4 Verify

1. `status` again: the id is now **applied**.
2. Check that `NGWMN_Lithology` grew. Run this **before 6.3** too, so you
   have the "before" numbers:

   ```bash
   uv run python - <<'PY'
   from sqlalchemy import text
   from db.engine import session_ctx
   with session_ctx() as s:
       print(s.execute(text(
           'SELECT count(*), count("Lithology"), '
           'count(DISTINCT "PointID") FROM "NGWMN_Lithology"'
       )).one())
   PY
   ```

   All three numbers should rise from zero. Before the run they are
   `(0, 0, 0)`: since `7480e4ee69dc` the view reads only
   `stratigraphic_interval.lithology`, which is NULL until this backfill.
   Don't compare them with the 4,265 intervals the migration touches: the view
   only has intervals with a lithology on `public` wells. Production went to
   `(416, 416, 324)`.

Post "6 done". Imports can resume (2.5, point 2).

---

## 7. Ship the UI (`v1.5.0`)

Start only after section 4 is done and the API is healthy.

> **Merging the UI promotion PR deploys to production.** Be sure before you
> click merge.

### 7.1 Open and merge the promotion PR

1. <https://github.com/DataIntegrationGroup/OcotilloUI/compare/production...staging>
   → **Create pull request**.
2. Title: `Release v1.5.0: promote staging to production`, label
   **`skip-bdms-check`**.
3. Body: "Release 1.5: promotes staging (v1.5.0) to production. API v1.6.0 is
   already live. Runbook: OcotilloAPI
   `docs/release-runbook-ui-v1.5.0-api-v1.6.0.md`."
4. **Files changed**: `package.json` shows `"version": "1.5.0"` (if it says
   `1.4.1`, go back to 3.1). Expect about 118 files (count at UI `staging`
   `a3f4333`, which includes 3.1 and #441). Most of them are #427, #437, #438
   and #441.
5. Green checks, one approval, then merge with **Create a merge commit**.

### 7.2 Watch the deploy

OcotilloUI → **Actions** → **CD deploy production to GAE**. If it waits for
review, a Deployer approves it. If **install & build** fails, nothing shipped.
If **deploy** fails, check which version serves (2.2) before anything else.

---

## 8. Verify production

### 8.1 UI checks

<https://ocotillo.newmexicowaterdata.org> in a private window:

- [ ] Footer reads **v1.5.0**. There is **no** environment badge: the banner
      is hidden on production by design (BDMS-587)
- [ ] Sign-in works
- [ ] Wells list shows **Drill Date**; filter by site name works
- [ ] A well detail page loads with its map
- [ ] Well AR-0102: the OSE POD card shows details for `SJ-03683`; a well
      with a USGS site number shows its USGS card
- [ ] `npm run check:external-services` (2.9) passes against production's
      services
- [ ] Projects opens at `/ocotillo/projects`
- [ ] Address search with a street address returns a Census match
- [ ] HydroSync opens
- [ ] A Water Monitoring Report generates with drinking water standards
- [ ] A field compilation notes PDF generates
- [ ] Collections (`/ocotillo/collections`) → internal collections loads,
      `manual_waterlevels` is listed
- [ ] No red errors in the browser console on these pages. Known and
      pre-existing: two `gl-draw-lines … line-dasharray` errors on
      `/ocotillo/map` (BDMS-1677)
- [ ] If maps fail right after the UI deploy, hard-refresh after 10 minutes
      before calling it a failure: a 500 served during the version switch is
      cached for 10 minutes (BDMS-1678)

### 8.2 Production smoke test with credentials (optional)

The deploy's smoke test ran anonymously (11 checks). If you have a
**production** API key and are in `OGC.Internal`, run 3.3 against
`https://ocotillo-api.newmexicowaterdata.org` with production credentials.

### 8.3 Watch for 30 minutes

- the release and support channels
- App Engine logs for `ocotillo-api` (5xx)
- Sentry for new issues on the new release, especially anything naming
  `thing_geologic_formation_association`, `release_level` or `lexicon_term`
  foreign keys

Post "Release 1.5 done: UI v1.5.0, API v1.6.0", then close the maintenance
on the status page with "Release 1.5 is complete. Refresh Ocotillo to get the
new version."

---

## 9. Rollback

**The rollback decider makes the call.** Report what broke, when, and at which
step.

### Roll back the UI (fast, safe)

```bash
gcloud app services set-traffic ocotillo \
  --splits=<UI_PREVIOUS_VERSION>=1 \
  --project=waterdatainitiative-271000
```

No data changes, and UI `1.4.1` works against API `v1.6.0`. Fix forward with a
hotfix before merging anything else to UI `production`.

### Roll back the API: which case are you in?

**Case A: the Alembic step failed.** Nothing to roll back. The transaction
rolled back every revision, `v1.5.0` is still serving on the old schema.
Post the log; the release is paused, not broken.

**Case B: the schema is migrated, and the problem is in `v1.6.0` code.**
**Prefer a hotfix** (section 10). A traffic switch to `v1.5.0` alone does
**not** work: that code queries `thing_geologic_formation_association`, which
no longer exists, and every well whose stratigraphy is loaded will error.

If the decider still wants `v1.5.0` back, the Database owner downgrades the
schema first, from a `v1.6.0` checkout (the downgrade scripts exist only
there), and the release driver switches traffic straight after:

```bash
# Database owner, production shell from 2.8, v1.6.0 checkout,
# as a user that owns the tables (2.8 step 5)
uv run oco db-info                       # Database: ocotillo
uv run alembic current                   # b1c2d3e4f5a6 (head)
uv run alembic downgrade a3b4c5d6e7f8
uv run alembic current                   # a3b4c5d6e7f8
```

```bash
# release driver, immediately after
gcloud app services set-traffic ocotillo-api \
  --splits=<API_PREVIOUS_VERSION>=1 \
  --project=waterdatainitiative-271000
```

What the downgrade costs:

- `release_level` columns are dropped. They are derived from `release_status`,
  so re-upgrading rebuilds them.
- `review_state` columns are dropped. They are derived too, but any
  `review_state` edited by hand after the release is lost.
- `permission_grant` is dropped (nothing writes to it yet).
- `stratigraphic_interval` is renamed back and **loses** the lithology,
  modifier, contributing unit, source and `nma_pk_stratigraphy` columns. If
  section 6 already ran, the inserted intervals remain as formation-and-depth
  rows, and the data migration stays recorded as applied. Re-applying it later
  needs `force`, which is the Database owner's call.
- `ogc_water_chemistry` and `ogc_internal_water_chemistry` become
  materialized views again, as `v1.5.0` expects. Check they have rows, and
  refresh them if not.
- The lexicon terms from section 5 stay. They are harmless to `v1.5.0`.

**Case C: data is wrong.** Restoring the 4.1 backup is the last resort and the
Database owner's decision alone. It loses every write since the backup.

If you roll back the API, the UI can stay on `v1.5.0`. Its only API-dependent
change, Census address search, falls back to Photon without `/geocode/address`.

---

## 10. If a fix is needed after release

- **API:** run `hotfix-start` with `base_tag = v1.6.0` → `hotfix/v1.6.1` → a
  `fix:` PR into it. A hotfix that needs a schema change must add a **new**
  Alembic revision; never edit the eleven above. Then merge the forward-merge PR
  into `production` and run `forward-merge` by hand with
  `source_branch = production`. Details: [`release-flow.md`](release-flow.md) →
  "Hotfix".
- **UI:** branch `hotfix/v1.5.1` off `origin/production`, bump `package.json`
  to `1.5.1` in the same PR, target `production`, then carry it back to
  `staging`.

---

## 11. After the release

- [ ] API back-merge merged (4.9)
- [ ] Data migration log saved to the release ticket (6.3)
- [ ] Imports resumed (6.4)
- [ ] Merge freeze lifted
- [ ] `release-1.5-smoke-…` API key revoked on staging
- [ ] Maintenance closed on the status page
- [ ] Release notes sent, including for **external OGC users**: `waterlevels`
      → `manual_waterlevels`, the 1,000-feature page cap on `/ogcapi`, tritium
      on the minor-chemistry layers, the new `water_chemistry` EDR shape, and
      the expanded NGWMN lithology
- [ ] Release notes for staff: "Completed" is now "Drill Date"; Projects
      moved to `/ocotillo/projects`; "Water Quality Report" is now "Water
      Monitoring Report"; address search finds street addresses; HydroSync
      overwrite now keeps readings outside the uploaded span; imported water
      levels on public wells are now public
- [ ] Anything wrong or unclear in this runbook raised as a PR

## Release log

Filled in on release day (2026-12-16). The window was scheduled for 3:00–5:00 PM
PST, and Jake opened it early, at about 1:07 PM. Times are PST. Also posted on
[BDMS-1642](https://nmbgmr.atlassian.net/browse/BDMS-1642).

| Step | Time | Who | Result / link |
|---|---|---|---|
| 2.2 API serving version | 12-16 11:21 | jake | `20261021t204501` (rollback target; not the oldest, safe from cleanup) |
| 2.2 UI serving version | 12-16 11:21 | jake | `20261105t221750` (rollback target; not the oldest) |
| 2.3 Data migrations status (prod) | 12-15 09:03 | jake | all 10 applied, last `20261002_0001` ([run 49596928351](https://github.com/DataIntegrationGroup/OcotilloAPI/actions/runs/49596928351)) |
| 2.4 Pre-check (`OK: no blockers`) | 12-15 08:59 | jake | `OK: no blockers` on `ocotillo` and `ocotillo-staging` |
| 2.4 Row counts prod / staging | 12-15 08:59 | jake | observation 13,494 / 13,346; transducer_observation 4,362,556 / 4,138,117 |
| 2.4b review_state pre-check | 12-15 13:48 | jake | `OK: no blockers` on `ocotillo` |
| 2.6 Staging smoke dry run | 12-15 09:11 | jake | 17 passed, 0 failed, 0 skipped (staging `4507a7b`) |
| 2.7 Dagster schedule | 12-15 10:04 | jake | not stopped; next tick Mon 12-21 05:00, outside window |
| 2.8 Production shell | 12-15 08:59 | jake | `Database: ocotillo`; owns tables `True` after grants |
| 3.1 UI bump PR merged | 12-15 11:12 | jake | [OcotilloUI#439](https://github.com/DataIntegrationGroup/OcotilloUI/pull/439) |
| 3.3 Staging smoke test | 12-16 11:28 | jake | 17 passed, 0 failed, 0 skipped (staging `f4f5b32`) |
| 3.4 Staging API features | 12-16 11:27 | jake | `manual_waterlevels` alone listed; `limit=1001` -> `400` |
| 3.5 Staging UI click-through | 12-16 11:29 | jake | all good |
| BDMS-1642 extras | 12-16 | jake | Confirmed done: pre-cutover SQL export to GCS, Slack maintenance/write-freeze announcement, external maintenance notice (not in runbook) |
| 4.1 Backup id | 12-16 13:09 | jake | `1797455361554` ("pre-release-1.5 (API v1.6.0) 2", SUCCESSFUL, 21:09:21Z). Earlier 12:11 backup also exists |
| 4.2 API promotion PR | 12-16 13:11 | jake (merged) | [OcotilloAPI#1112](https://github.com/DataIntegrationGroup/OcotilloAPI/pull/1112), merge commit 59facc6. unit/bdd tests red on Docker Hub pull auth error (infra, same tree green on #1111); jake chose merge |
| 4.4a Env policy change | 12-16 13:17 | jake (decision) | jake chose to turn off `prevent_self_review` on the `production` environment so he can merge #1113 and approve 4.6 himself; he is responsible for the deploy. The `production` ruleset (1 approving review) is unchanged; jake can approve #1113 because github-actions[bot] authored it |
| 4.3 Dagster+ prod | 12-16 13:12 | auto | CD (Dagster+ prod) run 49906037789 success |
| 4.4 Release PR (1.6.0) | 12-16 13:18 | jake (approved + squash-merged) | [OcotilloAPI#1113](https://github.com/DataIntegrationGroup/OcotilloAPI/pull/1113), merge 1fe0d4c; 1.6.0 in title/pyproject/manifest. Workflow auto-merge first failed (ruleset needs 1 approving review) |
| 4.5 Tag | 12-16 13:19 | release-please | `v1.6.0` -> 1fe0d4c |
| 4.6 Deploy approved by | 12-16 13:19 | jirhiker | run [49907261713](https://github.com/DataIntegrationGroup/OcotilloAPI/actions/runs/49907261713); API stall starts here |
| 4.7 Deploy (Alembic + App Engine + smoke) | 12-16 13:39 | workflow | Alembic 11 revisions OK in 10m23s (21:25:37-21:36:00Z); App Engine version `20261216t213613`; smoke 11 passed / 0 failed / 6 skipped, version 1.6.0. Data migration report: 11 applied, 1 pending (20261105_0001) |
| 4.7 Smoke test | 12-16 13:39 | workflow | 11 passed, 0 failed, 6 skipped (authenticated checks skip in CI), version 1.6.0 |
| 4.8 Production checks | 12-16 14:38 | jake | /health ok, db ok, version 1.6.0; `manual_waterlevels` alone; `20261216t213613` at 1.00 |
| 4.9 Back-merge | 12-16 14:36 | jake (merged) | [OcotilloAPI#1114](https://github.com/DataIntegrationGroup/OcotilloAPI/pull/1114), CI green |
| 5 initialize-lexicon | 12-16 14:38 | jake | ran from v1.6.0 against `ocotillo`; 6/6 terms present |
| 6.1 Dry run go / no go | 12-16 14:38 | jake ran, Claude: GO | 993 adopted, 3,272 inserted (335 without formation), up to 419 notes: identical to staging. NGWMN_Lithology before = (0, 0, 0), expected: since 7480e4ee69dc the view reads only `stratigraphic_interval.lithology`, which is NULL until this backfill |
| 6.2 Status | 12-16 14:42 | workflow (Status before) | 20261105_0001 applied 0 times (pending); 20261110_0001 applied 1 time; all others applied |
| 6.3 Data migration run | 12-16 14:44 | jake (workflow run [49923574076](https://github.com/DataIntegrationGroup/OcotilloAPI/actions/runs/49923574076)) | success in 1m40s: 993 updated (adopted), 3,272 inserted (335 without formation), up to 419 notes. Status after: applied 1 time, 22:44:25Z |
| 6.4 Verify | 12-16 14:52 | jake | 20261105_0001 applied; NGWMN_Lithology (rows, with lithology, distinct PointID) 0,0,0 -> 416, 416, 324 (view = intervals with lithology on public wells only) |
| 7.1 UI promotion PR | 12-16 14:51 | jake (merged) | [OcotilloUI#444](https://github.com/DataIntegrationGroup/OcotilloUI/pull/444), merge commit d6639f2, staging a3f4333, 118 files, package.json 1.5.0, all checks green |
| 7.2 UI deploy | 12-16 14:54 | workflow | CD deploy production to GAE run 49925282278 success; ocotillo-ui@1.5.0 built with VITE_APP_ENV=production, deployed --promote; oldest version 20260923t205953 deleted |
| 8.1 UI click-through | 12-16 15:06 | jake (Claude in Chrome) | 2-9 PASS. #1 env badge absent = by design (EnvironmentBanner hidden on production, BDMS-587); runbook wording wrong. #10 collections live at /ocotillo/collections, not Settings; runbook wording wrong, recheck there. #11 two red `gl-draw-lines.{cold,hot} line-dasharray` errors on /ocotillo/map: pre-existing (DrawControl unchanged since BDMS-811 MapLibre switch; no map deps changed in release). Also: a 500 on a JS asset during deploy was cached 10 min (`Cache-Control: public, max-age=600`), broke maps until 15:05 |
| 8.1 follow-ups | 12-16 15:09 | Claude | Tickets [BDMS-1677](https://nmbgmr.atlassian.net/browse/BDMS-1677) (gl-draw dasharray) and [BDMS-1678](https://nmbgmr.atlassian.net/browse/BDMS-1678) (cached 500 on UI assets). /ocotillo/collections lists `manual_waterlevels` (jake, 15:09): item 10 PASS |
| 8.1 OSE POD card | 12-16 15:17 | jake | Production OSE POD card broken: OSE renamed its ArcGIS service ([BDMS-1679](https://nmbgmr.atlassian.net/browse/BDMS-1679)). Not a release regression; staging was broken too and no check covered it. Fix + third-party services check in [OcotilloUI#445](https://github.com/DataIntegrationGroup/OcotilloUI/pull/445); runbook 2.9 added |
| 8 Production verified | | | |

---

## Appendix: should `oco initialize-lexicon` run in CD?

Asked while preparing this release, and tracked as
[BDMS-1663](https://nmbgmr.atlassian.net/browse/BDMS-1663). Short answer: **yes, as a step after
`alembic upgrade head` in both `CD_staging.yml` and `CD_production.yml`, with
two guardrails.** Not for this release: a workflow change only takes effect
once it reaches `production`, so Release 1.5 runs it by hand (section 5).

### What it does (`core/initializers.py::init_lexicon`)

| Object | Behaviour |
|---|---|
| `lexicon_category` | Upsert by name. Only fills `description` when the stored one is `NULL` (`coalesce` keeps the stored value). |
| `lexicon_term` | Inserts terms not already present, `ON CONFLICT DO NOTHING`. **Never updates a definition.** |
| `lexicon_term_category_association` | Inserts links not already present. |
| Anything | **Never deletes.** |

Checked on 2026-12-14 against a scratch Postgres with the staging
`lexicon.json` (1,199 entries, 67 categories): the first run created 1,168
terms, 67 categories and 1,237 links; a second run added nothing and took
0.3 s; a definition and a category description edited in between were left
alone. `uv run --no-dev oco initialize-lexicon` works with the production
dependency set (no `cli` or `ingestion` group needed).

### Why yes

- **It closes a real gap.** Request validation reads `lexicon.json`
  (`services/lexicon_helper.py` builds the enums from the file), but foreign
  keys check `lexicon_term`. A term added to the JSON passes validation and
  then fails on insert until someone remembers to seed it. This release needs
  exactly that manual step (section 5), and the ingestion guides
  (`docs/well-inventory-ingestion-guide.md`) tell people to run it by hand.
- **It is additive and idempotent.** A deploy that runs it twice, or runs it
  on a database that already has every term, changes nothing.
- **It is cheap**: a handful of queries, under a second.

### Risks, and the guardrails

1. **It resurrects renamed or deleted terms.** It cannot tell "missing
   because new" from "missing because removed". If a migration renames or
   deletes a term (as `4730aa951398` renamed a data-provenance term) and
   `lexicon.json` is not updated in the same PR, the next deploy recreates the
   old term. The API's term edit and delete routes are disabled, so today this
   can only come from a migration or hand-written SQL. **Guardrail:** a rule,
   ideally a test, that any migration renaming or deleting a `lexicon_term`
   updates `lexicon.json` in the same PR.
2. **It does not converge.** Definition changes and removals in the JSON never
   reach the database. Keep doing those through Alembic, as
   `73d27e78571a` and `c89d6680bff6` do. Running in CD only makes the database
   a superset of the JSON.
3. **Concurrent runs can duplicate links.** `lexicon_term_category_association`
   has no unique constraint on `(term_id, category_id)`, and the insert is
   check-then-insert. Two overlapping runs could insert the same link twice.
   `CD_staging.yml` has no `concurrency:` group, and staging deploys on every
   merge. **Guardrail:** add `concurrency: { group: cd-staging,
   cancel-in-progress: false }` (and the same for production), or a unique
   constraint on the link table.
4. **It is a data write on every deploy.** `CD_production.yml` currently says
   deploys run `alembic upgrade head` "and nothing else", because data changes
   are decisions. Seeding vocabulary is a different kind of change (additive,
   repeatable, reviewed in the PR that edits the JSON), but the comment should
   be updated to say so, so nobody reads the new step as licence to run data
   migrations in CD.

### Where it goes

Right after the Alembic step, with the same Cloud SQL environment, and before
the deploy, so new code never serves ahead of its terms:

```yaml
      - name: Seed lexicon terms (insert-only)
        env:
          DB_DRIVER: "cloudsql"
          CLOUD_SQL_INSTANCE_NAME: "${{ secrets.CLOUD_SQL_INSTANCE_NAME }}"
          CLOUD_SQL_DATABASE: "${{ vars.CLOUD_SQL_DATABASE }}"
          CLOUD_SQL_USER: "${{ secrets.CLOUD_SQL_USER }}"
          CLOUD_SQL_IAM_AUTH: true
        run: |
          uv run --no-dev oco initialize-lexicon
```

If it fails, the deploy stops with the new schema in place and the old code
serving, the same position as a failed deploy step. With additive-only
writes that is unlikely, and the fix is to re-run the workflow.
