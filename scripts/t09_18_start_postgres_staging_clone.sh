#!/usr/bin/env bash
set -euo pipefail

NAME="${T09_18_POSTGRES_NAME:-inaba-postgres-t09-18-staging}"
IMAGE="${T09_18_POSTGRES_IMAGE:-localhost/pg17:latest}"
ROOT="${T09_18_POSTGRES_ROOT:-/mnt/data/inaba-t09-16e/staging/postgres-t09-18}"
PORT="${T09_18_POSTGRES_PORT:-15432}"
BACKUP_DIR="${T09_18_BACKUP_DIR:-/mnt/data/inaba-t09-16e/backups/20261008-190656}"
USER_NAME="${T09_18_POSTGRES_USER:-inaba_staging}"
DATABASE_NAME="${T09_18_POSTGRES_DATABASE:-inaba_staging}"
PASSWORD_FILE="$ROOT/postgres-password"
DATA_DIR="$ROOT/data"
PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

upgrade_schema() {
    local staging_password
    staging_password="$(<"$PASSWORD_FILE")"
    APP_ENV=test DATABASE_URL="postgresql+psycopg://${USER_NAME}:${staging_password}@127.0.0.1:${PORT}/${DATABASE_NAME}" \
        PYTHONPATH="$PROJECT_ROOT" python3 -m alembic upgrade head >/dev/null
    unset staging_password
}

if [[ "$DATABASE_NAME" == "inaba" || ! "$DATABASE_NAME" =~ ^[A-Za-z_][A-Za-z0-9_]*$ ]]; then
    echo "Staging database name is invalid" >&2
    exit 1
fi
if [[ ! -f "$BACKUP_DIR/postgres/database.dump" || ! -f "$BACKUP_DIR/checksums.sha256" ]]; then
    echo "Verified backup is unavailable" >&2
    exit 1
fi
if ! podman image exists "$IMAGE"; then
    echo "PostgreSQL staging image is unavailable" >&2
    exit 1
fi
if podman container exists "$NAME"; then
    if [[ "$(podman inspect --format '{{.State.Running}}' "$NAME")" != "true" ]]; then
        podman start "$NAME" >/dev/null
    fi
    upgrade_schema
    echo "PostgreSQL staging clone: running"
    exit 0
fi
if ss -lnt | grep -qE ":${PORT}\\b"; then
    echo "PostgreSQL staging port is already in use" >&2
    exit 1
fi

(
    cd "$BACKUP_DIR"
    sha256sum -c checksums.sha256 >/dev/null
)
umask 077
mkdir -p "$ROOT" "$DATA_DIR"
chmod 700 "$ROOT" "$DATA_DIR"
if [[ ! -f "$PASSWORD_FILE" ]]; then
    openssl rand -base64 32 > "$PASSWORD_FILE"
fi
chmod 600 "$PASSWORD_FILE"
podman run --detach --name "$NAME" \
    --env "POSTGRES_USER=$USER_NAME" \
    --env "POSTGRES_DB=$DATABASE_NAME" \
    --env "POSTGRES_PASSWORD_FILE=/run/secrets/postgres-password" \
    --volume "$PASSWORD_FILE:/run/secrets/postgres-password:ro" \
    --volume "$DATA_DIR:/var/lib/postgresql/data" \
    --publish "127.0.0.1:${PORT}:5432" \
    "$IMAGE" >/dev/null
for _ in {1..90}; do
    if podman exec "$NAME" pg_isready -U "$USER_NAME" -d "$DATABASE_NAME" >/dev/null 2>&1; then
        podman exec -i "$NAME" pg_restore -U "$USER_NAME" -d "$DATABASE_NAME" --exit-on-error --no-owner --no-privileges < "$BACKUP_DIR/postgres/database.dump"
        upgrade_schema
        echo "PostgreSQL staging clone: restored from verified backup"
        exit 0
    fi
    sleep 1
done
echo "PostgreSQL staging clone did not become ready" >&2
exit 1