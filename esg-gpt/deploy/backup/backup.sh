#!/usr/bin/env bash
# Nightly backup of the ESG-GPT data services. Fase 6.6 (IMPLEMENTATION_PLAN.md).
# Run from the host crontab; restore is exercised by restore_test.sh.
#
# What is backed up, and what is not:
#   - Postgres "esggpt": everything EXCEPT the rows of the LangGraph checkpoint
#     tables (session state with a 30-min TTL, ~2.5 GB). Their schema is kept.
#   - Postgres "openwebui": users, chats, the Pipe Function config.
#   - Qdrant: one snapshot per collection (the corpus took paid embeddings to build).
#   - OpenWebUI data volume, minus cache/ (re-downloadable models).
#   - Redis: not backed up. It is a 24h cache; Postgres holds the 7d copy.
#
# Every service is reached through the compose network, never a host port, so
# this keeps working once compose.prod.yml removes the published ports.
set -euo pipefail

COMPOSE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
BACKUP_ROOT="${BACKUP_ROOT:-$HOME/backups/esg-gpt}"
RETENTION_DAYS="${RETENTION_DAYS:-7}"
NETWORK="esg-gpt_default"
CURL_IMAGE="curlimages/curl:8.11.1"
ALPINE_IMAGE="alpine:3.20"
QDRANT="http://qdrant:6333"

stamp="$(date -u +%Y%m%dT%H%M%SZ)"
dest="$BACKUP_ROOT/$stamp"
tmp="$dest.partial"   # renamed only on success: a half-written backup never looks complete
mkdir -p "$tmp"

dc() { docker compose --project-directory "$COMPOSE_DIR" "$@"; }
psql_q() { dc exec -T postgres psql -U esggpt -d "$1" -Atc "$2"; }
curl_net() {
    docker run --rm --network "$NETWORK" -u "$(id -u):$(id -g)" -v "$tmp:/out" \
        "$CURL_IMAGE" -fsS "$@"
}
json_get() { python3 -c "import json,sys; d=json.load(sys.stdin); print($1)"; }

log() { echo "[$(date -u +%H:%M:%S)] $*"; }

# Every run leaves a row in ops_runs, ok or not; Grafana alerts when no ok row
# is recent enough (ADR 415). Never lets the record itself fail the backup.
record_run() {
    local rc=$? ok=false
    (( rc == 0 )) && ok=true
    psql_q esggpt "insert into ops_runs (job, ok, detail) values ('backup', $ok, 'exit $rc $stamp')" \
        > /dev/null 2>&1 || log "could not record the run in ops_runs"
}
trap record_run EXIT

# --- Postgres -------------------------------------------------------------
# The dump and the row counts restore_test.sh compares against must see the SAME
# moment. Counted after the dump, they disagreed whenever something wrote in
# between: on 2026-12-08 the 03:30 clarification cleanup added 2 audit rows and
# the restore test failed on an intact backup. One open transaction exports its
# snapshot; pg_dump reads through it and the counts run inside it.
dump_and_count() {
    local db="$1"; shift
    local snap n t tables
    tables="$(psql_q "$db" "select table_name from information_schema.tables
        where table_schema='public' and table_type='BASE TABLE'
        and table_name not like 'checkpoint%' order by 1")"
    coproc PG { dc exec -T postgres psql -U esggpt -d "$db" -Atq -v ON_ERROR_STOP=1; }
    echo "begin isolation level repeatable read; select pg_export_snapshot();" >&"${PG[1]}"
    read -r snap <&"${PG[0]}"
    log "pg_dump $db"
    dc exec -T postgres pg_dump -U esggpt -Fc --snapshot="$snap" "$@" "$db" > "$tmp/$db.dump"
    for t in $tables; do
        echo "select count(*) from \"$t\";" >&"${PG[1]}"
        read -r n <&"${PG[0]}"
        echo "pg $db.$t $n" >> "$tmp/MANIFEST"
    done
    echo "commit;" >&"${PG[1]}"
    exec {PG[1]}>&-
    wait "$PG_PID"
}
dump_and_count esggpt --exclude-table-data='checkpoint*'
dump_and_count openwebui

# --- Qdrant ---------------------------------------------------------------
collections="$(curl_net "$QDRANT/collections" \
    | json_get "' '.join(c['name'] for c in d['result']['collections'])")"
for c in $collections; do
    log "qdrant snapshot $c"
    snap="$(curl_net -X POST "$QDRANT/collections/$c/snapshots?wait=true" \
        | json_get "d['result']['name']")"
    curl_net -o "/out/qdrant_$c.snapshot" "$QDRANT/collections/$c/snapshots/$snap"
    curl_net -X DELETE "$QDRANT/collections/$c/snapshots/$snap?wait=true" > /dev/null
    points="$(curl_net -X POST -H 'Content-Type: application/json' -d '{"exact":true}' \
        "$QDRANT/collections/$c/points/count" | json_get "d['result']['count']")"
    echo "qdrant $c $points" >> "$tmp/MANIFEST"
done

# --- OpenWebUI volume -----------------------------------------------------
log "openwebui volume"
docker run --rm -v esg-gpt_openwebui:/d:ro -v "$tmp:/out" "$ALPINE_IMAGE" sh -c \
    "tar -czf /out/openwebui_data.tgz --exclude=./cache -C /d . && chown $(id -u):$(id -g) /out/openwebui_data.tgz"

# --- Seal, publish, prune -------------------------------------------------
(cd "$tmp" && sha256sum -- *.dump *.snapshot *.tgz MANIFEST > SHA256SUMS)
mv "$tmp" "$dest"
log "done: $dest ($(du -sh "$dest" | cut -f1))"

find "$BACKUP_ROOT" -mindepth 1 -maxdepth 1 -type d -name '*Z' -mtime +"$RETENTION_DAYS" \
    -exec rm -rf {} +
find "$BACKUP_ROOT" -mindepth 1 -maxdepth 1 -type d -name '*.partial' -mtime +1 \
    -exec rm -rf {} +
