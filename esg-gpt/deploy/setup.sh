#!/usr/bin/env bash
# One-command install / update of ESG-GPT on a VPS. Idempotent: run it again
# after a `git pull` and it only changes what changed. Needs only Docker.
#
#   New VPS:   git clone ... && cd esg-gpt && cp .env.example .env   (fill it in)
#              deploy/setup.sh --prod --restore /path/to/backup/<stamp>
#   Update:    git pull && deploy/setup.sh [--prod]
#
#   --prod     add deploy/compose.prod.yml: no published ports on the data
#              services or the executor, and no route out of the sandbox network.
#              Without it (dev on the VPS) they stay on 127.0.0.1 for host scripts.
#   --restore  load a backup (deploy/backup/backup.sh) into an EMPTY database.
#
# Layout (ADR 401): everything in Docker Compose. The API has no Docker socket;
# generated code goes to the `executor`, the only service that holds it.
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
API_URL="http://172.28.0.1:8000"   # gateway pinned in docker-compose.yml
COMPOSE_FILES=(-f "$REPO/docker-compose.yml")
SANDBOX_INTERNAL=false
RESTORE_DIR=""

while (($#)); do
    case "$1" in
        --prod) COMPOSE_FILES+=(-f "$REPO/deploy/compose.prod.yml"); SANDBOX_INTERNAL=true; shift ;;
        --restore) RESTORE_DIR="$(cd "$2" && pwd)"; shift 2 ;;
        -h|--help) sed -n '2,15p' "$0"; exit 0 ;;
        *) echo "unknown argument: $1" >&2; exit 2 ;;
    esac
done

cd "$REPO"
step() { echo; echo "==> $*"; }
die() { echo "ERROR: $*" >&2; exit 1; }
dc() { docker compose --project-directory "$REPO" "${COMPOSE_FILES[@]}" "$@"; }
psql_q() { dc exec -T postgres psql -U esggpt -d "$1" -Atc "$2"; }

# --- 1. Prerequisites -------------------------------------------------------
step "1/7 prerequisites"
command -v docker > /dev/null || die "docker not found"
docker compose version > /dev/null 2>&1 || die "docker compose v2 not found"
docker info > /dev/null 2>&1 || die "cannot talk to Docker (is $USER in the docker group?)"
[[ -f .env ]] || die ".env missing: cp .env.example .env and fill it in"
for var in POSTGRES_PASSWORD API_KEY_USER LLM_PROVIDER LLM_MODEL \
           AZURE_FOUNDRY_ENDPOINT AZURE_FOUNDRY_API_KEY; do
    grep -qE "^${var}=.+" .env || die "$var is empty in .env"
done
# Grafana (ADR 415): its admin login and the read-only database role it uses.
for key in GRAFANA_ADMIN_PASSWORD GRAFANA_DB_PASSWORD; do
    if ! grep -qE "^$key=.{24,}" .env; then
        sed -i "/^$key=/d" .env
        echo "$key=$(head -c 24 /dev/urandom | od -An -tx1 | tr -d ' \n')" >> .env
        echo "generated $key in .env"
    fi
done
if ! grep -qE "^SANDBOX_EXECUTOR_TOKEN=.{32,}" .env; then
    sed -i '/^SANDBOX_EXECUTOR_TOKEN=/d' .env
    echo "SANDBOX_EXECUTOR_TOKEN=$(head -c 32 /dev/urandom | od -An -tx1 | tr -d ' \n')" >> .env
    echo "generated SANDBOX_EXECUTOR_TOKEN in .env"
fi
echo "ok"

# --- 2. Images --------------------------------------------------------------
step "2/7 images (sandbox, executor, api)"
docker build -q -t esg-gpt-sandbox deploy/sandbox
dc build -q executor api

# --- 3. Databases -----------------------------------------------------------
step "3/7 postgres"
# Switching dev <-> prod flips the sandbox network's `internal` flag. Docker can
# only change it by recreating the network, which fails while containers are
# attached: take the two that use it off first.
current="$(docker network inspect esg-gpt_sandbox -f '{{.Internal}}' 2>/dev/null || echo none)"
if [[ "$current" != none && "$current" != "$SANDBOX_INTERNAL" ]]; then
    dc rm -sf api executor
    docker network rm esg-gpt_sandbox > /dev/null
fi
dc up -d --wait postgres
# OpenWebUI keeps its own database (docker-compose.yml) and does not create it.
psql_q postgres "select 1 from pg_database where datname='openwebui'" | grep -q 1 \
    || dc exec -T postgres createdb -U esggpt openwebui

# --- 4. Restore (only with --restore, only into an empty database) ----------
if [[ -n "$RESTORE_DIR" ]]; then
    step "4/7 restore from $RESTORE_DIR"
    (cd "$RESTORE_DIR" && sha256sum -c --quiet SHA256SUMS)
    tables="$(psql_q esggpt "select count(*) from information_schema.tables where table_schema='public'")"
    [[ "$tables" == "0" ]] || die "database esggpt is not empty ($tables tables); --restore is for a fresh VPS"
    for db in esggpt openwebui; do
        dc exec -T postgres pg_restore -U esggpt -d "$db" --no-owner --no-privileges --clean --if-exists \
            < "$RESTORE_DIR/$db.dump"
    done
    dc up -d --wait qdrant
    for snap in "$RESTORE_DIR"/qdrant_*.snapshot; do
        c="$(basename "$snap" .snapshot)"; c="${c#qdrant_}"
        docker run --rm --network esg-gpt_default -v "$RESTORE_DIR:/in:ro" curlimages/curl:8.11.1 \
            -fsS -X POST "http://qdrant:6333/collections/$c/snapshots/upload?priority=snapshot&wait=true" \
            -F "snapshot=@/in/$(basename "$snap")" > /dev/null
        echo "qdrant $c restored"
    done
    docker volume create esg-gpt_openwebui > /dev/null
    docker run --rm -v esg-gpt_openwebui:/d -v "$RESTORE_DIR:/in:ro" alpine:3.20 \
        tar -xzf /in/openwebui_data.tgz -C /d
else
    step "4/7 restore: skipped (no --restore)"
fi

# --- 5. Migrations ----------------------------------------------------------
step "5/7 database migrations"
dc run --rm --no-deps -T api alembic upgrade head

# Grafana reads three tables and nothing else (ADR 415). Idempotent: the role
# is created once and its password follows .env on every run.
grafana_pw="$(grep -E '^GRAFANA_DB_PASSWORD=' .env | cut -d= -f2-)"
dc exec -T postgres psql -U esggpt -d esggpt -v ON_ERROR_STOP=1 -v pw="$grafana_pw" > /dev/null <<'SQL'
SELECT 'CREATE ROLE grafana_ro LOGIN' WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'grafana_ro')\gexec
ALTER ROLE grafana_ro WITH LOGIN PASSWORD :'pw';
GRANT CONNECT ON DATABASE esggpt TO grafana_ro;
GRANT USAGE ON SCHEMA public TO grafana_ro;
GRANT SELECT ON question_trace, audit_log, ops_runs TO grafana_ro;
SQL

# --- 6. Everything up -------------------------------------------------------
step "6/7 all services"
dc up -d --wait --remove-orphans
curl -fsS "$API_URL/health/ready" || die "API not ready; see: docker compose logs api"
echo

# --- 7. Cron (backups + maintenance) ---------------------------------------
step "7/7 crontab"
exec_api="docker compose --project-directory $REPO exec -T api python -m"
block="# >>> esg-gpt (managed by deploy/setup.sh)
30 3 * * * $REPO/deploy/backup/backup.sh >> $REPO/logs/backup.log 2>&1
0 5 * * 0 $REPO/deploy/backup/restore_test.sh >> $REPO/logs/restore_test.log 2>&1
0 6 2 * * $exec_api scripts.sync_indicator_catalog_from_origin >> $REPO/logs/indicator_sync.log 2>&1
*/10 * * * * $exec_api scripts.cleanup_expired_clarifications >> $REPO/logs/clarification_cleanup.log 2>&1
0 4 * * * $exec_api scripts.cleanup_stale_threads >> $REPO/logs/thread_cleanup.log 2>&1
# <<< esg-gpt"
mkdir -p logs
# Drop the old block and any hand-added line for this repo, then append the block.
{ crontab -l 2>/dev/null | sed '/^# >>> esg-gpt/,/^# <<< esg-gpt/d' | grep -vF "$REPO/" || true
  echo "$block"; } | crontab -
echo "ok"

echo
echo "Done. API: $API_URL (internal); the public site and API go through the edge profile"
echo "Firewall: only 22 (and 80/443 once nginx is in) should be open; Docker needs ufw-docker."
[[ "$(psql_q esggpt 'select count(*) from indicator_catalog' 2>/dev/null || echo 0)" != "0" ]] \
    || echo "Empty database: restore a backup (--restore) or seed + ingest (scripts/seed_*.py, make ingest)."
