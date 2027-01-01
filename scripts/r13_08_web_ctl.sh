#!/usr/bin/env bash
set +x +v
set -Eeuo pipefail
IFS=$'\n\t'
umask 077

usage() {
    cat <<'EOF'
Usage:
  r13_08_web_ctl.sh ACTION --target r13-08-candidate --served-dist R13_08_DIST --backup-dir R13_08_BACKUP [OPTIONS]

Actions: status, publish, rollback
Options:
  --dist DIR                   Built Web dist directory (publish)
  --revision SHA               Full 40-character source revision (publish)
  --restore-dir DIR            Exact saved Web dist directory (rollback)
  --dry-run                    Validate and print intended actions without changing state
EOF
}

die() {
    printf 'ERROR: %s\n' "$*" >&2
    exit 1
}

ACTION="${1:-}"
[[ -n "$ACTION" ]] || { usage >&2; exit 2; }
if [[ "$ACTION" == "-h" || "$ACTION" == "--help" ]]; then usage; exit 0; fi
shift

TARGET=""
SERVED_DIST=""
BACKUP_DIR=""
DIST=""
REVISION=""
RESTORE_DIR=""
DRY_RUN=0
WEB_PREVIOUS_SNAPSHOT=""
STAMP="$(date -u +%Y%m%dT%H%M%SZ)-$$"

while (($#)); do
    case "$1" in
        --target) (($# >= 2)) || die "--target requires a value"; TARGET="$2"; shift 2 ;;
        --served-dist) (($# >= 2)) || die "--served-dist requires a value"; SERVED_DIST="$2"; shift 2 ;;
        --backup-dir) (($# >= 2)) || die "--backup-dir requires a value"; BACKUP_DIR="$2"; shift 2 ;;
        --dist) (($# >= 2)) || die "--dist requires a value"; DIST="$2"; shift 2 ;;
        --revision) (($# >= 2)) || die "--revision requires a value"; REVISION="$2"; shift 2 ;;
        --restore-dir) (($# >= 2)) || die "--restore-dir requires a value"; RESTORE_DIR="$2"; shift 2 ;;
        --dry-run) DRY_RUN=1; shift ;;
        -h|--help) usage; exit 0 ;;
        *) die "unknown option: $1" ;;
    esac
done

case "$ACTION" in status|publish|rollback) ;; *) usage >&2; die "unsupported action: $ACTION" ;; esac
[[ "$TARGET" == "r13-08-candidate" ]] || die "an explicit R13-08 candidate target is required"
[[ "$EUID" -eq 0 ]] || die "run this control tool as root"
[[ -d "$SERVED_DIST" && ! -L "$SERVED_DIST" ]] || die "served Web dist must be an existing real directory"
SERVED_DIST="$(realpath -e -- "$SERVED_DIST")"
case "$SERVED_DIST" in
    */r13-08-aliyun/apps/web/dist) ;;
    *) die "served Web directory is not the R13-08 preview target" ;;
esac
case "$SERVED_DIST" in *r13-07*|*prod*) die "refusing a protected or production Web path" ;; esac
[[ -d "$BACKUP_DIR" && ! -L "$BACKUP_DIR" ]] || die "R13-08 backup directory is unavailable"
BACKUP_DIR="$(realpath -e -- "$BACKUP_DIR")"
case "$BACKUP_DIR" in *r13-08*/*) ;; *) die "backup directory is not scoped to R13-08" ;; esac
case "$BACKUP_DIR" in *r13-07*|*prod*) die "refusing a protected or production backup path" ;; esac
[[ "$(stat -c '%u:%a' "$BACKUP_DIR")" == "0:700" ]] || die "backup directory must be root-owned mode 0700"

require_preview() {
    local listener pid args cwd
    listener="$(ss -H -ltnp 'sport = :25237')"
    [[ "$listener" == *"127.0.0.1:25237"* ]] || die "R13-08 preview is not bound to loopback port 25237"
    pid="$(printf '%s\n' "$listener" | sed -n 's/.*pid=\([0-9][0-9]*\).*/\1/p' | head -n 1)"
    [[ -n "$pid" && -r "/proc/$pid/cmdline" ]] || die "R13-08 preview owner could not be verified"
    args="$(tr '\0' ' ' < "/proc/$pid/cmdline")"
    [[ "$args" == *"scripts/candidate-preview.mjs"* ]] || die "port 25237 is not owned by the R13-08 candidate preview"
    cwd="$(readlink -f "/proc/$pid/cwd")"
    [[ "$cwd" == "$(dirname "$SERVED_DIST")" ]] || die "candidate preview is not serving the specified R13-08 dist directory"
}

restore_web_metadata() {
    local source_dir=$1
    install -m 644 "$source_dir/build-info.json" "$SERVED_DIST/.build-info.rollback.$$"
    mv -f -- "$SERVED_DIST/.build-info.rollback.$$" "$SERVED_DIST/build-info.json"
    install -m 644 "$source_dir/index.html" "$SERVED_DIST/.index.rollback.$$"
    mv -f -- "$SERVED_DIST/.index.rollback.$$" "$SERVED_DIST/index.html"
}

web_exit() {
    local exit_status=$?
    if [[ "$exit_status" -ne 0 && -n "$WEB_PREVIOUS_SNAPSHOT" &&
          -d "$WEB_PREVIOUS_SNAPSHOT" && ! -L "$WEB_PREVIOUS_SNAPSHOT" ]]; then
        restore_web_metadata "$WEB_PREVIOUS_SNAPSHOT" || true
        printf 'WEB_AUTO_ROLLBACK=METADATA_RESTORED\n' >&2
    fi
    exit "$exit_status"
}
trap 'web_exit $?' EXIT

case "$ACTION" in
    status)
        require_preview
        if ((DRY_RUN)); then printf 'DRY_RUN=status TARGET=%s WEB_PORT=25237\n' "$TARGET"; exit 0; fi
        info="$(curl --fail --silent --show-error --max-time 10 http://127.0.0.1:25237/tewi/build-info.json)"
        printf '%s' "$info" | jq -e '.commit | test("^[a-f0-9]{40}$")' >/dev/null \
            || die "served Web build-info is invalid"
        printf '%s\n' "$info" | jq -c '{commit,app_base,api_base}'
        ;;
    publish)
        [[ -d "$DIST" && ! -L "$DIST" ]] || die "built Web dist directory is unavailable"
        DIST="$(realpath -e -- "$DIST")"
        case "$DIST" in
            *r13-08*/apps/web/dist) ;;
            *) die "build source is not an R13-08 apps/web/dist directory" ;;
        esac
        case "$DIST" in *r13-07*|*prod*) die "refusing a protected or production Web source" ;; esac
        [[ "$REVISION" =~ ^[a-f0-9]{40}$ ]] || die "a full 40-character source revision is required"
        [[ -f "$DIST/index.html" && -f "$DIST/build-info.json" ]] || die "built Web entry files are missing"
        jq -e --arg sha "$REVISION" '.commit == $sha and .app_base == "/tewi/" and .api_base == "/tewi"' \
            "$DIST/build-info.json" >/dev/null || die "built Web metadata does not match the R13-08 release contract"
        require_preview
        if ((DRY_RUN)); then printf 'DRY_RUN=publish TARGET=%s REVISION=%s PORT=25237\n' "$TARGET" "$REVISION"; exit 0; fi
        WEB_PREVIOUS_SNAPSHOT="$BACKUP_DIR/web/predeploy-$STAMP"
        mkdir -p -m 700 "$(dirname "$WEB_PREVIOUS_SNAPSHOT")"
        cp -a -- "$SERVED_DIST" "$WEB_PREVIOUS_SNAPSHOT"
        chmod -R go-rwx "$WEB_PREVIOUS_SNAPSHOT"
        while IFS= read -r -d '' file; do
            relative=${file#"$DIST"/}
            case "$relative" in index.html|build-info.json) continue ;; esac
            install -D -m 644 -- "$file" "$SERVED_DIST/$relative"
        done < <(find "$DIST" -type f -print0)
        install -m 644 "$DIST/build-info.json" "$SERVED_DIST/.build-info.publish.$STAMP"
        mv -f -- "$SERVED_DIST/.build-info.publish.$STAMP" "$SERVED_DIST/build-info.json"
        install -m 644 "$DIST/index.html" "$SERVED_DIST/.index.publish.$STAMP"
        mv -f -- "$SERVED_DIST/.index.publish.$STAMP" "$SERVED_DIST/index.html"
        info="$(curl --fail --silent --show-error --max-time 10 http://127.0.0.1:25237/tewi/build-info.json)"
        printf '%s' "$info" | jq -e --arg sha "$REVISION" \
            '.commit == $sha and .app_base == "/tewi/" and .api_base == "/tewi"' >/dev/null \
            || die "served Web did not report the expected release"
        WEB_PREVIOUS_SNAPSHOT=""
        printf 'WEB_DEPLOYED=%s\n' "$REVISION"
        ;;
    rollback)
        [[ -n "$RESTORE_DIR" && -d "$RESTORE_DIR" && ! -L "$RESTORE_DIR" ]] || die "an exact saved R13-08 Web snapshot is required"
        RESTORE_DIR="$(realpath -e -- "$RESTORE_DIR")"
        [[ "$RESTORE_DIR" == "$BACKUP_DIR"/web/predeploy-* ]] || die "Web restore directory must be a saved R13-08 predeploy snapshot"
        [[ -f "$RESTORE_DIR/index.html" && -f "$RESTORE_DIR/build-info.json" ]] || die "saved Web metadata is incomplete"
        require_preview
        if ((DRY_RUN)); then printf 'DRY_RUN=rollback TARGET=%s\n' "$TARGET"; exit 0; fi
        restore_web_metadata "$RESTORE_DIR"
        printf 'WEB_ROLLED_BACK=YES\n'
        ;;
esac
