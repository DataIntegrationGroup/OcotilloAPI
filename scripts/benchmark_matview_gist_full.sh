#!/usr/bin/env bash
# Full before/after performance run for the OGC materialized-view GiST indexes
# (BDMS-1612): clone a database into a throwaway local PostGIS container, then
#
#   1. SQL:  scripts/benchmark_matview_gist.py -- bbox query per view, without
#            and with the index, plan, median/p95, id parity, refresh time.
#   2. HTTP: the API runs against the clone; scripts/benchmark_ogc_http.py
#            times /ogcapi bbox requests and a concurrent load, once without
#            the indexes and once with them, and checks parity.
#   3. The whole nightly refresh (every materialized view, plain REFRESH as
#            pg_cron runs it), timed without and with the indexes.
#
# The source database is only read (pg_dump). Everything else happens in the
# container, which is removed at the end unless --keep is given, and so is the
# dump this run made: a staging or production dump holds landowner contact
# details, so keep it off shared disks. Your .env is not touched: the run
# writes its own, benchmark-results/<stamp>/.env.benchmark (gitignored).
#
# Source, one of:
#   --instance PROJECT:REGION:INSTANCE   start cloud-sql-proxy (uses your gcloud
#                                        application-default credentials)
#   --source-host HOST [--source-port N] connect directly (e.g. a proxy you run)
#   --backup FILE|gs://BUCKET/PATH       restore a nightly SQL export (.sql or
#                                        .sql.gz, e.g. gs://ocotillo/sql-exports/
#                                        latest.sql.gz, as oco restore-local-db
#                                        takes); nothing touches a live database
#   --dump FILE                          reuse a pg_dump -Fc file, skip the dump
# --instance and --source-host also need --source-db NAME and --source-user
# NAME. The password is read from SOURCE_PGPASSWORD, or prompted for; with
# --iam (Cloud SQL IAM database login, --source-user your Google account
# email) there is none: cloud-sql-proxy logs in with your gcloud credentials.
#
# Examples:
#   scripts/benchmark_matview_gist_full.sh --backup gs://ocotillo/sql-exports/latest.sql.gz
#   scripts/benchmark_matview_gist_full.sh --instance my-proj:us-west3:ocotillo-staging \
#       --source-db ocotilloapi --source-user ocotillo_ro
#   scripts/benchmark_matview_gist_full.sh --dump benchmark-results/20261207T1700/ocotillo.dump
#
# Needs: docker, pg_dump/pg_restore/psql at least as new as the source server,
# uv, curl; cloud-sql-proxy for --instance; gcloud for a gs:// --backup. Paste benchmark-results/<stamp>/report.md
# into PR #1079.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

INSTANCE=""
SOURCE_HOST=""
SOURCE_PORT="5432"
SOURCE_DB=""
SOURCE_USER=""
DUMP=""
BACKUP=""
PLAIN=0 # 1 when restoring a plain SQL export with psql
KEEP=0
IAM=0
SQL_RUNS=20
HTTP_RUNS=10
LOAD_REQUESTS=500
CONCURRENCY=8
WORKERS=4
JOBS=4
BENCH_PORT=55432 # the clone; not 5432, so a dev database there is left alone
API_PORT=8765
PROXY_PORT=6543
CONTAINER="ocotillo-bench-db"
POSTGIS_TAG="" # default: <source major>-3.5
POSTGIS_IMAGE="" # default: postgis/postgis, or imresamu/postgis on arm64

usage() {
  sed -n '2,40p' "$0" | sed 's/^# \{0,1\}//'
  cat <<'EOF'

Options:
  --sql-runs N        timed runs per SQL query (default 20)
  --http-runs N       sequential requests per collection x bbox (default 10)
  --load-requests N   requests in the load phase (default 500)
  --concurrency N     concurrent clients in the load phase (default 8)
  --workers N         API worker processes (default 4; production runs 8)
  --jobs N            pg_restore parallel jobs (default 4)
  --postgis-tag TAG   image tag (default <source major>-3.5)
  --postgis-image IMG image repository (default postgis/postgis; imresamu/postgis
                      on arm64, since postgis/postgis publishes amd64 only)
  --keep              leave the container running and keep the dump afterwards
  --iam               Cloud SQL IAM database login (with --instance); no password
EOF
}

while [ $# -gt 0 ]; do
  case "$1" in
  --instance) INSTANCE="$2"; shift 2 ;;
  --source-host) SOURCE_HOST="$2"; shift 2 ;;
  --source-port) SOURCE_PORT="$2"; shift 2 ;;
  --source-db) SOURCE_DB="$2"; shift 2 ;;
  --source-user) SOURCE_USER="$2"; shift 2 ;;
  --dump) DUMP="$2"; shift 2 ;;
  --backup) BACKUP="$2"; shift 2 ;;
  --sql-runs) SQL_RUNS="$2"; shift 2 ;;
  --http-runs) HTTP_RUNS="$2"; shift 2 ;;
  --load-requests) LOAD_REQUESTS="$2"; shift 2 ;;
  --concurrency) CONCURRENCY="$2"; shift 2 ;;
  --workers) WORKERS="$2"; shift 2 ;;
  --jobs) JOBS="$2"; shift 2 ;;
  --postgis-tag) POSTGIS_TAG="$2"; shift 2 ;;
  --postgis-image) POSTGIS_IMAGE="$2"; shift 2 ;;
  --keep) KEEP=1; shift ;;
  --iam) IAM=1; shift ;;
  -h | --help) usage; exit 0 ;;
  *) echo "unknown option: $1" >&2; usage >&2; exit 2 ;;
  esac
done

log() { printf '\n==> %s\n' "$*" >&2; }
die() { printf 'error: %s\n' "$*" >&2; exit 1; }
need() { command -v "$1" >/dev/null 2>&1 || die "$1 is not installed"; }

for tool in docker pg_restore psql uv curl; do need "$tool"; done
docker info >/dev/null 2>&1 || die "docker is not running"

if [ -n "$BACKUP" ]; then
  case "$BACKUP" in
  gs://*) need gcloud ;;
  *) [ -f "$BACKUP" ] || die "no such backup: $BACKUP" ;;
  esac
elif [ -z "$DUMP" ]; then
  need pg_dump
  [ -n "$INSTANCE" ] || [ -n "$SOURCE_HOST" ] || die "give --backup, --instance, --source-host or --dump"
  [ -n "$SOURCE_DB" ] || die "--source-db is required"
  [ -n "$SOURCE_USER" ] || die "--source-user is required"
  if [ -n "$INSTANCE" ]; then need cloud-sql-proxy; fi
else
  [ -f "$DUMP" ] || die "no such dump: $DUMP"
fi

STAMP="$(date +%Y%m%dT%H%M%S)"
OUT="$ROOT/benchmark-results/$STAMP"
mkdir -p "$OUT"
LOG="$OUT/run.log"
: >"$LOG"

PROXY_PID=""
API_PID=""
MADE_DUMP=0
cleanup() {
  status=$?
  if [ -n "$API_PID" ]; then kill "$API_PID" 2>/dev/null || true; fi
  if [ -n "$PROXY_PID" ]; then kill "$PROXY_PID" 2>/dev/null || true; fi
  if [ "$KEEP" -eq 0 ]; then
    # -v: the PostGIS image declares a data volume, and it holds the restore.
    docker rm -fv "$CONTAINER" >/dev/null 2>&1 || true
    # A dump of staging or production holds landowner contact details.
    if [ "$MADE_DUMP" -eq 1 ]; then rm -f "$DUMP"; fi
  else
    echo "Container $CONTAINER left running on 127.0.0.1:$BENCH_PORT (--keep)." >&2
    if [ "$MADE_DUMP" -eq 1 ]; then
      echo "Dump kept at $DUMP. It holds PII: delete it when done." >&2
    fi
  fi
  if [ "$status" -ne 0 ]; then echo "Failed; see $LOG" >&2; fi
}
trap cleanup EXIT

# --- 1. get a copy of the source -----------------------------------------------
SOURCE_MAJOR=""
if [ -n "$BACKUP" ]; then
  case "$BACKUP" in
  gs://*)
    log "Downloading $BACKUP"
    gcloud storage cp "$BACKUP" "$OUT/" >>"$LOG" 2>&1 || die "could not download $BACKUP; see $LOG"
    DUMP="$OUT/$(basename "$BACKUP")"
    MADE_DUMP=1 # downloaded here, so deleted at the end like a dump we made
    ;;
  *) DUMP="$BACKUP" ;;
  esac
  case "$DUMP" in
  *.sql | *.sql.gz)
    PLAIN=1
    # pg_dump's header names the server version; it sets the image's major.
    SOURCE_MAJOR="$( (gzip -dcf "$DUMP" 2>/dev/null || true) | head -40 |
      sed -nE 's/^-- Dumped from database version ([0-9]+).*/\1/p' | head -1)"
    ;;
  esac
elif [ -z "$DUMP" ]; then
  PROXY_ARGS=""
  if [ "$IAM" -eq 1 ]; then
    [ -n "$INSTANCE" ] || die "--iam needs --instance: the proxy does the IAM login"
    PROXY_ARGS="--auto-iam-authn"
    SOURCE_PGPASSWORD=""
  elif [ -z "${SOURCE_PGPASSWORD:-}" ]; then
    printf 'Password for %s@%s: ' "$SOURCE_USER" "$SOURCE_DB" >&2
    read -rs SOURCE_PGPASSWORD
    echo >&2
  fi

  if [ -n "$INSTANCE" ]; then
    log "Starting cloud-sql-proxy for $INSTANCE on 127.0.0.1:$PROXY_PORT${PROXY_ARGS:+ ($PROXY_ARGS)}"
    # shellcheck disable=SC2086
    cloud-sql-proxy $PROXY_ARGS --port "$PROXY_PORT" "$INSTANCE" >>"$LOG" 2>&1 &
    PROXY_PID=$!
    SOURCE_HOST=127.0.0.1
    SOURCE_PORT=$PROXY_PORT
    for _ in $(seq 30); do
      # -w: never prompt. A wrong or missing password fails here, not at a prompt.
      PGPASSWORD="$SOURCE_PGPASSWORD" psql -w -h "$SOURCE_HOST" -p "$SOURCE_PORT" \
        -U "$SOURCE_USER" -d "$SOURCE_DB" -Atc 'select 1' >/dev/null 2>&1 && break
      sleep 1
    done
  fi

  SOURCE_MAJOR="$(PGPASSWORD="$SOURCE_PGPASSWORD" psql -w -h "$SOURCE_HOST" -p "$SOURCE_PORT" \
    -U "$SOURCE_USER" -d "$SOURCE_DB" -Atc 'show server_version_num' 2>>"$LOG")" ||
    die "cannot connect to $SOURCE_DB on $SOURCE_HOST:$SOURCE_PORT as $SOURCE_USER; see $LOG"
  SOURCE_MAJOR=$((SOURCE_MAJOR / 10000))
  DUMP_MAJOR="$(pg_dump --version | sed -E 's/[^0-9]*([0-9]+).*/\1/')"
  [ "$DUMP_MAJOR" -ge "$SOURCE_MAJOR" ] ||
    die "pg_dump $DUMP_MAJOR is older than the server ($SOURCE_MAJOR); install PostgreSQL $SOURCE_MAJOR client tools"

  # pg_dump locks and reads every table it dumps, so one unreadable table
  # stops it. Leave out the tables (and sequences) this user cannot SELECT,
  # and api_key always: its key digests have no business in a local copy.
  # Views and materialized views are not checked: pg_dump saves only their
  # definitions, which need no SELECT, and the restore rebuilds matview rows
  # from the tables.
  EXCLUDES=(--exclude-table=public.api_key)
  SKIPPED="$(PGPASSWORD="$SOURCE_PGPASSWORD" psql -w -h "$SOURCE_HOST" -p "$SOURCE_PORT" \
    -U "$SOURCE_USER" -d "$SOURCE_DB" -At -c "
    select format('%I.%I', n.nspname, c.relname)
    from pg_class c join pg_namespace n on n.oid = c.relnamespace
    where n.nspname = 'public' and c.relkind in ('r', 'p', 'S')
      and not has_table_privilege(c.oid, 'SELECT')
    order by 1" 2>>"$LOG")" || die "could not check table privileges; see $LOG"
  if [ -n "$SKIPPED" ]; then
    while IFS= read -r rel; do
      EXCLUDES+=("--exclude-table=$rel")
    done <<<"$SKIPPED"
    echo "Leaving out $(printf '%s\n' "$SKIPPED" | wc -l | tr -d ' ') relation(s) $SOURCE_USER cannot read (listed in run.log)." >&2
    { echo "Not dumped (no SELECT for $SOURCE_USER):"; printf '%s\n' "$SKIPPED"; } >>"$LOG"
  fi

  DUMP="$OUT/ocotillo.dump"
  log "Dumping $SOURCE_DB (PostgreSQL $SOURCE_MAJOR) to $DUMP -- read-only, may take a while"
  # Set before pg_dump, so a dump that fails partway is still removed on exit.
  MADE_DUMP=1
  PGPASSWORD="$SOURCE_PGPASSWORD" pg_dump -w -h "$SOURCE_HOST" -p "$SOURCE_PORT" \
    -U "$SOURCE_USER" -d "$SOURCE_DB" -Fc --no-owner --no-acl --exclude-schema=cron \
    "${EXCLUDES[@]}" -f "$DUMP" 2>>"$LOG" ||
    die "pg_dump failed (often: $SOURCE_USER cannot read every table); see $LOG"
  unset SOURCE_PGPASSWORD
  if [ -n "$PROXY_PID" ]; then kill "$PROXY_PID" 2>/dev/null || true; PROXY_PID=""; fi
fi

# --- 2. throwaway PostGIS container --------------------------------------------
if [ -z "$POSTGIS_TAG" ]; then
  if [ -z "$SOURCE_MAJOR" ] && [ "$PLAIN" -eq 0 ]; then
    # A reused dump records the server it came from.
    SOURCE_MAJOR="$(pg_restore -l "$DUMP" | sed -nE 's/^;[[:space:]]+Dumped from database version: ([0-9]+).*/\1/p')"
  fi
  POSTGIS_TAG="${SOURCE_MAJOR:-17}-3.5"
fi
RESTORE_MAJOR="$(pg_restore --version | sed -E 's/[^0-9]*([0-9]+).*/\1/')"
if [ "$PLAIN" -eq 0 ] && [ -n "$SOURCE_MAJOR" ] && [ "$RESTORE_MAJOR" -lt "$SOURCE_MAJOR" ]; then
  die "pg_restore $RESTORE_MAJOR is older than the dump's server ($SOURCE_MAJOR)"
fi

if [ -z "$POSTGIS_IMAGE" ]; then
  # postgis/postgis has no arm64 build, and running amd64 under emulation on
  # Apple Silicon would slow every timing. imresamu/postgis is the same image,
  # built for both, by the postgis/docker-postgis maintainer.
  case "$(uname -m)" in
  arm64 | aarch64) POSTGIS_IMAGE=imresamu/postgis ;;
  *) POSTGIS_IMAGE=postgis/postgis ;;
  esac
fi
log "Starting $POSTGIS_IMAGE:$POSTGIS_TAG as $CONTAINER on 127.0.0.1:$BENCH_PORT"
docker rm -fv "$CONTAINER" >/dev/null 2>&1 || true
docker run -d --name "$CONTAINER" --shm-size=1g \
  -e POSTGRES_USER=bench -e POSTGRES_PASSWORD=bench -e POSTGRES_DB=ocotillo_bench \
  -p "127.0.0.1:$BENCH_PORT:5432" "$POSTGIS_IMAGE:$POSTGIS_TAG" >>"$LOG" ||
  die "could not start $POSTGIS_IMAGE:$POSTGIS_TAG; pick another with --postgis-image / --postgis-tag"

export PGHOST=127.0.0.1 PGPORT=$BENCH_PORT PGUSER=bench PGPASSWORD=bench PGDATABASE=ocotillo_bench
for _ in $(seq 60); do
  # The image restarts once after init; wait until it answers a query.
  psql -Atc 'select 1' >/dev/null 2>&1 && break
  sleep 2
done
psql -Atc 'select 1' >/dev/null || die "benchmark database did not start"

# --- 3. restore -------------------------------------------------------------
set +e
if [ "$PLAIN" -eq 1 ]; then
  # A plain export: drop the role-dependent lines oco restore-local-db drops,
  # and pg_cron, which this image lacks. Unlike that command it keeps going
  # past an error; the checks below decide whether the restore is usable.
  log "Restoring the SQL export with psql; roles, grants and pg_cron are skipped"
  gzip -dcf "$DUMP" |
    grep -v -i -E '^[[:space:]]*(SET[[:space:]]+ROLE|SET[[:space:]]+SESSION[[:space:]]+AUTHORIZATION|GRANT|REVOKE|ALTER[[:space:]]+DEFAULT[[:space:]]+PRIVILEGES)\b|^[[:space:]]*ALTER[[:space:]].*[[:space:]]OWNER[[:space:]]+TO\b|pg_cron' |
    psql -q -v ON_ERROR_STOP=0 -d ocotillo_bench >/dev/null 2>"$OUT/restore-errors.log"
  ERRORS="$(grep -c 'ERROR:' "$OUT/restore-errors.log" || true)"
else
  log "Restoring (pg_restore -j $JOBS); pg_cron is skipped, the container has none"
  pg_restore -l "$DUMP" | grep -v -E 'pg_cron|SCHEMA - cron' >"$OUT/restore.list"
  pg_restore --no-owner --no-acl -j "$JOBS" -L "$OUT/restore.list" -d ocotillo_bench "$DUMP" \
    2>"$OUT/restore-errors.log"
  ERRORS="$(grep -c '^pg_restore: error' "$OUT/restore-errors.log" || true)"
fi
set -e
if [ "$ERRORS" -gt 0 ]; then
  echo "The restore reported $ERRORS error(s); see $OUT/restore-errors.log." >&2
  echo "Usually missing extensions or roles that don't matter here; the checks below decide." >&2
fi

MATVIEWS="$(psql -Atc "select count(*) from pg_matviews where schemaname = 'public'")"
UNPOPULATED="$(psql -Atc "select count(*) from pg_matviews where schemaname = 'public' and not ispopulated")"
[ "$MATVIEWS" -gt 0 ] || die "the restore has no materialized views"
if [ "$UNPOPULATED" -gt 0 ]; then
  log "Populating $UNPOPULATED unpopulated materialized view(s)"
  psql -v ON_ERROR_STOP=1 -Atc "do \$\$ declare r record; begin
    for r in select matviewname from pg_matviews where schemaname = 'public' and not ispopulated
    loop execute format('refresh materialized view %I', r.matviewname); end loop; end \$\$" >>"$LOG"
fi
log "Analyzing the whole database so the planner has real statistics"
psql -v ON_ERROR_STOP=1 -c 'analyze' >>"$LOG"
REVISION="$(psql -Atc 'select version_num from alembic_version' 2>/dev/null || echo unknown)"

# --- 4. env file for the clone ---------------------------------------------
ENV_FILE="$OUT/.env.benchmark"
cat >"$ENV_FILE" <<EOF
# Written by scripts/benchmark_matview_gist_full.sh for the throwaway clone.
DB_DRIVER=postgres
POSTGRES_HOST=127.0.0.1
POSTGRES_PORT=$BENCH_PORT
POSTGRES_USER=bench
POSTGRES_PASSWORD=bench
POSTGRES_DB=ocotillo_bench
PYGEOAPI_POSTGRES_HOST=127.0.0.1
PYGEOAPI_POSTGRES_PORT=$BENCH_PORT
PYGEOAPI_POSTGRES_USER=bench
PYGEOAPI_POSTGRES_PASSWORD=bench
PYGEOAPI_POSTGRES_DB=ocotillo_bench
# Not development: that mode seeds sample rows into the clone at startup, and
# with several workers they race on it. /ogcapi is anonymous, so auth stays on.
MODE=benchmark
AUTHENTIK_DISABLE_AUTHENTICATION=0
EOF
# Exported as well: the app and the scripts load .env without override, so a
# value already in this shell would otherwise win over the file.
set -a
# shellcheck disable=SC1090
. "$ENV_FILE"
set +a

VIEWS="$(uv run --no-sync python -c 'from scripts.benchmark_matview_gist import load_views; print(" ".join(load_views()))')"

drop_indexes() {
  for v in $VIEWS; do psql -qc "drop index if exists ix_${v}_point" >>"$LOG"; done
  psql -qc 'analyze' >>"$LOG"
}
create_indexes() {
  for v in $VIEWS; do
    if [ "$(psql -Atc "select to_regclass('\"$v\"') is not null")" = "t" ]; then
      psql -qc "create index if not exists ix_${v}_point on \"$v\" using gist (point)" >>"$LOG"
    fi
  done
  psql -qc 'analyze' >>"$LOG"
}
time_full_refresh() {
  # What the nightly pg_cron job does: plain REFRESH of every public matview.
  local started ended
  started="$(uv run --no-sync python -c 'import time; print(time.time())')"
  psql -v ON_ERROR_STOP=1 -qc "do \$\$ declare r record; begin
    for r in select matviewname from pg_matviews where schemaname = 'public' order by matviewname
    loop execute format('refresh materialized view %I', r.matviewname); end loop; end \$\$" >>"$LOG"
  ended="$(uv run --no-sync python -c 'import time; print(time.time())')"
  uv run --no-sync python -c "print(f'{($ended - $started):.1f}')"
}

# --- 5. SQL benchmark (rolls itself back) -----------------------------------
log "SQL benchmark ($SQL_RUNS runs per query)"
set +e
uv run --no-sync python -m scripts.benchmark_matview_gist --env-file "$ENV_FILE" \
  --runs "$SQL_RUNS" --json "$OUT/sql.json" >"$OUT/sql.md" 2>>"$LOG"
SQL_STATUS=$?
set -e
[ "$SQL_STATUS" -le 1 ] || die "SQL benchmark failed; see $LOG"

# --- 6. HTTP + nightly refresh, without then with -----------------------------
start_api() {
  # Something already on the port would answer for us and be measured instead.
  if curl -s -o /dev/null "http://127.0.0.1:$API_PORT/"; then
    die "port $API_PORT is in use (an API left from an earlier run?); stop it first"
  fi
  uv run --no-sync gunicorn main:app -k uvicorn.workers.UvicornWorker -w "$WORKERS" \
    -b "127.0.0.1:$API_PORT" --timeout 300 >>"$OUT/api.log" 2>&1 &
  API_PID=$!
  for _ in $(seq 90); do
    if curl -sf -o /dev/null "http://127.0.0.1:$API_PORT/ogcapi/collections?f=json"; then
      kill -0 "$API_PID" 2>/dev/null || die "the API exited; see $OUT/api.log"
      return 0
    fi
    kill -0 "$API_PID" 2>/dev/null || die "the API exited; see $OUT/api.log"
    sleep 1
  done
  die "the API did not come up; see $OUT/api.log"
}
stop_api() {
  if [ -n "$API_PID" ]; then
    kill "$API_PID" 2>/dev/null || true
    wait "$API_PID" 2>/dev/null || true
    API_PID=""
  fi
}

run_state() { # label
  # Fresh API per state, so neither run inherits the other's warm caches.
  start_api
  uv run --no-sync python -m scripts.benchmark_ogc_http --base-url "http://127.0.0.1:$API_PORT" \
    --label "$1" --runs "$HTTP_RUNS" --load-requests "$LOAD_REQUESTS" \
    --concurrency "$CONCURRENCY" --json "$OUT/http-$1.json" >>"$LOG"
  stop_api
}

log "Without the indexes: nightly refresh, then HTTP"
drop_indexes
REFRESH_WITHOUT="$(time_full_refresh)"
run_state without-index

log "With the indexes: nightly refresh, then HTTP"
create_indexes
REFRESH_WITH="$(time_full_refresh)"
run_state with-index

set +e
uv run --no-sync python -m scripts.benchmark_ogc_http \
  --compare "$OUT/http-without-index.json" "$OUT/http-with-index.json" >"$OUT/http.md" 2>>"$LOG"
HTTP_STATUS=$?
set -e

# --- 7. report ---------------------------------------------------------------
{
  echo "## BDMS-1612 measurements"
  echo
  echo "- Clone of \`${SOURCE_DB:-${BACKUP:-$(basename "$DUMP")}}\`, alembic revision \`$REVISION\`, restored into $POSTGIS_IMAGE:$POSTGIS_TAG on $(uname -s) $(uname -m), $STAMP."
  echo "- API: gunicorn, $WORKERS uvicorn workers (production runs 8)."
  echo "- Restore errors: $ERRORS (see restore-errors.log)."
  echo
  echo "### SQL"
  echo
  cat "$OUT/sql.md"
  echo
  echo "### Nightly refresh (every materialized view, plain REFRESH)"
  echo
  echo "| Without index | With index |"
  echo "|---|---|"
  echo "| ${REFRESH_WITHOUT} s | ${REFRESH_WITH} s |"
  echo
  cat "$OUT/http.md"
} >"$OUT/report.md"

log "Done. Report: $OUT/report.md"
cat "$OUT/report.md"

if [ "$SQL_STATUS" -ne 0 ] || [ "$HTTP_STATUS" -ne 0 ]; then
  echo >&2
  echo "PARITY OR ERROR CHECK FAILED -- see the tables above and $LOG" >&2
  exit 1
fi
