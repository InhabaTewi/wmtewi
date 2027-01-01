#!/usr/bin/env bash
set +x +v
set -Eeuo pipefail
IFS=$'\n\t'
umask 077

usage() {
    printf 'Usage: %s [--dry-run]\n' "${0##*/}"
}

dry_run=0
while (($#)); do
    case "$1" in
        --dry-run) dry_run=1; shift ;;
        -h|--help) usage; exit 0 ;;
        *) usage >&2; exit 2 ;;
    esac
done

root=${R13_08_RUNTIME_ROOT:-/var/lib/wmtewi/r13-08}
config="$root/config/core.env"
identity="$root/private/windows/identity"
bootstrap="$identity/worker-bootstrap.key"
fingerprint="$identity/worker-bootstrap.sha256"
secret_name=wmtewi-r13-08-worker-bootstrap
secret_path=/run/secrets/r13-08-worker-bootstrap

case "$root" in
    /*r13-08*) ;;
    *) printf 'Runtime root must be an absolute R13-08-only path.\n' >&2; exit 2 ;;
esac
case "$root" in
    *r13-07*|*prod*) printf 'Refusing a protected or production runtime path.\n' >&2; exit 2 ;;
esac
[[ "$EUID" -eq 0 ]] || { printf 'Run this tool as root.\n' >&2; exit 2; }

if ((dry_run)); then
    printf 'DRY_RUN=1\nTARGET=R13-08\nWORKER_ID=r13-08-web-01\nSECRET_REF=%s\n' "$secret_name"
    exit 0
fi

source "$(dirname "$0")/r13_08_runtime_env.sh"
r13_08_require_private_env "$config"
for path in "$root/private" "$root/private/windows" "$identity"; do
    [[ ! -L "$path" ]] || { printf 'Refusing linked private directory.\n' >&2; exit 1; }
done
mkdir -p -m 700 "$identity"
for path in "$root/private" "$root/private/windows" "$identity"; do
    chmod 700 "$path"
    chown 0:0 "$path"
done

if [[ -e "$bootstrap" || -e "$fingerprint" ]]; then
    [[ -f "$bootstrap" && ! -L "$bootstrap" && -f "$fingerprint" && ! -L "$fingerprint" ]] \
        || { printf 'Existing Worker bootstrap material is incomplete; refusing rotation.\n' >&2; exit 1; }
    [[ "$(stat -c '%u:%a' "$bootstrap")" == "0:600" && "$(stat -c '%u:%a' "$fingerprint")" == "0:600" ]] \
        || { printf 'Existing Worker bootstrap material must be root-owned mode 0600.\n' >&2; exit 1; }
    grep -Eq '^[[:xdigit:]]{64}$' "$bootstrap" \
        || { printf 'Existing Worker bootstrap material has an invalid format.\n' >&2; exit 1; }
    current_fingerprint=$(sha256sum "$bootstrap" | cut -d ' ' -f 1)
    [[ "$(cat "$fingerprint")" == "$current_fingerprint" ]] \
        || { printf 'Existing Worker bootstrap fingerprint mismatch; refusing rotation.\n' >&2; exit 1; }
elif podman secret exists "$secret_name"; then
    printf 'Worker Podman secret exists without its protected source file; refusing rotation.\n' >&2
    exit 1
else
    openssl rand -hex 32 | tr -d '\n' > "$bootstrap"
    chmod 600 "$bootstrap"
    chown 0:0 "$bootstrap"
    sha256sum "$bootstrap" | cut -d ' ' -f 1 > "$fingerprint"
    chmod 600 "$fingerprint"
    chown 0:0 "$fingerprint"
fi

if ! podman secret exists "$secret_name"; then
    podman secret create "$secret_name" "$bootstrap" >/dev/null
fi

r13_08_env_set "$config" WEB_POOL_WORKER_ID r13-08-web-01
r13_08_env_set "$config" INABA_WORKER_SERVICE_TOKEN_FILE "$secret_path"
r13_08_env_set "$config" WEB_MANAGED_MODELS_ENABLED true
r13_08_env_set "$config" PERSONAL_BACKGROUND_WORK_ENABLED true
r13_08_env_set "$config" WEB_LOCAL_CONTEXT_TOKENS 8192
r13_08_env_set "$config" WEB_TTS_VOICE_NAME '因幡未梦v1'

printf 'WORKER_BOOTSTRAP=READY\nWORKER_ID=r13-08-web-01\nSECRET_REF=%s\n' "$secret_name"
