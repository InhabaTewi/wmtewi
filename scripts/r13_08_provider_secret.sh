#!/usr/bin/env bash
set +x +v
set -euo pipefail

if [[ $# != 1 || ! $1 =~ ^[A-Z][A-Z0-9_]{0,48}$ ]]; then
    printf 'Usage: bash %s SECRET_REF\n' "${0##*/}" >&2
    exit 2
fi
if [[ ! -t 0 || ! -t 2 ]]; then
    printf 'Use an interactive terminal with an approved R13-08 deployment account.\n' >&2
    exit 2
fi
name="wmtewi-r13-08-provider-$1"
if podman secret exists "$name"; then
    printf 'That secret already exists. Use a new reference for staged rotation.\n' >&2
    exit 1
fi
IFS= read -rs -p 'Provider API key (hidden): ' key
printf '\n' >&2
if [[ ! $key =~ ^[[:graph:]]{1,4096}$ ]]; then
    printf 'Expected a nonempty single-line key without whitespace.\n' >&2
    exit 2
fi
printf '%s' "$key" | podman secret create "$name" - >/dev/null
unset key
printf 'Created %s. Add to the isolated R13-08 Core create command:\n' "$name"
printf '  --secret %s,type=env,target=WMTEWI_EXTERNAL_KEY_%s\n' "$name" "$1"
