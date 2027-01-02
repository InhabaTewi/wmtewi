#!/usr/bin/env bash
set +x +v
set -Eeuo pipefail
IFS=$'\n\t'
umask 077

usage() {
    cat <<'EOF'
Usage:
  r13_08_candidate_ctl.sh ACTION --target r13-08-candidate --config PRIVATE_CONFIG --backup-dir VERIFIED_BACKUP [OPTIONS]

Actions: status, verify-backup, build, deploy, rollback
Options:
  --restore-container NAME     Exact preserved R13-08 Core container for rollback
  --provider-secret-ref REF    Attach an existing R13-08 Podman provider secret (repeatable; deploy only)
  --dry-run                    Validate and print intended actions without changing state
EOF
}

die() {
    printf 'ERROR: %s\n' "$*" >&2
    exit 1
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
RESTORE_CONTAINER=""
DRY_RUN=0
PROMOTE_PREVIOUS=""
ROLLBACK_CURRENT=""
ACTIVE_RUNTIME_DIR=""
PROVIDER_SECRET_REFS=()

while (($#)); do
    case "$1" in
        --target) (($# >= 2)) || die "--target requires a value"; TARGET="$2"; shift 2 ;;
        --config) (($# >= 2)) || die "--config requires a value"; CONFIG="$2"; shift 2 ;;
        --backup-dir) (($# >= 2)) || die "--backup-dir requires a value"; BACKUP_DIR="$2"; shift 2 ;;
        --restore-container) (($# >= 2)) || die "--restore-container requires a value"; RESTORE_CONTAINER="$2"; shift 2 ;;
        --provider-secret-ref)
            (($# >= 2)) || die "--provider-secret-ref requires a reference"
            [[ "$2" =~ ^[A-Z][A-Z0-9_]{0,48}$ && "$2" != CONTRACT ]] || die "invalid scoped provider secret reference"
            for ref in "${PROVIDER_SECRET_REFS[@]}"; do
                [[ "$ref" != "$2" ]] || die "duplicate provider secret reference"
            done
            PROVIDER_SECRET_REFS+=("$2"); shift 2 ;;
        --dry-run) DRY_RUN=1; shift ;;
        -h|--help) usage; exit 0 ;;
        *) die "unknown option: $1" ;;
    esac
done

case "$ACTION" in
    status|verify-backup|build|deploy|rollback) ;;
    *) usage >&2; die "unsupported action: $ACTION" ;;
esac
[[ "$TARGET" == "r13-08-candidate" ]] || die "an explicit R13-08 candidate target is required"
[[ "$EUID" -eq 0 ]] || die "run this control tool as root"

REPO_ROOT="$(git -C "$(dirname "$0")/.." rev-parse --show-toplevel)"
CORE_CONTAINER=inaba-core-r13-08
PG_CONTAINER=inaba-r13-08-pg
NETWORK=wmtewi-r13-08-isolated
CORE_PORT=25236
SOCKET_HOST_DIR=/var/lib/r13-08-gte/embedding
SOCKET_CONTAINER_DIR=/run/wmtewi-embedding-r13-08
WORKER_SECRET=wmtewi-r13-08-worker-bootstrap
GTE_SECRET=wmtewi-r13-08-embedding-api-key
TLS_DESTINATION=/run/r13-08/contract-trust.pem
TLS_SOURCE="$(dirname "${CONFIG:-/nonexistent}")/tls/contract-trust.pem"

[[ -n "$CONFIG" && -f "$CONFIG" && ! -L "$CONFIG" ]] || die "a private, regular R13-08 config file is required"
[[ "$(stat -c '%u:%a' "$CONFIG")" == "0:600" ]] || die "config file must be root-owned mode 0600"
case "$(realpath -e -- "$CONFIG")" in
    *r13-08*/config/core.env) ;;
    *) die "config file is not scoped to the R13-08 runtime" ;;
esac
case "$CONFIG" in
    *r13-07*|*prod*) die "refusing a protected or production config path" ;;
esac
[[ -n "$BACKUP_DIR" && -d "$BACKUP_DIR" && ! -L "$BACKUP_DIR" ]] || die "a verified R13-08 backup directory is required"
BACKUP_DIR="$(realpath -e -- "$BACKUP_DIR")"
case "$BACKUP_DIR" in
    *r13-08*/*) ;;
    *) die "backup directory is not scoped to R13-08" ;;
esac
case "$BACKUP_DIR" in
    *r13-07*|*prod*) die "refusing a protected or production backup path" ;;
esac
TLS_SOURCE="$(dirname "$CONFIG")/tls/contract-trust.pem"
[[ -f "$TLS_SOURCE" && ! -L "$TLS_SOURCE" ]] || die "R13-08 contract trust file is unavailable"
[[ -d "$SOCKET_HOST_DIR" && ! -L "$SOCKET_HOST_DIR" ]] || die "R13-08 GTE socket directory is unavailable"
[[ "$(stat -c '%a' "$SOCKET_HOST_DIR")" == "700" ]] || die "R13-08 GTE socket directory must have mode 0700"

source "$(dirname "$0")/r13_08_runtime_env.sh"
r13_08_require_private_env "$CONFIG"
if ((${#PROVIDER_SECRET_REFS[@]})); then
    [[ "$ACTION" == deploy ]] || die "provider secret references are only valid for deploy"
    for ref in "${PROVIDER_SECRET_REFS[@]}"; do
        podman secret exists "wmtewi-r13-08-provider-$ref" || die "scoped Podman provider secret is missing: $ref"
    done
fi
trap 'control_exit $?' EXIT

control_exit() {
    local exit_status=$1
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
                printf 'DEPLOY_AUTO_ROLLBACK=READY\n' >&2
            else
                printf 'DEPLOY_AUTO_ROLLBACK=NOT_READY\n' >&2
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
    fi
    if [[ -n "$ACTIVE_RUNTIME_DIR" && -d "$ACTIVE_RUNTIME_DIR" && ! -L "$ACTIVE_RUNTIME_DIR" ]]; then
        case "$ACTIVE_RUNTIME_DIR" in
            "$BACKUP_DIR"/runtime-deploy-r13-08-*) rm -rf -- "$ACTIVE_RUNTIME_DIR" ;;
            *) printf 'ERROR: refusing to remove an unexpected runtime directory\n' >&2 ;;
        esac
    fi
    exit "$exit_status"
}

require_verified_backup() {
    [[ -f "$BACKUP_DIR/core-image-6f1d18a.tar" &&
       -f "$BACKUP_DIR/database-0043.dump" &&
       -f "$BACKUP_DIR/metadata/database-revision.txt" &&
       -f "$BACKUP_DIR/metadata/restore-drill.txt" &&
       -f "$BACKUP_DIR/web/dist/index.html" &&
       -f "$BACKUP_DIR/web/restore-check/index.html" &&
       -f "$BACKUP_DIR/SHA256SUMS" ]] || die "a complete R13-08 backup is required"
    (cd "$BACKUP_DIR" && sha256sum --check --quiet SHA256SUMS) \
        || die "R13-08 backup checksum verification failed"
    [[ "$(<"$BACKUP_DIR/metadata/database-revision.txt")" == "20270103_0043" ]] \
        || die "backup database revision is not the expected R13-08 revision"
    grep -Fxq 'DATABASE_RESTORE_REVISION=20270103_0043' "$BACKUP_DIR/metadata/restore-drill.txt" \
        || die "backup database restore verification is missing"
    grep -Fxq 'SAVED_CORE_IMAGE_INTERNAL_HEALTH_HTTP=200' "$BACKUP_DIR/metadata/restore-drill.txt" \
        || die "saved Core image restart verification is missing"
    local pg_image
    podman container exists "$PG_CONTAINER" || die "R13-08 PostgreSQL container is unavailable for archive validation"
    pg_image="$(podman inspect "$PG_CONTAINER" | jq -r '.[0].ImageName')"
    [[ "$pg_image" == "localhost/wmtewi-postgres-pgvector:17-v1.0.0" ]] \
        || die "R13-08 PostgreSQL image identity changed"
    if ((!DRY_RUN)); then
        podman run --rm --network none \
            --volume "$BACKUP_DIR/database-0043.dump:/tmp/r13-08-database.dump:ro" \
            "$pg_image" pg_restore --list /tmp/r13-08-database.dump >/dev/null \
            || die "R13-08 database archive is unreadable"
    fi
}

require_candidate_source() {
    [[ "$(git -C "$REPO_ROOT" branch --show-current)" == "integration/wmtewi-r13-08-aliyun-runtime" ]] \
        || die "source action is restricted to the R13-08 runtime branch"
    [[ -z "$(git -C "$REPO_ROOT" status --porcelain)" ]] || die "source worktree must be clean"
    REVISION="$(git -C "$REPO_ROOT" rev-parse HEAD)"
    git -C "$REPO_ROOT" merge-base --is-ancestor 8c2a012b01e43500059884e7dc4a4b3acfbfd364 "$REVISION" \
        || die "source is not descended from the verified Windows integration baseline"
    git -C "$REPO_ROOT" diff --quiet 8c2a012b01e43500059884e7dc4a4b3acfbfd364 "$REVISION" -- migrations \
        || die "this deployment tool refuses to apply a changed migration chain"
}

require_candidate_runtime() {
    podman container exists "$CORE_CONTAINER" || die "R13-08 Core container is missing"
    podman inspect "$CORE_CONTAINER" | jq -e \
        --arg network "$NETWORK" \
        --arg image_prefix "localhost/inaba-core-r13-08:" \
        '.[0] | (.ImageName | startswith($image_prefix)) and
         (.NetworkSettings.Networks | keys == [$network]) and
         (.HostConfig.Privileged == false)' >/dev/null \
        || die "R13-08 Core identity, network, or privilege settings do not match"
    [[ "$(podman port "$CORE_CONTAINER" 8080/tcp)" == "127.0.0.1:$CORE_PORT" ]] \
        || die "R13-08 Core is not bound to its expected loopback port"

    podman container exists "$PG_CONTAINER" || die "R13-08 PostgreSQL container is missing"
    podman inspect "$PG_CONTAINER" | jq -e \
        --arg network "$NETWORK" \
        '.[0] | (.NetworkSettings.Networks | keys == [$network]) and
         ([.Mounts[] | select(.Destination == "/var/lib/postgresql/data" and .Type == "volume" and .RW)] | length == 1)' \
        >/dev/null || die "R13-08 PostgreSQL identity or data volume does not match"
}

database_revision() {
    podman exec "$PG_CONTAINER" sh -c \
        'psql -X -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Atc "SELECT version_num FROM alembic_version LIMIT 1"'
}

wait_core_ready() {
    local port=$1 live="" capabilities=""
    for _ in {1..60}; do
        if live="$(curl --fail --silent --show-error --max-time 3 "http://127.0.0.1:$port/health/live" 2>/dev/null)" &&
           capabilities="$(curl --fail --silent --show-error --max-time 3 "http://127.0.0.1:$port/health/capabilities" 2>/dev/null)" &&
           printf '%s' "$capabilities" | jq -e '.database == "ok"' >/dev/null; then
            printf '%s\n' "$live"
            return 0
        fi
        sleep 1
    done
    return 1
}

write_runtime_env() {
    local source_file=$1 destination=$2 stamp=$3 line key value secret_name secret_file
    local -a secret_args=()
    : > "$destination"
    while IFS= read -r line || [[ -n "$line" ]]; do
        [[ -z "$line" || "$line" == \#* ]] && continue
        [[ "$line" == *=* ]] || die "invalid Core environment line"
        key=${line%%=*}
        value=${line#*=}
        [[ "$key" =~ ^[A-Za-z_][A-Za-z0-9_]*$ ]] || die "invalid Core environment key"
        if [[ "$key" == WMTEWI_EXTERNAL_KEY_* && "$key" != WMTEWI_EXTERNAL_KEY_CONTRACT ]]; then
            die "use --provider-secret-ref for external provider secrets"
        fi
        if [[ "$key" =~ (_TOKEN|_SECRET|_API_KEY|_PASSWORD)$ ||
              "$key" == DATABASE_URL || "$key" == WMTEWI_EXTERNAL_KEY_CONTRACT ]]; then
            secret_name="wmtewi-r13-08-${REVISION:0:8}-${key,,}-${stamp}"
            secret_file="$ACTIVE_RUNTIME_DIR/$key.secret"
            printf '%s' "$value" > "$secret_file"
            chmod 600 "$secret_file"
            podman secret create "$secret_name" "$secret_file" >/dev/null
            rm -f -- "$secret_file"
            secret_args+=(--secret "$secret_name,type=env,target=$key")
        else
            printf '%s\n' "$line" >> "$destination"
        fi
    done < "$source_file"
    for ref in "${PROVIDER_SECRET_REFS[@]}"; do
        secret_args+=(--secret "wmtewi-r13-08-provider-$ref,type=env,target=WMTEWI_EXTERNAL_KEY_$ref")
    done
    RUNTIME_SECRETS=("${secret_args[@]}")
}

start_core_image() {
    local port=$1 role=$2 image=$3 stamp=$4 runtime_dir
    local -a runtime_secrets=()
    runtime_dir="$BACKUP_DIR/runtime-deploy-r13-08-$role-${REVISION:0:8}-$stamp-$$"
    ACTIVE_RUNTIME_DIR="$runtime_dir"
    mkdir -m 700 -- "$runtime_dir"
    write_runtime_env "$CONFIG" "$runtime_dir/runtime.env" "$stamp"
    runtime_secrets=("${RUNTIME_SECRETS[@]}")
    podman secret exists "$WORKER_SECRET" || die "R13-08 Worker bootstrap secret is missing"
    podman secret exists "$GTE_SECRET" || die "R13-08 GTE Bearer secret is missing"
    [[ "$(grep -Fxc 'WEB_POOL_WORKER_ID=r13-08-web-01' "$runtime_dir/runtime.env")" == 1 ]] \
        || die "R13-08 Worker identity is not explicitly bound"
    [[ "$(grep -Fxc 'INABA_WORKER_SERVICE_TOKEN_FILE=/run/secrets/r13-08-worker-bootstrap' "$runtime_dir/runtime.env")" == 1 ]] \
        || die "R13-08 Worker bootstrap path is not configured"
    [[ "$(grep -Fxc 'EMBEDDING_UNIX_SOCKET=/run/wmtewi-embedding-r13-08/gte.sock' "$runtime_dir/runtime.env")" == 1 ]] \
        || die "R13-08 GTE socket path is not configured"
    [[ "$(grep -Fxc 'PERSONAL_GTE_ENABLED=true' "$runtime_dir/runtime.env")" == 1 &&
       "$(grep -Fxc 'PERSONAL_BACKGROUND_WORK_ENABLED=true' "$runtime_dir/runtime.env")" == 1 &&
       "$(grep -Fxc 'WEB_MANAGED_MODELS_ENABLED=true' "$runtime_dir/runtime.env")" == 1 ]] \
        || die "R13-08 GTE and background features must be configured enabled"
    [[ "$(grep -Fxc 'EMBEDDING_MODEL=Alibaba-NLP/gte-Qwen2-1.5B-instruct' "$runtime_dir/runtime.env")" == 1 &&
       "$(grep -Fxc 'EMBEDDING_DIMENSION=1536' "$runtime_dir/runtime.env")" == 1 &&
       "$(grep -Fxc 'PERSONAL_GTE_CHAT_TIMEOUT_SECONDS=2' "$runtime_dir/runtime.env")" == 1 &&
       "$(grep -Fxc 'WEB_LOCAL_CONTEXT_TOKENS=8192' "$runtime_dir/runtime.env")" == 1 &&
       "$(grep -Fxc 'WEB_TTS_VOICE_NAME=因幡未梦v1' "$runtime_dir/runtime.env")" == 1 ]] \
        || die "R13-08 GTE, context, or voice settings do not match the candidate contract"
    ! grep -q '^EMBEDDING_BASE_URL=' "$runtime_dir/runtime.env" \
        || die "EMBEDDING_BASE_URL conflicts with the configured Unix socket"

    local selinux_mode mount_suffix
    selinux_mode="$(getenforce 2>/dev/null || printf 'Disabled')"
    mount_suffix=:ro
    [[ "$selinux_mode" != Enforcing ]] || mount_suffix=:ro,z
    podman run --detach \
        --name "$CORE_CONTAINER" \
        --network "$NETWORK" \
        --publish "127.0.0.1:$port:8080" \
        --pids-limit 2048 \
        --shm-size 64m \
        --restart=no \
        --label "org.opencontainers.image.revision=$REVISION" \
        --env-file "$runtime_dir/runtime.env" \
        "${runtime_secrets[@]}" \
        --secret "$WORKER_SECRET,target=r13-08-worker-bootstrap,uid=0,gid=0,mode=0400" \
        --secret "$GTE_SECRET,type=env,target=EMBEDDING_API_KEY" \
        --volume "$TLS_SOURCE:$TLS_DESTINATION$mount_suffix" \
        --volume "$SOCKET_HOST_DIR:$SOCKET_CONTAINER_DIR$mount_suffix" \
        "$image" >/dev/null
    if ! wait_core_ready "$port" >/dev/null; then
        die "R13-08 Core failed database/live readiness; preserved container for diagnosis"
    fi
    printf 'CORE_READY=%s\n' "$CORE_CONTAINER"
}

case "$ACTION" in
    status)
        if ((DRY_RUN)); then printf 'DRY_RUN=status TARGET=%s CORE=%s PORT=%s\n' "$TARGET" "$CORE_CONTAINER" "$CORE_PORT"; exit 0; fi
        require_candidate_runtime
        podman inspect "$CORE_CONTAINER" | jq -c '.[0] | {
          container:.Name,image:.ImageName,image_id:.Image,revision:.Config.Labels["org.opencontainers.image.revision"],
          host_port:.HostConfig.PortBindings["8080/tcp"][0].HostPort,
          network:(.NetworkSettings.Networks|keys[0]),
          feature_gates:([.Config.Env[] | select(startswith("WEB_POOL_WORKER_ID=") or
            startswith("WEB_MANAGED_MODELS_ENABLED=") or startswith("PERSONAL_GTE_ENABLED=") or
            startswith("PERSONAL_BACKGROUND_WORK_ENABLED=") or startswith("PERSONAL_GTE_CHAT_TIMEOUT_SECONDS=")) |
            if startswith("WEB_POOL_WORKER_ID=") then "WEB_POOL_WORKER_ID=r13-08-web-01"
            else split("=")[0] + "=" + split("=")[1] end]),
          socket_mount:([.Mounts[] | select(.Destination=="/run/wmtewi-embedding-r13-08") |
            {destination:.Destination,read_only:(.RW|not)}])
        }'
        wait_core_ready "$CORE_PORT" || die "R13-08 Core readiness check failed"
        printf 'DATABASE_REVISION=%s\n' "$(database_revision)"
        ;;
    verify-backup)
        require_verified_backup
        if ((DRY_RUN)); then printf 'DRY_RUN=verify-backup TARGET=%s\n' "$TARGET"; exit 0; fi
        printf 'BACKUP_VERIFIED=YES DATABASE_REVISION=20270103_0043\n'
        ;;
    build)
        require_candidate_source
        IMAGE="localhost/inaba-core-r13-08:${REVISION:0:8}"
        if ((DRY_RUN)); then printf 'DRY_RUN=build revision=%s image=%s\n' "$REVISION" "$IMAGE"; exit 0; fi
        podman build --pull=never \
            --label "org.opencontainers.image.revision=$REVISION" \
            --tag "$IMAGE" --file "$REPO_ROOT/Containerfile" "$REPO_ROOT"
        [[ "$(podman image inspect "$IMAGE" | jq -r '.[0].Labels["org.opencontainers.image.revision"]')" == "$REVISION" ]] \
            || die "built Core image revision does not match source"
        printf 'CORE_IMAGE_BUILT=%s REVISION=%s\n' "$IMAGE" "$REVISION"
        ;;
    deploy)
        require_candidate_runtime
        require_verified_backup
        require_candidate_source
        [[ "$(database_revision)" == "20270103_0043" ]] || die "R13-08 database revision changed; refusing deployment"
        IMAGE="localhost/inaba-core-r13-08:${REVISION:0:8}"
        [[ "$(podman image inspect "$IMAGE" | jq -r '.[0].Labels["org.opencontainers.image.revision"]')" == "$REVISION" ]] \
            || die "matching R13-08 Core image is not built"
        CURRENT_REVISION="$(podman inspect "$CORE_CONTAINER" | jq -r '.[0].Config.Labels["org.opencontainers.image.revision"]')"
        PREVIOUS_NAME="${CORE_CONTAINER}-pre-${CURRENT_REVISION:0:8}-$(date -u +%Y%m%d%H%M%S)"
        podman container exists "$PREVIOUS_NAME" && die "preserved-container name already exists"
        if ((DRY_RUN)); then
            printf 'DRY_RUN=deploy TARGET=%s REVISION=%s DATABASE=20270103_0043 PRESERVE_AS=%s\n' \
                "$TARGET" "$REVISION" "$PREVIOUS_NAME"
            exit 0
        fi
        podman stop --time 10 "$CORE_CONTAINER" >/dev/null || die "R13-08 Core could not be stopped"
        podman rename "$CORE_CONTAINER" "$PREVIOUS_NAME" || {
            podman start "$CORE_CONTAINER" >/dev/null
            die "R13-08 Core could not be preserved"
        }
        PROMOTE_PREVIOUS="$PREVIOUS_NAME"
        start_core_image "$CORE_PORT" deploy "$IMAGE" "$(date -u +%Y%m%dT%H%M%SZ)"
        printf '%s\t%s\t%s\n' "$REVISION" "$PREVIOUS_NAME" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" >> "$BACKUP_DIR/deployments-r13-08.tsv"
        chmod 600 "$BACKUP_DIR/deployments-r13-08.tsv"
        PROMOTE_PREVIOUS=""
        ACTIVE_RUNTIME_DIR=""
        printf 'DEPLOYED=%s PRESERVED=%s DATABASE=20270103_0043\n' "$REVISION" "$PREVIOUS_NAME"
        ;;
    rollback)
        require_candidate_runtime
        [[ "$RESTORE_CONTAINER" == "${CORE_CONTAINER}-pre-"* ]] || die "rollback requires an exact preserved R13-08 Core container"
        podman container exists "$RESTORE_CONTAINER" || die "requested preserved R13-08 Core does not exist"
        podman inspect "$RESTORE_CONTAINER" | jq -e \
            --arg network "$NETWORK" \
            --arg image_prefix "localhost/inaba-core-r13-08:" \
            --arg port "$CORE_PORT" \
            '.[0] | (.ImageName | startswith($image_prefix)) and
             (.NetworkSettings.Networks | keys == [$network]) and (.HostConfig.Privileged == false) and
             (.State.Running == false) and
             ([.HostConfig.PortBindings["8080/tcp"][]? |
               select(.HostIp == "127.0.0.1" and .HostPort == $port)] | length == 1) and
             ([.Mounts[] | select(.Destination == "/run/r13-08/contract-trust.pem") | .RW] | all(. == false))' \
            >/dev/null || die "rollback target is not a stopped isolated R13-08 Core"
        if ((DRY_RUN)); then printf 'DRY_RUN=rollback TARGET=%s RESTORE=%s\n' "$TARGET" "$RESTORE_CONTAINER"; exit 0; fi
        CURRENT_REVISION="$(podman inspect "$CORE_CONTAINER" | jq -r '.[0].Config.Labels["org.opencontainers.image.revision"]')"
        FAILED_NAME="${CORE_CONTAINER}-failed-${CURRENT_REVISION:0:8}-$(date -u +%Y%m%d%H%M%S)"
        podman stop --time 10 "$CORE_CONTAINER" >/dev/null || die "active R13-08 Core could not be stopped"
        podman rename "$CORE_CONTAINER" "$FAILED_NAME" || {
            podman start "$CORE_CONTAINER" >/dev/null
            die "active R13-08 Core could not be preserved before rollback"
        }
        ROLLBACK_CURRENT="$FAILED_NAME"
        podman rename "$RESTORE_CONTAINER" "$CORE_CONTAINER"
        podman start "$CORE_CONTAINER" >/dev/null
        wait_core_ready "$CORE_PORT" >/dev/null || die "restored R13-08 Core did not regain readiness"
        ROLLBACK_CURRENT=""
        printf 'ROLLED_BACK_TO=%s PRESERVED_FAILED=%s\n' "$RESTORE_CONTAINER" "$FAILED_NAME"
        ;;
esac
