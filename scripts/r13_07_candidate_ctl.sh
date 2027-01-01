#!/usr/bin/env bash
set -Eeuo pipefail
IFS=$'\n\t'
umask 077

usage() {
    cat <<'EOF'
Usage:
  r13_07_candidate_ctl.sh ACTION --target r13-07-candidate --config PRIVATE_CONFIG [OPTIONS]

Actions: status, backup, verify-backup, build, canary, stop-canary, promote, rollback
Options:
  --backup-dir DIR             Explicit child directory of the configured backup root
  --features disabled|gte|enabled
                               Feature gates: both off, GTE only, or GTE plus background work
  --restore-container NAME     Exact preserved R13-07 Core container for rollback
  --dry-run                    Validate and print intended actions without changing state
EOF
}

die() {
    printf 'ERROR: %s\n' "$*" >&2
    exit 1
}

handle_exit() {
    local exit_status=$?
    if [[ "$exit_status" -ne 0 && -n "$PROMOTE_PREVIOUS" ]]; then
        set +e
        if podman container exists "$CORE_CONTAINER"; then
            podman stop --time 5 "$CORE_CONTAINER" >/dev/null
            local failed_name="${CORE_CONTAINER}-failed-$(date -u +%Y%m%d%H%M%S)-$$"
            podman rename "$CORE_CONTAINER" "$failed_name"
        fi
        if podman container exists "$PROMOTE_PREVIOUS"; then
            podman rename "$PROMOTE_PREVIOUS" "$CORE_CONTAINER"
            podman start "$CORE_CONTAINER" >/dev/null
            if wait_core_ready "$CORE_PORT" >/dev/null; then
                printf 'PROMOTION_AUTO_ROLLBACK=READY\n' >&2
            else
                printf 'PROMOTION_AUTO_ROLLBACK=NOT_READY\n' >&2
            fi
        fi
    elif [[ "$exit_status" -ne 0 && -n "$ROLLBACK_CURRENT" ]]; then
        set +e
        if podman container exists "$CORE_CONTAINER"; then
            podman stop --time 5 "$CORE_CONTAINER" >/dev/null
            local failed_name="${CORE_CONTAINER}-failed-rollback-$(date -u +%Y%m%d%H%M%S)-$$"
            podman rename "$CORE_CONTAINER" "$failed_name"
        fi
        if podman container exists "$ROLLBACK_CURRENT"; then
            podman rename "$ROLLBACK_CURRENT" "$CORE_CONTAINER"
            podman start "$CORE_CONTAINER" >/dev/null
            if wait_core_ready "$CORE_PORT" >/dev/null; then
                printf 'ROLLBACK_RECOVERY=READY\n' >&2
            else
                printf 'ROLLBACK_RECOVERY=NOT_READY\n' >&2
            fi
        fi
        set -e
    fi
    if [[ -n "$ACTIVE_RUNTIME_DIR" && -d "$ACTIVE_RUNTIME_DIR" && ! -L "$ACTIVE_RUNTIME_DIR" ]]; then
        case "$ACTIVE_RUNTIME_DIR" in
            "$BACKUP_DIR"/runtime-*) rm -rf -- "$ACTIVE_RUNTIME_DIR" ;;
            *) printf 'ERROR: refusing to remove an unexpected runtime directory\n' >&2 ;;
        esac
    fi
    exit "$exit_status"
}

ACTION="${1:-}"
[[ -n "$ACTION" ]] || { usage >&2; exit 2; }
if [[ "$ACTION" == "-h" || "$ACTION" == "--help" ]]; then
    usage
    exit 0
fi
shift
TARGET=""
CONFIG=""
BACKUP_DIR=""
FEATURES="disabled"
RESTORE_CONTAINER=""
DRY_RUN=0
PROMOTE_PREVIOUS=""
ROLLBACK_CURRENT=""
ACTIVE_RUNTIME_DIR=""

while (($#)); do
    case "$1" in
        --target) (($# >= 2)) || die "--target requires a value"; TARGET="$2"; shift 2 ;;
        --config) (($# >= 2)) || die "--config requires a value"; CONFIG="$2"; shift 2 ;;
        --backup-dir) (($# >= 2)) || die "--backup-dir requires a value"; BACKUP_DIR="$2"; shift 2 ;;
        --features) (($# >= 2)) || die "--features requires a value"; FEATURES="$2"; shift 2 ;;
        --restore-container) (($# >= 2)) || die "--restore-container requires a value"; RESTORE_CONTAINER="$2"; shift 2 ;;
        --dry-run) DRY_RUN=1; shift ;;
        -h|--help) usage; exit 0 ;;
        *) die "unknown option: $1" ;;
    esac
done

case "$ACTION" in
    status|backup|verify-backup|build|canary|stop-canary|promote|rollback) ;;
    *) usage >&2; die "unsupported action: $ACTION" ;;
esac
[[ "$TARGET" == "r13-07-candidate" ]] || die "an explicit R13-07 candidate target is required"
[[ -n "$CONFIG" && -f "$CONFIG" && ! -L "$CONFIG" ]] || die "a private, regular config file is required"
[[ "$(stat -c '%u' "$CONFIG")" == "0" ]] || die "config file must be owned by root"
case "$(stat -c '%a' "$CONFIG")" in 400|600) ;; *) die "config file permissions must be 0400 or 0600" ;; esac
[[ "$EUID" -eq 0 ]] || die "run this control tool as root"

# shellcheck source=/dev/null
source "$CONFIG"
trap handle_exit EXIT

[[ "${R13_07_TARGET:-}" == "$TARGET" ]] || die "target does not match the private config"
[[ "${R13_07_CORE_CONTAINER:-}" == "inaba-core-r13-07" ]] || die "unexpected Core container identity"
[[ "${R13_07_PG_CONTAINER:-}" == "inaba-r13-07-pg" ]] || die "unexpected database container identity"
[[ "${R13_07_NETWORK:-}" == "wmtewi-r13-07-test" ]] || die "unexpected candidate network"
[[ "${R13_07_CORE_PORT:-}" == "25226" && "${R13_07_CANARY_PORT:-}" == "25228" ]] || die "unexpected loopback ports"
[[ "${R13_07_BACKUP_ROOT:-}" == */r13-07-aliyun-01-b ]] || die "backup root is not R13-07-B scoped"
[[ "${R13_07_NGINX_CONFIG:-}" == */r13-07-cloud/config/nginx-r13-07.conf ]] || die "Nginx config is not R13-07 scoped"
[[ "${R13_07_WEB_ROOT:-}" == */r13-07-cloud/web-static ]] || die "Web root is not R13-07 scoped"
[[ -f "$R13_07_NGINX_CONFIG" && ! -L "$R13_07_NGINX_CONFIG" ]] || die "candidate Nginx config is unavailable"
[[ -d "$R13_07_WEB_ROOT" && ! -L "$R13_07_WEB_ROOT" ]] || die "candidate Web static directory is unavailable"
[[ "$FEATURES" == "disabled" || "$FEATURES" == "gte" || "$FEATURES" == "enabled" ]] \
    || die "features must be disabled, gte, or enabled"

CORE_CONTAINER="$R13_07_CORE_CONTAINER"
PG_CONTAINER="$R13_07_PG_CONTAINER"
NETWORK="$R13_07_NETWORK"
CORE_PORT="$R13_07_CORE_PORT"
CANARY_PORT="$R13_07_CANARY_PORT"
BACKUP_ROOT="$(realpath -m -- "$R13_07_BACKUP_ROOT")"
NGINX_CONFIG="$(realpath -e -- "$R13_07_NGINX_CONFIG")"
WEB_ROOT="$(realpath -e -- "$R13_07_WEB_ROOT")"

container_exists() {
    podman container exists "$1"
}

require_candidate_core() {
    container_exists "$CORE_CONTAINER" || die "candidate Core container is missing"
    podman inspect "$CORE_CONTAINER" | jq -e \
        --arg network "$NETWORK" \
        --arg image_prefix "localhost/inaba-core-r13-07:" \
        '.[0] | (.ImageName | startswith($image_prefix)) and
         (.NetworkSettings.Networks | keys == [$network]) and
         (.HostConfig.Privileged == false) and
         ([.Mounts[] | select(.Destination == "/run/inaba/worker-bootstrap.token" or .Destination == "/run/wmtewi-embedding") | .Destination] | sort == ["/run/inaba/worker-bootstrap.token", "/run/wmtewi-embedding"]) and
         ([.Mounts[] | select(.Destination == "/run/inaba/worker-bootstrap.token" or .Destination == "/run/wmtewi-embedding") | .RW] | all(. == false))' \
        >/dev/null || die "candidate Core identity, network, or read-only mounts do not match"
    [[ "$(podman port "$CORE_CONTAINER" 8080/tcp)" == "127.0.0.1:$CORE_PORT" ]] \
        || die "candidate Core is not bound to its expected loopback port"
}

require_candidate_pg() {
    container_exists "$PG_CONTAINER" || die "candidate PostgreSQL container is missing"
    podman inspect "$PG_CONTAINER" | jq -e \
        --arg network "$NETWORK" \
        '.[0] | (.NetworkSettings.Networks | keys == [$network]) and
         ([.Mounts[] | select(.Destination == "/var/lib/postgresql/data" and .Type == "volume" and .RW)] | length == 1)' \
        >/dev/null || die "candidate PostgreSQL identity or data volume does not match"
}

require_backup_dir() {
    [[ -n "$BACKUP_DIR" ]] || die "--backup-dir is required"
    local resolved
    resolved="$(realpath -m -- "$BACKUP_DIR")"
    [[ "$resolved" == "$BACKUP_ROOT/"* && "$resolved" != "$BACKUP_ROOT/" ]] \
        || die "backup directory must be a child of the configured R13-07-B backup root"
    BACKUP_DIR="$resolved"
}

require_verified_backup() {
    require_backup_dir
    [[ -f "$BACKUP_DIR/READY" && -f "$BACKUP_DIR/VERIFIED" && -f "$BACKUP_DIR/SHA256SUMS" ]] \
        || die "a complete, restore-verified backup is required"
    (cd "$BACKUP_DIR" && sha256sum --check --quiet SHA256SUMS) \
        || die "backup checksum verification failed"
}

read_core_env() {
    local source_container="$1" destination="$2"
    podman inspect "$source_container" > "$destination/core.inspect.json"
    chmod 600 "$destination/core.inspect.json"
    jq -e '.[0].Config.Env | map(split("=")[0]) | length == (unique | length)' \
        "$destination/core.inspect.json" >/dev/null || die "Core environment contains duplicate keys"
    jq -r '.[0].Config.Env[]' "$destination/core.inspect.json" > "$destination/all.env"
    chmod 600 "$destination/all.env"
}

write_runtime_env() {
    local source_container="$1" destination="$2" role="$3" features="$4" revision="$5"
    local stamp secret_key secret_file secret_name
    local -a secret_keys=() secret_args=() mount_entries=() mount_args=()
    stamp="$(date -u +%Y%m%dT%H%M%SZ)-$$"
    mkdir -m 700 -- "$destination"
    read_core_env "$source_container" "$destination"

    mapfile -t secret_keys < <(
        jq -r '.[0].Config.Env[] | split("=")[0] |
          select(test("(_TOKEN|_SECRET|_API_KEY|_PASSWORD)$") or . == "DATABASE_URL")' \
          "$destination/core.inspect.json"
    )
    ((${#secret_keys[@]} > 0)) || die "no configured secret environment values were found"

    for secret_key in "${secret_keys[@]}"; do
        secret_file="$destination/$secret_key.secret"
        jq -er --arg key "$secret_key" \
            '.[0].Config.Env[] | select(startswith($key + "=")) | sub("^[^=]*="; "") | select(index("\n") == null)' \
            "$destination/core.inspect.json" > "$secret_file" || die "could not isolate a configured secret"
        truncate -s -1 "$secret_file"
        [[ -s "$secret_file" ]] || die "configured secret environment value is empty"
        chmod 600 "$secret_file"
        secret_name="r13-07-${revision:0:8}-${role}-${secret_key}-${stamp}"
        podman secret create "$secret_name" "$secret_file" >/dev/null
        secret_args+=(--secret "$secret_name,type=env,target=$secret_key")
    done

    awk -F= '
        $1 !~ /(_TOKEN|_SECRET|_API_KEY|_PASSWORD)$/ && $1 != "DATABASE_URL" &&
        $1 != "PERSONAL_GTE_ENABLED" && $1 != "PERSONAL_BACKGROUND_WORK_ENABLED" &&
        $1 != "LOCAL_JOB_CLAIM_TIMEOUT_SECONDS" {print}
    ' "$destination/all.env" > "$destination/runtime.env"
    if [[ "$features" == "enabled" ]]; then
        printf '%s\n' \
            'PERSONAL_GTE_ENABLED=true' \
            'PERSONAL_BACKGROUND_WORK_ENABLED=true' \
            'LOCAL_JOB_CLAIM_TIMEOUT_SECONDS=30' >> "$destination/runtime.env"
    elif [[ "$features" == "gte" ]]; then
        printf '%s\n' \
            'PERSONAL_GTE_ENABLED=true' \
            'PERSONAL_BACKGROUND_WORK_ENABLED=false' >> "$destination/runtime.env"
    else
        printf '%s\n' \
            'PERSONAL_GTE_ENABLED=false' \
            'PERSONAL_BACKGROUND_WORK_ENABLED=false' >> "$destination/runtime.env"
    fi
    chmod 600 "$destination/runtime.env"

    mapfile -t mount_entries < <(
        jq -r '.[0].Mounts[] |
          select(.Destination == "/run/inaba/worker-bootstrap.token" or .Destination == "/run/wmtewi-embedding") |
          [.Source, .Destination, (if .RW then "rw" else "ro" end)] | @tsv' \
          "$destination/core.inspect.json"
    )
    ((${#mount_entries[@]} == 2)) || die "candidate Core mount set changed"
    local source_path destination_path access
    for entry in "${mount_entries[@]}"; do
        IFS=$'\t' read -r source_path destination_path access <<< "$entry"
        [[ "$access" == "ro" ]] || die "candidate runtime mounts must remain read-only"
        [[ "$destination_path" == "/run/inaba/worker-bootstrap.token" || "$destination_path" == "/run/wmtewi-embedding" ]] \
            || die "unexpected Core mount destination"
        source_path="$(realpath -e -- "$source_path")"
        [[ "$source_path" == *r13-07* ]] || die "mount source is not scoped to R13-07"
        mount_args+=(--volume "$source_path:$destination_path:ro")
    done

    RUNTIME_ENV="$destination/runtime.env"
    RUNTIME_MOUNTS=("${mount_args[@]}")
    RUNTIME_SECRETS=("${secret_args[@]}")
}

wait_core_ready() {
    local port="$1" response=""
    for _ in {1..60}; do
        if response="$(curl --fail --silent --show-error --max-time 3 "http://127.0.0.1:$port/health/capabilities" 2>/dev/null)"; then
            if printf '%s' "$response" | jq -e \
                '.database == "ok" and .persona == "ok" and .local_llm == "ok" and .embedding == "ok" and .worker_pool == "ok"' \
                >/dev/null; then
                printf '%s\n' "$response"
                return 0
            fi
        fi
        sleep 1
    done
    return 1
}

require_candidate_source() {
    REPO_ROOT="$(git -C "$(dirname "$0")/.." rev-parse --show-toplevel)"
    [[ "$(git -C "$REPO_ROOT" branch --show-current)" == "integration/wmtewi-r13-07-aliyun-final" ]] \
        || die "source action is restricted to the R13-07 final integration branch"
    [[ -z "$(git -C "$REPO_ROOT" status --porcelain)" ]] || die "source worktree must be clean"
    REVISION="$(git -C "$REPO_ROOT" rev-parse HEAD)"
    git -C "$REPO_ROOT" merge-base --is-ancestor c99a0e737b8c1f7ac22217dfd21b322763229f21 HEAD \
        || die "source is not descended from the verified R13-07 integration baseline"
}

start_core_image() {
    local name="$1" port="$2" role="$3" features="$4" revision="$5" image="$6" source_container="$7"
    local runtime_dir
    runtime_dir="$BACKUP_DIR/runtime-$role-${revision:0:8}-$(date -u +%Y%m%dT%H%M%SZ)-$$"
    ACTIVE_RUNTIME_DIR="$runtime_dir"
    write_runtime_env "$source_container" "$runtime_dir" "$role" "$features" "$revision"
    podman run --detach \
        --name "$name" \
        --network "$NETWORK" \
        --publish "127.0.0.1:$port:8080" \
        --user 1000:1000 \
        --pids-limit 2048 \
        --shm-size 64m \
        --restart=no \
        --label "org.opencontainers.image.revision=$revision" \
        --env-file "$RUNTIME_ENV" \
        "${RUNTIME_MOUNTS[@]}" \
        "${RUNTIME_SECRETS[@]}" \
        "$image" >/dev/null || return 1
    if ! wait_core_ready "$port"; then
        printf 'ERROR: candidate Core failed readiness; container %s was preserved for diagnosis\n' "$name" >&2
        return 1
    fi
    printf 'CORE_READY=%s\n' "$name"
}

case "$ACTION" in
    status)
        require_candidate_core
        podman inspect "$CORE_CONTAINER" | jq -c '.[0] | {
          container: .Name,
          image: .ImageName,
          revision: .Config.Labels["org.opencontainers.image.revision"],
          host_port: .HostConfig.PortBindings["8080/tcp"][0].HostPort,
          network: (.NetworkSettings.Networks | keys[0]),
          feature_gates: ([.Config.Env[] | select(startswith("PERSONAL_GTE_ENABLED=") or startswith("PERSONAL_BACKGROUND_WORK_ENABLED=") or startswith("LOCAL_JOB_CLAIM_TIMEOUT_SECONDS="))])
        }'
        curl --fail --silent --show-error --max-time 10 "http://127.0.0.1:$CORE_PORT/health/capabilities"
        ;;
    backup)
        require_candidate_core
        require_candidate_pg
        require_backup_dir
        [[ ! -e "$BACKUP_DIR" ]] || die "backup directory already exists"
        if ((DRY_RUN)); then
            printf 'DRY_RUN=backup TARGET=%s CORE=%s POSTGRES=%s\n' "$TARGET" "$CORE_CONTAINER" "$PG_CONTAINER"
            exit 0
        fi
        install -d -m 700 -- "$BACKUP_ROOT"
        install -d -m 700 -- "$BACKUP_DIR"
        podman inspect "$CORE_CONTAINER" > "$BACKUP_DIR/core.inspect.json"
        podman inspect "$PG_CONTAINER" > "$BACKUP_DIR/postgres.inspect.json"
        chmod 600 "$BACKUP_DIR/core.inspect.json" "$BACKUP_DIR/postgres.inspect.json"
        jq -r '.[0].Config.Env[]' "$BACKUP_DIR/core.inspect.json" > "$BACKUP_DIR/core.env"
        chmod 600 "$BACKUP_DIR/core.env"
        CORE_IMAGE="$(jq -r '.[0].ImageName' "$BACKUP_DIR/core.inspect.json")"
        PG_IMAGE="$(jq -r '.[0].ImageName' "$BACKUP_DIR/postgres.inspect.json")"
        podman save --format oci-archive --output "$BACKUP_DIR/core-image.oci" "$CORE_IMAGE"
        podman save --format oci-archive --output "$BACKUP_DIR/postgres-image.oci" "$PG_IMAGE"
        podman exec "$PG_CONTAINER" sh -c 'pg_dumpall --no-role-passwords --username "$POSTGRES_USER"' |
            gzip -c > "$BACKUP_DIR/postgres.sql.gz"
        nginx -t -c "$NGINX_CONFIG" >/dev/null
        cp --preserve=mode,timestamps -- "$NGINX_CONFIG" "$BACKUP_DIR/nginx-r13-07.conf"
        chmod 600 "$BACKUP_DIR/nginx-r13-07.conf"
        tar -C "$(dirname "$WEB_ROOT")" -czf "$BACKUP_DIR/web-static.tar.gz" "$(basename "$WEB_ROOT")"
        DB_NAME="$(jq -r '.[0].Config.Env[] | select(startswith("POSTGRES_DB=")) | sub("^POSTGRES_DB="; "")' \
            "$BACKUP_DIR/postgres.inspect.json")"
        DB_REVISION="$(podman exec "$PG_CONTAINER" sh -c \
            'psql -X -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Atc "SELECT version_num FROM alembic_version LIMIT 1"')"
        VECTOR_VERSION="$(podman exec "$PG_CONTAINER" sh -c \
            'psql -X -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Atc "SELECT extversion FROM pg_extension WHERE extname='\''vector'\''"')"
        [[ "$DB_REVISION" == "20270102_0042" && "$VECTOR_VERSION" == "1.0.0" ]] \
            || die "candidate database revision or pgvector version is unexpected"
        jq -n \
            --arg created_at "$(date -u +%Y-%m-%dT%H:%M:%SZ)" \
            --arg core_image "$CORE_IMAGE" \
            --arg core_revision "$(jq -r '.[0].Config.Labels["org.opencontainers.image.revision"]' "$BACKUP_DIR/core.inspect.json")" \
            --arg pg_image "$PG_IMAGE" \
            --arg database "$DB_NAME" \
            --arg database_revision "$DB_REVISION" \
            --arg vector_version "$VECTOR_VERSION" \
            '{created_at:$created_at, core_image:$core_image, core_revision:$core_revision,
              postgres_image:$pg_image, database:$database, database_revision:$database_revision,
              vector_version:$vector_version}' > "$BACKUP_DIR/manifest.json"
        chmod 600 "$BACKUP_DIR/manifest.json"
        (
            cd "$BACKUP_DIR"
            sha256sum core.inspect.json postgres.inspect.json core.env core-image.oci postgres-image.oci \
                postgres.sql.gz nginx-r13-07.conf web-static.tar.gz manifest.json > SHA256SUMS
        )
        chmod 600 "$BACKUP_DIR/SHA256SUMS"
        touch "$BACKUP_DIR/READY"
        chmod 600 "$BACKUP_DIR/READY"
        printf 'BACKUP_READY=%s\n' "$BACKUP_DIR"
        ;;
    verify-backup)
        require_backup_dir
        [[ -f "$BACKUP_DIR/READY" && -f "$BACKUP_DIR/SHA256SUMS" ]] || die "backup is incomplete"
        if ((DRY_RUN)); then
            printf 'DRY_RUN=verify-backup TARGET=%s\n' "$TARGET"
            exit 0
        fi
        (cd "$BACKUP_DIR" && sha256sum --check SHA256SUMS)
        tar -tzf "$BACKUP_DIR/web-static.tar.gz" >/dev/null
        jq -e '.created_at != null and .core_revision != null and .database_revision != null' \
            "$BACKUP_DIR/manifest.json" >/dev/null || die "backup manifest is invalid"
        podman load --input "$BACKUP_DIR/core-image.oci" >/dev/null
        podman load --input "$BACKUP_DIR/postgres-image.oci" >/dev/null
        CORE_IMAGE="$(jq -r '.core_image' "$BACKUP_DIR/manifest.json")"
        EXPECTED_CORE_REVISION="$(jq -r '.core_revision' "$BACKUP_DIR/manifest.json")"
        [[ "$(podman image inspect "$CORE_IMAGE" | jq -r '.[0].Labels["org.opencontainers.image.revision"]')" == "$EXPECTED_CORE_REVISION" ]] \
            || die "restored Core image label does not match the snapshot"
        PG_IMAGE="$(jq -r '.postgres_image' "$BACKUP_DIR/manifest.json")"
        DB_NAME="$(jq -r '.database' "$BACKUP_DIR/manifest.json")"
        EXPECTED_REVISION="$(jq -r '.database_revision' "$BACKUP_DIR/manifest.json")"
        EXPECTED_VECTOR="$(jq -r '.vector_version' "$BACKUP_DIR/manifest.json")"
        VERIFY_NAME="r13-07-restore-check-$(date -u +%Y%m%d%H%M%S)-$$"
        container_exists "$VERIFY_NAME" && die "restore-check container name already exists"
        podman run --detach \
            --name "$VERIFY_NAME" \
            --network none \
            --tmpfs /var/lib/postgresql/data:rw,size=512m,mode=700 \
            --env POSTGRES_USER=postgres \
            --env POSTGRES_DB=postgres \
            --env POSTGRES_HOST_AUTH_METHOD=trust \
            "$PG_IMAGE" > /dev/null
        READY=0
        for _ in {1..60}; do
            if podman exec "$VERIFY_NAME" pg_isready -U postgres -d postgres >/dev/null 2>&1; then
                READY=1
                break
            fi
            sleep 1
        done
        [[ "$READY" == "1" ]] || die "isolated PostgreSQL restore-check did not start; preserved as $VERIFY_NAME"
        gzip -dc "$BACKUP_DIR/postgres.sql.gz" |
            podman exec -i "$VERIFY_NAME" psql -X -U postgres -d postgres -v ON_ERROR_STOP=1 >/dev/null
        RESTORED_REVISION="$(podman exec "$VERIFY_NAME" psql -X -U postgres -d "$DB_NAME" -Atc \
            'SELECT version_num FROM alembic_version LIMIT 1')"
        RESTORED_VECTOR="$(podman exec "$VERIFY_NAME" psql -X -U postgres -d "$DB_NAME" -Atc \
            "SELECT extversion FROM pg_extension WHERE extname='vector'")"
        [[ "$RESTORED_REVISION" == "$EXPECTED_REVISION" && "$RESTORED_VECTOR" == "$EXPECTED_VECTOR" ]] \
            || die "restored database metadata does not match the snapshot"
        podman stop --time 5 "$VERIFY_NAME" >/dev/null
        podman rm "$VERIFY_NAME" >/dev/null
        touch "$BACKUP_DIR/VERIFIED"
        chmod 600 "$BACKUP_DIR/VERIFIED"
        printf 'RESTORE_VERIFIED=revision:%s pgvector:%s\n' "$RESTORED_REVISION" "$RESTORED_VECTOR"
        ;;
    build)
        require_candidate_source
        IMAGE="localhost/inaba-core-r13-07:${REVISION:0:8}"
        if ((DRY_RUN)); then
            printf 'DRY_RUN=build revision=%s image=%s\n' "$REVISION" "$IMAGE"
            exit 0
        fi
        podman build --pull=never \
            --label "org.opencontainers.image.revision=$REVISION" \
            --tag "$IMAGE" \
            --file "$REPO_ROOT/Containerfile" "$REPO_ROOT"
        [[ "$(podman image inspect "$IMAGE" | jq -r '.[0].Labels["org.opencontainers.image.revision"]')" == "$REVISION" ]] \
            || die "built Core image revision label does not match source"
        printf 'CORE_IMAGE_BUILT=%s\n' "$IMAGE"
        ;;
    canary)
        require_candidate_core
        require_verified_backup
        require_candidate_source
        IMAGE="localhost/inaba-core-r13-07:${REVISION:0:8}"
        [[ "$(podman image inspect "$IMAGE" | jq -r '.[0].Labels["org.opencontainers.image.revision"]')" == "$REVISION" ]] \
            || die "matching candidate Core image is not built"
        CANARY_NAME="${CORE_CONTAINER}-canary-${REVISION:0:8}"
        if container_exists "$CANARY_NAME"; then
            die "canary container already exists; inspect it or stop it explicitly"
        fi
        if ((DRY_RUN)); then
            printf 'DRY_RUN=canary revision=%s port=%s features=disabled\n' "$REVISION" "$CANARY_PORT"
            exit 0
        fi
        start_core_image "$CANARY_NAME" "$CANARY_PORT" canary disabled "$REVISION" "$IMAGE" "$CORE_CONTAINER"
        ;;
    stop-canary)
        require_candidate_source
        CANARY_NAME="${CORE_CONTAINER}-canary-${REVISION:0:8}"
        container_exists "$CANARY_NAME" || die "current revision canary container does not exist"
        if ((DRY_RUN)); then
            printf 'DRY_RUN=stop-canary container=%s\n' "$CANARY_NAME"
            exit 0
        fi
        podman stop --time 5 "$CANARY_NAME" >/dev/null
        printf 'CANARY_STOPPED=%s\n' "$CANARY_NAME"
        ;;
    promote)
        require_candidate_core
        require_verified_backup
        require_candidate_source
        IMAGE="localhost/inaba-core-r13-07:${REVISION:0:8}"
        [[ "$(podman image inspect "$IMAGE" | jq -r '.[0].Labels["org.opencontainers.image.revision"]')" == "$REVISION" ]] \
            || die "matching candidate Core image is not built"
        CURRENT_REVISION="$(podman inspect "$CORE_CONTAINER" | jq -r '.[0].Config.Labels["org.opencontainers.image.revision"]')"
        CURRENT_GTE="$(podman inspect "$CORE_CONTAINER" | jq -r '.[0].Config.Env[] | select(startswith("PERSONAL_GTE_ENABLED=")) | sub("^[^=]*="; "")')"
        CURRENT_BACKGROUND="$(podman inspect "$CORE_CONTAINER" | jq -r '.[0].Config.Env[] | select(startswith("PERSONAL_BACKGROUND_WORK_ENABLED=")) | sub("^[^=]*="; "")')"
        CURRENT_CLAIM_TIMEOUT="$(podman inspect "$CORE_CONTAINER" | jq -r '.[0].Config.Env[] | select(startswith("LOCAL_JOB_CLAIM_TIMEOUT_SECONDS=")) | sub("^[^=]*="; "")' | tail -n 1)"
        if [[ "$CURRENT_REVISION" == "$REVISION" &&
              (("$FEATURES" == "enabled" && "$CURRENT_GTE" == "true" &&
                "$CURRENT_BACKGROUND" == "true" && "$CURRENT_CLAIM_TIMEOUT" == "30") ||
               ("$FEATURES" == "gte" && "$CURRENT_GTE" == "true" &&
                "$CURRENT_BACKGROUND" == "false" &&
                ("$CURRENT_CLAIM_TIMEOUT" == "" || "$CURRENT_CLAIM_TIMEOUT" == "5")) ||
               ("$FEATURES" == "disabled" && "$CURRENT_GTE" == "false" &&
                "$CURRENT_BACKGROUND" == "false")) ]]; then
            printf 'PROMOTION_NOOP=already-running revision=%s\n' "$REVISION"
            exit 0
        fi
        PREVIOUS_NAME="${CORE_CONTAINER}-pre-${CURRENT_REVISION:0:8}-$(date -u +%Y%m%d%H%M%S)"
        container_exists "$PREVIOUS_NAME" && die "preserved-container name already exists"
        if ((DRY_RUN)); then
            printf 'DRY_RUN=promote revision=%s features=%s preserve_as=%s\n' "$REVISION" "$FEATURES" "$PREVIOUS_NAME"
            exit 0
        fi
        if ! podman stop --time 10 "$CORE_CONTAINER" >/dev/null; then
            die "candidate Core could not be stopped; no promotion was attempted"
        fi
        if ! podman rename "$CORE_CONTAINER" "$PREVIOUS_NAME"; then
            podman start "$CORE_CONTAINER" >/dev/null
            die "candidate Core could not be preserved under a new name"
        fi
        PROMOTE_PREVIOUS="$PREVIOUS_NAME"
        start_core_image "$CORE_CONTAINER" "$CORE_PORT" promote "$FEATURES" "$REVISION" "$IMAGE" "$PREVIOUS_NAME"
        printf '%s\t%s\t%s\t%s\n' "$REVISION" "$FEATURES" "$PREVIOUS_NAME" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" \
            >> "$BACKUP_DIR/deployments.tsv"
        chmod 600 "$BACKUP_DIR/deployments.tsv"
        PROMOTE_PREVIOUS=""
        printf 'PROMOTED=%s FEATURES=%s PRESERVED=%s\n' "$REVISION" "$FEATURES" "$PREVIOUS_NAME"
        ;;
    rollback)
        require_candidate_core
        require_backup_dir
        [[ "$RESTORE_CONTAINER" == "${CORE_CONTAINER}-pre-"* ]] || die "rollback requires an exact preserved R13-07 Core container"
        container_exists "$RESTORE_CONTAINER" || die "requested preserved Core container does not exist"
        podman inspect "$RESTORE_CONTAINER" | jq -e \
            --arg network "$NETWORK" \
            --arg image_prefix "localhost/inaba-core-r13-07:" \
            '.[0] | (.ImageName | startswith($image_prefix)) and
             (.NetworkSettings.Networks | keys == [$network]) and
             (.HostConfig.Privileged == false) and (.State.Running == false) and
             ([.Mounts[] | select(.Destination == "/run/inaba/worker-bootstrap.token" or .Destination == "/run/wmtewi-embedding") | .Destination] | sort == ["/run/inaba/worker-bootstrap.token", "/run/wmtewi-embedding"]) and
             ([.Mounts[] | select(.Destination == "/run/inaba/worker-bootstrap.token" or .Destination == "/run/wmtewi-embedding") | .RW] | all(. == false))' \
            >/dev/null || die "rollback target is not an isolated, stopped R13-07 Core"
        [[ "$(podman port "$RESTORE_CONTAINER" 8080/tcp)" == "127.0.0.1:$CORE_PORT" ]] \
            || die "rollback target does not have the expected loopback port binding"
        if ((DRY_RUN)); then
            printf 'DRY_RUN=rollback restore=%s\n' "$RESTORE_CONTAINER"
            exit 0
        fi
        CURRENT_REVISION="$(podman inspect "$CORE_CONTAINER" | jq -r '.[0].Config.Labels["org.opencontainers.image.revision"]')"
        FAILED_NAME="${CORE_CONTAINER}-failed-${CURRENT_REVISION:0:8}-$(date -u +%Y%m%d%H%M%S)"
        if ! podman stop --time 10 "$CORE_CONTAINER" >/dev/null; then
            die "active Core could not be stopped; rollback was not attempted"
        fi
        if ! podman rename "$CORE_CONTAINER" "$FAILED_NAME"; then
            podman start "$CORE_CONTAINER" >/dev/null
            die "active Core could not be preserved before rollback"
        fi
        ROLLBACK_CURRENT="$FAILED_NAME"
        podman rename "$RESTORE_CONTAINER" "$CORE_CONTAINER"
        podman start "$CORE_CONTAINER" >/dev/null
        wait_core_ready "$CORE_PORT" >/dev/null || die "rollback container started but did not regain Core readiness"
        ROLLBACK_CURRENT=""
        printf 'ROLLED_BACK_TO=%s PRESERVED_FAILED=%s\n' "$RESTORE_CONTAINER" "$FAILED_NAME"
        ;;
esac
