#!/usr/bin/env bash
set -euo pipefail

usage() {
    echo "Usage: $0 --current-web-root DIR --staged-web-root DIR --target-commit COMMIT [--core-container NAME]" >&2
    exit 2
}

current_web_root=""
staged_web_root=""
target_commit=""
core_container=""

while [[ $# -gt 0 ]]; do
    case "$1" in
        --current-web-root) current_web_root="${2:-}"; shift 2 ;;
        --staged-web-root) staged_web_root="${2:-}"; shift 2 ;;
        --target-commit) target_commit="${2:-}"; shift 2 ;;
        --core-container) core_container="${2:-}"; shift 2 ;;
        *) usage ;;
    esac
done

[[ -n "$current_web_root" && -n "$staged_web_root" && -n "$target_commit" ]] || usage

if [[ -f "$current_web_root/build-info.json" ]]; then
    echo "CURRENT_BUILD_INFO=PASS"
else
    echo "CURRENT_BUILD_INFO=SPA_FALLBACK"
fi

build_info="$staged_web_root/build-info.json"
if [[ ! -f "$build_info" ]]; then
    echo "TARGET_BUILD_INFO=NOT_STAGED"
    exit 1
fi

python - "$build_info" "$target_commit" <<'PY'
import json
import sys

path, target = sys.argv[1:]
with open(path, encoding="utf-8") as handle:
    info = json.load(handle)
if info.get("commit") != target or info.get("app_base") != "/tewi/" or info.get("api_base") != "/tewi":
    raise SystemExit("TARGET_BUILD_INFO=FAIL")
print("TARGET_BUILD_INFO=PASS")
PY

if [[ -n "$core_container" ]]; then
    revision="$(podman exec "$core_container" sh -lc 'alembic current 2>/dev/null' || true)"
    if [[ -z "$revision" ]]; then
        echo "PRODUCTION_ALEMBIC=FAIL"
        exit 1
    fi
    echo "PRODUCTION_ALEMBIC=$revision"
fi