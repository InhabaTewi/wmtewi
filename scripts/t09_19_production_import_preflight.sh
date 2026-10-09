#!/usr/bin/env bash
set -euo pipefail

usage() {
    echo "Usage: $0 --backup BACKUP_DIRECTORY" >&2
}

backup_dir=""
while [[ $# -gt 0 ]]; do
    case "$1" in
        --backup) backup_dir="$2"; shift 2 ;;
        *) usage; exit 2 ;;
    esac
done
if [[ -z "$backup_dir" ]]; then
    usage
    exit 2
fi

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ENV_FILE="${INABA_ENV_FILE:-/etc/inaba/inaba.env}"
POSTGRES_CONTAINER="${INABA_POSTGRES_CONTAINER:-inaba-postgres}"
NEO4J_CONTAINER="${T09_19_NEO4J_CONTAINER:-inaba-neo4j-t09-18-candidate}"
NEO4J_PASSWORD_FILE="${T09_19_NEO4J_PASSWORD_FILE:-/mnt/data/inaba-t09-16e/neo4j-candidate/neo4j-password}"

env_value() {
    sed -n "s/^$1=//p" "$ENV_FILE" | tail -n 1
}

if [[ ! -r "$ENV_FILE" ]]; then
    echo "Production environment file is unavailable" >&2
    exit 1
fi
POSTGRES_USER="$(env_value POSTGRES_USER)"
POSTGRES_DB="$(env_value POSTGRES_DB)"
if [[ -z "$POSTGRES_USER" || -z "$POSTGRES_DB" ]]; then
    echo "Production database identity is incomplete" >&2
    exit 1
fi

bash <(tr -d '\r' < "$PROJECT_ROOT/scripts/verify_backup.sh") "$backup_dir" >/dev/null
podman exec "$POSTGRES_CONTAINER" pg_isready -U "$POSTGRES_USER" -d "$POSTGRES_DB" >/dev/null
revision="$(podman exec "$POSTGRES_CONTAINER" psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Atqc 'SELECT version_num FROM alembic_version')"
counts="$(podman exec "$POSTGRES_CONTAINER" psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Atqc "SELECT count(*) FROM character_cards; SELECT count(*) FROM memory_atoms; SELECT count(*) FROM sessions; SELECT count(*) FROM messages")"
if [[ "$(podman inspect --format '{{.State.Running}}' "$NEO4J_CONTAINER")" != "true" ]]; then
    echo "Managed Neo4j candidate is not running" >&2
    exit 1
fi
if [[ ! -f "$NEO4J_PASSWORD_FILE" || "$(stat -c '%a' "$NEO4J_PASSWORD_FILE")" != "600" ]]; then
    echo "Managed Neo4j credential file is not root-only" >&2
    exit 1
fi
if ! podman port "$NEO4J_CONTAINER" | grep -q '^7687/tcp -> 127.0.0.1:'; then
    echo "Managed Neo4j is not loopback-only" >&2
    exit 1
fi
ready="$(curl --noproxy '*' --connect-timeout 3 --max-time 8 -sS -o /dev/null -w '%{http_code}' https://wmtewi.space/tewi/health/ready)"
if [[ "$ready" != "200" ]]; then
    echo "Public Core readiness is not healthy" >&2
    exit 1
fi

printf 'production_preflight=PASS backup=verified revision=%s cards=%s memory_atoms=%s sessions=%s messages=%s public_ready=%s\n' \
    "$revision" $(printf '%s\n' "$counts") "$ready"