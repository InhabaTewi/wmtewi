#!/usr/bin/env bash
set -euo pipefail

# Planning template only. Substitute a reviewed image reference in the private host environment.
# This script intentionally has no default image and does not print the secret file.
: "${NAPCAT_IMAGE:?set NAPCAT_IMAGE to a reviewed NapCat image reference}"
NAPCAT_ENV_FILE="${NAPCAT_ENV_FILE:-/etc/inaba/napcat.env}"

if [[ ! -r "$NAPCAT_ENV_FILE" ]]; then
    echo "NapCat secret file is missing or unreadable" >&2
    exit 1
fi

podman run --detach \
    --name inaba-napcat \
    --replace \
    --restart unless-stopped \
    --network inaba_internal \
    --env-file "$NAPCAT_ENV_FILE" \
    "$NAPCAT_IMAGE"