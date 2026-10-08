#!/usr/bin/env bash
set -euo pipefail

NAME="${T09_18_NEO4J_NAME:-inaba-neo4j-t09-18-candidate}"
IMAGE="${T09_18_NEO4J_IMAGE:-localhost/5-community:latest}"
ROOT="${T09_18_NEO4J_ROOT:-/mnt/data/inaba-t09-16e/neo4j-candidate}"
PORT="${T09_18_NEO4J_PORT:-17687}"
PASSWORD_FILE="$ROOT/neo4j-password"
ENV_FILE="$ROOT/neo4j.env"
DATA_DIR="$ROOT/data"

if ! [[ "$PORT" =~ ^[0-9]+$ ]]; then
    echo "Neo4j candidate port is invalid" >&2
    exit 1
fi
if ! podman image exists "$IMAGE"; then
    echo "Neo4j candidate image is unavailable" >&2
    exit 1
fi
if podman container exists "$NAME"; then
    if [[ "$(podman inspect --format '{{.State.Running}}' "$NAME")" != "true" ]]; then
        podman start "$NAME" >/dev/null
    fi
    echo "Neo4j candidate: running"
    exit 0
fi
if ss -lnt | grep -qE ":${PORT}\\b"; then
    echo "Neo4j candidate port is already in use" >&2
    exit 1
fi

umask 077
mkdir -p "$ROOT" "$DATA_DIR"
chmod 700 "$ROOT" "$DATA_DIR"
chown 7474:7474 "$DATA_DIR"
if [[ ! -f "$PASSWORD_FILE" ]]; then
    openssl rand -hex 32 > "$PASSWORD_FILE"
fi
chmod 600 "$PASSWORD_FILE"
password="$(<"$PASSWORD_FILE")"
printf 'NEO4J_AUTH=neo4j/%s\n' "$password" > "$ENV_FILE"
chmod 600 "$ENV_FILE"
unset password

podman run --detach --name "$NAME" \
    --env-file "$ENV_FILE" \
    --volume "$DATA_DIR:/data" \
    --publish "127.0.0.1:${PORT}:7687" \
    "$IMAGE" >/dev/null
echo "Neo4j candidate: started loopback-only with data-disk storage"