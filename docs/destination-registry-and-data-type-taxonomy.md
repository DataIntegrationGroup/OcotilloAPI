# Destination Registry and Data-Type Taxonomy

**Status:** First draft

**References:** ADR5, "One Enforcement Engine, Two Grant Tables";
`docs/vocabulary-and-scope-taxonomy.md`. BDMS-1418. Blocks BDMS-1384
(`publication_consent`/destination registry schema and migration work).

## Summary

Before `publication_consent` and the destination registry are built
(BDMS-1384), this document names two things, once: every place data can be
published to (**destination registry**), and every kind of data that can be
published (**data-type taxonomy**), plus which combinations are allowed
(the matrix). This is the same kind of vocabulary-first step
`docs/vocabulary-and-scope-taxonomy.md` took before `permission_grant` was
built, and for the same reason: `release_status`'s public/private check was
copied into twelve views by hand, and one copy drifted
(`alembic/versions/baba91fe5e83_...py`). Naming these once, here, is how
that class of bug is avoided for publication destinations.

This is a naming and scoping decision only — no schema, no code, no
enforcement.

## 1. Destination registry

| Identifier | Description | Built today? |
|---|---|---|
| `public-ogc` | The 6 public OGC API - Features views (`ogc_locations`, `ogc_waterlevels`, `ogc_water_chemistry`, `ogc_actively_monitored_wells`, `ogc_latest_tds_wells`, `ogc_project_areas`) | Yes |
| `public-edr` | OGC API - EDR endpoint (`core/pygeoapi.py`'s `EDR_COLLECTIONS`, e.g. `manual_waterlevels`, `water_chemistry`) | Yes |
| `internal-ogc` | The 6 internal mirror views, authenticated via `/ogcapi-internal` (`core/internal_ogc_auth.py`) | Yes |
| `ngwmn` | National Groundwater Monitoring Network federal harvester (`db/ngwmn_views.py`, `api/ngwmn.py`, `services/ngwmn_helper.py`) | Yes |
| `ckan` | Mentioned in the ticket as an example destination | Not currently built in this codebase |
| `aqueduct` | Mentioned in the ticket as an example destination | Not currently built in this codebase |
| `westgin-public-feed` | A public-only geothermal layer feed, raised as a planning question ahead of WestGIN Phase 1 | **No** — not started |

**Open question (below):** should not-yet-built destinations (`ckan`,
`aqueduct`, `westgin-public-feed`) get a registry row now as a placeholder,
or only once each is actually implemented?

## 2. Data-type taxonomy

A new lexicon category, `publication_data_type` — not a reuse of
`permission_grant`'s existing `data_type` category. `permission_grant`
already created its own `data_type` category by tagging the `activity_type`
terms a second time (`alembic/versions/c89d6680bff6`); categories aren't
scoped per-table, so sharing that same category here would make any
publication-only value (e.g. `geothermal_temperatures`) just as valid for
internal staff grants, and vice versa. `publication_data_type` reuses the
same underlying *values* for the three terms that already exist, by the same
pattern `data_type` itself used — new category, same term strings — but
keeps the two concerns' value pools separate.

| Value | Meaning | Grounded in |
|---|---|---|
| `well inventory` | Well construction/inventory records | Existing term value (also tagged `activity_type`/`data_type`), given its own `publication_data_type` tag |
| `groundwater level` | Water-level measurements (manual and transducer) | Same as above |
| `water chemistry` | Water chemistry results | Same as above |
| `geothermal_temperatures` | Geothermal temperature data | **New.** No existing `activity_type` or program access covers this today — `docs/vocabulary-and-scope-taxonomy.md` only lists `Geothermal` as "a confirmed future program value." |

**Considered and not adopted as-is** (both named in BDMS-1418's own ticket
text):

- `piezometers` — this is a `Thing.thing_type` (a kind of monitoring point),
  not a kind of data. Including it here would conflate scope with data type.
- `well_logs` — ambiguous whether this means something new or maps onto the
  existing `stratigraphic_interval` concept (well construction/lithology
  log). Left as an open question rather than adopted.

**Granularity recommendation:** keep the taxonomy at the same altitude as
the existing `activity_type` values, rather than splitting further (e.g. by
chemistry analyte). ADR5 already flags finer splitting as a risk: *"Water
levels versus chemistry is required. Per-analyte grants may be
over-engineering."* Every `publication_consent` row names its data type
explicitly (no NULL-as-wildcard), so a finer taxonomy multiplies the number
of consent rows a landowner has to be asked about, for cases most owners
likely don't distinguish between in practice. Coarse is also reversible —
a finer value can be split out later if a real need appears — while
collapsing two data types a landowner already gave separate consent on is
not something that can be cleanly undone.

## 3. Destination × data-type matrix

| Data type | `public-ogc` | `public-edr` | `internal-ogc` | `ngwmn` |
|---|---|---|---|---|
| `well inventory` | Eligible (current behavior) | Not currently served | Eligible (current behavior) | Eligible (current behavior) |
| `groundwater level` | Eligible (current behavior) | Eligible (current behavior) | Eligible (current behavior) | Eligible (current behavior) |
| `water chemistry` | Eligible (current behavior) | Eligible (current behavior) | Eligible (current behavior) | Not currently served |
| `geothermal_temperatures` | Undecided | Undecided | Undecided | Undecided |

`ckan`/`aqueduct`/`westgin-public-feed` are omitted from the matrix until
the destination-registry open question above is resolved.

## Open questions

**Blockers** — need resolution before BDMS-1384 begins:

1. **BDMS-1418's ticket text mentions "program stewards" alongside well
   owners as someone who can grant or restrict publication consent — is
   that still relevant, and if so, who is that for us?** No such role
   exists anywhere today (`ADR5.md`, `docs/vocabulary-and-scope-
   taxonomy.md`, repo-wide search all come up empty), and data with no
   individual well owner (e.g. a future geothermal program) currently has
   nobody modeled who could consent on its behalf.
2. **Granularity of the data-type taxonomy.** This document recommends
   staying at the existing `activity_type` altitude (see section 2) rather
   than adopting `piezometers`/`well_logs` as separate data types or
   splitting chemistry by analyte — needs sign-off, not a unilateral call.

**Future** — do not block this draft, flagged for later:

3. Should not-yet-built destinations (`ckan`, `aqueduct`,
   `westgin-public-feed`) get a placeholder registry row now, or only once
   each is actually implemented?
4. `well_logs`: does this mean something new, or is it the existing
   `stratigraphic_interval` concept under a different name?
5. **Neither `permission_grant.data_type` nor the planned
   `publication_consent.data_type` is enforced to stay within its own
   category** — the lexicon-term foreign key only checks that a value
   exists somewhere in `lexicon_term`, not that it belongs to the right
   category, so nothing stops a value meant for one from being written to
   the other. Not a blocker for this naming doc; worth its own
   implementation ticket (app-level validation or a DB constraint) before
   either column sees real traffic.
