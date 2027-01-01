#!/usr/bin/env bash
set +x +v
set -Eeuo pipefail
IFS=$'\n\t'
umask 077

usage() {
    printf 'Usage: %s [--dry-run] [--ssh-owner UID:GID]\n' "${0##*/}"
}

dry_run=0
ssh_owner=
while (($#)); do
    case "$1" in
        --dry-run) dry_run=1; shift ;;
        --ssh-owner)
            (($# >= 2)) || { usage >&2; exit 2; }
            ssh_owner=$2
            shift 2
            ;;
        -h|--help) usage; exit 0 ;;
        *) usage >&2; exit 2 ;;
    esac
done

root=${R13_08_RUNTIME_ROOT:-/var/lib/wmtewi/r13-08}
config="$root/config/core.env"
socket_dir=${R13_08_SOCKET_HOST_DIR:-/var/lib/r13-08-gte/embedding}
socket_parent=$(dirname "$socket_dir")
identity="$root/private/windows/identity"
credential="$identity/embedding.key"
fingerprint="$identity/embedding.key.sha256"
secret_name=wmtewi-r13-08-embedding-api-key

case "$root" in
    /*r13-08*) ;;
    *) printf 'Runtime root must be an absolute R13-08-only path.\n' >&2; exit 2 ;;
esac
case "$root" in
    *r13-07*|*prod*) printf 'Refusing a protected or production runtime path.\n' >&2; exit 2 ;;
esac
case "$socket_dir" in
    /var/lib/r13-08-gte/embedding) ;;
    *) printf 'GTE socket directory must be the dedicated R13-08 host path.\n' >&2; exit 2 ;;
esac
[[ "$EUID" -eq 0 ]] || { printf 'Run this tool as root.\n' >&2; exit 2; }

if [[ -n "$ssh_owner" ]]; then
    [[ "$ssh_owner" =~ ^[0-9]+:[0-9]+$ ]] \
        || { printf 'SSH owner must be numeric UID:GID.\n' >&2; exit 2; }
    ssh_uid=${ssh_owner%:*}
    ssh_gid=${ssh_owner#*:}
    getent passwd "$ssh_uid" >/dev/null && getent group "$ssh_gid" >/dev/null \
        || { printf 'SSH owner UID/GID must exist on this host.\n' >&2; exit 2; }
else
    ssh_uid=$(id -u)
    ssh_gid=$(id -g)
fi

if ((dry_run)); then
    printf 'DRY_RUN=1\nTARGET=R13-08\nSOCKET_HOST_DIRECTORY=/var/lib/r13-08-gte/embedding\n'
    printf 'SOCKET_CONTAINER_PATH=/run/wmtewi-embedding-r13-08\n'
    if [[ -n "$ssh_owner" ]]; then
        printf 'SOCKET_OWNER=%s SSH_OWNER_ASSERTED=1\n' "$ssh_owner"
    else
        printf 'SOCKET_OWNER=%s:%s SSH_OWNER_VERIFIED=0\n' "$ssh_uid" "$ssh_gid"
    fi
    printf 'SECRET_REF=%s\n' "$secret_name"
    exit 0
fi

source "$(dirname "$0")/r13_08_runtime_env.sh"
r13_08_require_private_env "$config"
for path in "$root/private" "$root/private/windows" "$identity" "$socket_parent" "$socket_dir"; do
    [[ ! -L "$path" ]] || { printf 'Refusing linked private runtime directory.\n' >&2; exit 1; }
done
mkdir -p -m 700 "$identity" "$socket_dir"
for path in "$root/private" "$root/private/windows" "$identity" "$socket_parent" "$socket_dir"; do
    [[ ! -L "$path" ]] || { printf 'Refusing linked private runtime directory.\n' >&2; exit 1; }
done
chmod 700 "$root/private" "$root/private/windows" "$identity" "$socket_parent" "$socket_dir"
chown 0:0 "$root/private" "$root/private/windows" "$identity"
chown "$ssh_uid:$ssh_gid" "$socket_parent" "$socket_dir"
[[ "$(stat -c '%a' "$socket_dir")" == 700 ]] \
    || { printf 'GTE socket directory must have mode 0700.\n' >&2; exit 1; }

if [[ -e "$credential" || -e "$fingerprint" ]]; then
    [[ -f "$credential" && ! -L "$credential" && -f "$fingerprint" && ! -L "$fingerprint" ]] \
        || { printf 'Existing GTE credential material is incomplete; refusing rotation.\n' >&2; exit 1; }
    [[ "$(stat -c '%u:%a' "$credential")" == "0:600" && "$(stat -c '%u:%a' "$fingerprint")" == "0:600" ]] \
        || { printf 'Existing GTE credential material must be root-owned mode 0600.\n' >&2; exit 1; }
    grep -Eq '^[[:xdigit:]]{64}$' "$credential" \
        || { printf 'Existing GTE credential material has an invalid format.\n' >&2; exit 1; }
    current_fingerprint=$(sha256sum "$credential" | cut -d ' ' -f 1)
    [[ "$(cat "$fingerprint")" == "$current_fingerprint" ]] \
        || { printf 'Existing GTE credential fingerprint mismatch; refusing rotation.\n' >&2; exit 1; }
elif podman secret exists "$secret_name"; then
    printf 'GTE Podman secret exists without its protected source file; refusing rotation.\n' >&2
    exit 1
else
    openssl rand -hex 32 | tr -d '\n' > "$credential"
    chmod 600 "$credential"
    chown 0:0 "$credential"
    sha256sum "$credential" | cut -d ' ' -f 1 > "$fingerprint"
    chmod 600 "$fingerprint"
    chown 0:0 "$fingerprint"
fi

if ! podman secret exists "$secret_name"; then
    podman secret create "$secret_name" "$credential" >/dev/null
fi

r13_08_env_set "$config" EMBEDDING_UNIX_SOCKET /run/wmtewi-embedding-r13-08/gte.sock
r13_08_env_set "$config" EMBEDDING_MODEL Alibaba-NLP/gte-Qwen2-1.5B-instruct
r13_08_env_set "$config" EMBEDDING_DIMENSION 1536
r13_08_env_set "$config" PERSONAL_GTE_ENABLED true
r13_08_env_set "$config" PERSONAL_GTE_CHAT_TIMEOUT_SECONDS 2
r13_08_env_remove "$config" EMBEDDING_BASE_URL
r13_08_env_remove "$config" EMBEDDING_API_KEY

printf 'GTE_BEARER=READY\nGTE_SECRET_REF=%s\nSOCKET_DIRECTORY=READY\nSOCKET_OWNER=%s:%s\n' \
    "$secret_name" "$ssh_uid" "$ssh_gid"
if [[ -z "$ssh_owner" ]]; then
    printf 'SSH_OWNER_VERIFIED=NO\n'
else
    printf 'SSH_OWNER_VERIFIED=ASSERTED_NOT_REMOTE_VERIFIED\n'
fi
