#!/usr/bin/env bash

r13_08_require_private_env() {
    local env_file=$1
    [[ -f "$env_file" && ! -L "$env_file" ]] || {
        printf 'R13-08 Core environment file is missing or linked.\n' >&2
        return 1
    }
    [[ "$(stat -c '%u:%a' "$env_file")" == "0:600" ]] || {
        printf 'R13-08 Core environment file must be root-owned mode 0600.\n' >&2
        return 1
    }
}

r13_08_env_set() {
    local env_file=$1 key=$2 value=$3 tmp
    tmp=$(mktemp "${env_file}.tmp.XXXXXX")
    awk -v key="$key" -v value="$value" '
        index($0, "=") && substr($0, 1, index($0, "=") - 1) == key {
            if (!updated++) print key "=" value
            next
        }
        { print }
        END { if (!updated) print key "=" value }
    ' "$env_file" > "$tmp"
    chmod 600 "$tmp"
    chown --reference="$env_file" "$tmp"
    mv -f -- "$tmp" "$env_file"
}

r13_08_env_remove() {
    local env_file=$1 key=$2 tmp
    tmp=$(mktemp "${env_file}.tmp.XXXXXX")
    awk -v key="$key" '
        !(index($0, "=") && substr($0, 1, index($0, "=") - 1) == key)
    ' "$env_file" > "$tmp"
    chmod 600 "$tmp"
    chown --reference="$env_file" "$tmp"
    mv -f -- "$tmp" "$env_file"
}

r13_08_env_has() {
    grep -Fqx -- "$2=$3" "$1"
}
