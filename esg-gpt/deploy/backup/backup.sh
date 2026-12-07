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

# --- Postgres -------------------------------------------------------------
log "pg_dump esggpt"
dc exec -T postgres pg_dump -U esggpt -Fc --exclude-table-data='checkpoint*' esggpt \
    > "$tmp/esggpt.dump"
log "pg_dump openwebui"
dc exec -T postgres pg_dump -U esggpt -Fc openwebui > "$tmp/openwebui.dump"

# Row counts at backup time: restore_test.sh compares against these.
for db in esggpt openwebui; do
    tables="$(psql_q "$db" "select table_name from information_schema.tables
        where table_schema='public' and table_type='BASE TABLE'
        and table_name not like 'checkpoint%' order by 1")"
    for t in $tables; do
        echo "pg $db.$t $(psql_q "$db" "select count(*) from \"$t\"")" >> "$tmp/MANIFEST"
    done
done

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
