#!/usr/bin/env bash
# Restore a backup into a THROWAWAY stack and check it against the backup's
# MANIFEST. Never touches the live containers or volumes.
#
#   deploy/backup/restore_test.sh                 # latest backup
#   deploy/backup/restore_test.sh <backup_dir>
#
# Exit 0 = every Postgres row count and every Qdrant point count matches.
set -euo pipefail

BACKUP_ROOT="${BACKUP_ROOT:-$HOME/backups/esg-gpt}"
src="${1:-$(ls -d "$BACKUP_ROOT"/*Z | sort | tail -1)}"
src="$(cd "$src" && pwd)"
CURL_IMAGE="curlimages/curl:8.11.1"
PG_IMAGE="postgres:17-alpine"
QDRANT_IMAGE="qdrant/qdrant:v1.18.2"   # same pin as docker-compose.yml
tag="esg-restore-test-$$"
net="$tag-net"; pg="$tag-pg"; qd="$tag-qdrant"

COMPOSE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"

# The throwaway containers go; the result is written to the LIVE database's
# ops_runs, where Grafana alerts when no passing run is recent (ADR 415).
cleanup() {
    local rc=$? ok=false
    (( rc == 0 )) && ok=true
    docker rm -f "$pg" "$qd" > /dev/null 2>&1 || true; docker network rm "$net" > /dev/null 2>&1 || true
    docker compose --project-directory "$COMPOSE_DIR" exec -T postgres psql -U esggpt -d esggpt -Atc \
        "insert into ops_runs (job, ok, detail) values ('restore_test', $ok, 'exit $rc $(basename "$src")')" \
        > /dev/null 2>&1 || echo "could not record the run in ops_runs"
}
trap cleanup EXIT
log() { echo "[$(date -u +%H:%M:%S)] $*"; }

log "restoring $src"
(cd "$src" && sha256sum -c --quiet SHA256SUMS)
tar -tzf "$src/openwebui_data.tgz" > /dev/null

docker network create "$net" > /dev/null
docker run -d --name "$pg" --network "$net" -e POSTGRES_USER=esggpt \
    -e POSTGRES_PASSWORD=restore-test -e POSTGRES_DB=esggpt "$PG_IMAGE" > /dev/null
docker run -d --name "$qd" --network "$net" "$QDRANT_IMAGE" > /dev/null

until docker exec "$pg" pg_isready -U esggpt -d esggpt > /dev/null 2>&1; do sleep 1; done
sleep 2   # pg_isready answers during the init restart; give the final server a moment
until docker exec "$pg" pg_isready -U esggpt -d esggpt > /dev/null 2>&1; do sleep 1; done

docker exec "$pg" createdb -U esggpt openwebui
for db in esggpt openwebui; do
    log "pg_restore $db"
    docker exec -i "$pg" pg_restore -U esggpt -d "$db" --no-owner --no-privileges --exit-on-error < "$src/$db.dump"
done

curl_net() { docker run --rm --network "$net" -v "$src:/in:ro" "$CURL_IMAGE" -fsS "$@"; }
until curl_net "http://$qd:6333/readyz" > /dev/null 2>&1; do sleep 1; done

fail=0
while read -r kind name expected; do
    case "$kind" in
        pg)
            db="${name%%.*}"; t="${name#*.}"
            got="$(docker exec "$pg" psql -U esggpt -d "$db" -Atc "select count(*) from \"$t\"")" ;;
        qdrant)
            curl_net -X POST "http://$qd:6333/collections/$name/snapshots/upload?priority=snapshot&wait=true" \
                -F "snapshot=@/in/qdrant_$name.snapshot" > /dev/null
            got="$(curl_net -X POST -H 'Content-Type: application/json' -d '{"exact":true}' \
                "http://$qd:6333/collections/$name/points/count" \
                | python3 -c 'import json,sys; print(json.load(sys.stdin)["result"]["count"])')" ;;
    esac
    if [[ "$got" == "$expected" ]]; then status=ok; else status=MISMATCH; fail=1; fi
    printf '%-8s %-45s expected=%-8s got=%-8s %s\n' "$kind" "$name" "$expected" "$got" "$status"
done < "$src/MANIFEST"

if (( fail )); then log "RESTORE TEST FAILED"; exit 1; fi
log "restore test passed"
