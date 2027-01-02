#!/usr/bin/env bash
# R13-09 isolated NapCat candidate control tool (new Aliyun host, rootful podman).
# Scope: only the historical NapCat 4.18.28 / LinuxQQ 3.2.32 image restored from the
# Windows archive, the wmtewi-r13-09-napcat network, a fresh QQ-home volume and the
# candidate directory. It never touches R13-07/R13-08/R13-09 Cores, production or the
# old server, never logs in automatically and never prints tokens or QR-code URLs.
set +x +v
set -Eeuo pipefail
IFS=$'\n\t'
umask 077

die() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }

ACTION="${1:-}"; shift || true
ROOT=/proj/wm/r13-09-napcat-candidate
IMAGE_TAR="$ROOT/image/napcat-independent-v4.18.28-f0599fb-qq3.2.32-amd64.image.tar"
IMAGE_TAR_SHA256=8f0d0501a080126e887c5074ad9e1905cd195c7e28cf9a7803511b8c2e067e88
IMAGE_TAR_SIZE=788362240
IMAGE_ID=46e35fa94bbf5b138ac69d6f81f670357344a6ce52a87a7dfcb9d1bdf8b7873e
IMAGE_REF=docker.io/library/inaba-napcat-independent:v4.18.28-f0599fb-qq3.2.32-amd64
EXPECTED_DIFF_IDS="sha256:2573e0d8158209ed54ab25c87bcdcb00bd3d2539246960a3d592a1c599d70465
sha256:c95b8ec02eb93f27f291c0712ff39b19f1e627002cc756bd8c308dca809e8bd6
sha256:d9ad0992d86ecdbc62c63b94421ac4f87dfb4e999c7afcf051fd60529eb7a1c2
sha256:ab1717ce7a5fce2b8acd06a3b42b4819939231af781052902df291a9706acbd5
sha256:7ddb04e44d80ed0c2f79f0f3383a597600f02b4c0657bb8defbd26e4693b137d
sha256:2b9fd94c57e9759029c7959b03083b60e72ae005c6610c8b2e2e443f900bfda3
sha256:b08c719c349e66f5dbebbc59e122dd1f87e36dcbcf4dfa9c9b92d4f9398a67b3
sha256:afb188a8d71eda0aca5a932ecee2cf593d438ff6c544f32419399bef960eb7ba"
CONTAINER=wmtewi-r13-09-napcat-candidate
HOSTNAME_IN_CONTAINER=napcat-r13-09
NETWORK=wmtewi-r13-09-napcat
VOLUME=wmtewi-r13-09-napcat-qq-home
CONFIG_DIR="$ROOT/config"
SECRETS_DIR="$ROOT/secrets"
WEBUI_PORT=16099
# Future Core alias on $NETWORK; the callback stays disabled until wiring is separately approved.
CALLBACK_URL_DEFAULT=http://inaba-core-r13-09-qq:8080/channels/qq/onebot/events

[[ "$EUID" -eq 0 ]] || die "run as root"
case "$ACTION" in
    verify-image|secrets|configure|create|status|login-status|start|stop|logs|rollback) ;;
    *) die "usage: $0 {verify-image|secrets|configure|create|status|login-status|start --approved-login-window|stop|logs [lines]|rollback}" ;;
esac

redact() {
    # QR payloads, login URLs and anything token-like never leave the host unredacted.
    sed -E \
        -e 's#https?://[^ ]*(qrcode|txz\.qq\.com|ptlogin|ptqrshow|/api/QQLogin)[^ ]*#<REDACTED_LOGIN_URL>#Ig' \
        -e 's#(token|credential|authorization|cookie|password|secret)([^A-Za-z0-9]{1,4})[^ ,"}]+#\1\2<REDACTED>#Ig' \
        -e 's#([?&]access_token=)[^& ]+#\1<REDACTED>#Ig' \
        -e 's#[0-9a-f]{40,}#<REDACTED_HEX>#Ig'
}

container_exists() { podman container exists "$CONTAINER"; }
container_state() { container_exists && podman inspect "$CONTAINER" --format '{{.State.Status}}' || echo absent; }
read_secret() { [[ -s "$SECRETS_DIR/$1" ]] || die "missing secret $1 (run: $0 secrets)"; tr -d '\n' < "$SECRETS_DIR/$1"; }

verify_image() {
    local actual
    if [[ -f "$IMAGE_TAR" ]]; then
        [[ "$(stat -c %s "$IMAGE_TAR")" == "$IMAGE_TAR_SIZE" ]] || die "image tar size mismatch"
        [[ "$(sha256sum "$IMAGE_TAR" | awk '{print $1}')" == "$IMAGE_TAR_SHA256" ]] || die "image tar sha256 mismatch"
        echo "image_tar=PASS size=$IMAGE_TAR_SIZE sha256=$IMAGE_TAR_SHA256"
    else
        echo "image_tar=ABSENT (podman storage is authoritative)"
    fi
    podman image exists "$IMAGE_ID" || die "image $IMAGE_ID not loaded (podman load -i $IMAGE_TAR)"
    [[ "$(podman image inspect "$IMAGE_ID" --format '{{.Id}}')" == "$IMAGE_ID" ]] || die "image id mismatch"
    actual="$(podman image inspect "$IMAGE_ID" --format '{{range .RootFS.Layers}}{{println .}}{{end}}' | sed '/^$/d')"
    [[ "$actual" == "$EXPECTED_DIFF_IDS" ]] || die "diff_ids mismatch"
    echo "image_id=PASS $IMAGE_ID"
    echo "diff_ids=PASS $(printf '%s\n' "$actual" | wc -l) layers"
}

make_secrets() {
    install -d -m 0700 "$SECRETS_DIR"
    local name
    # webui: NapCat WebUI login; onebot_http: Core -> NapCat Bearer (QQ_NAPCAT_ACCESS_TOKEN);
    # callback_signing: NapCat -> Core X-Signature HMAC key (Core QQ_CHANNEL_TOKEN).
    for name in webui.token onebot_http.token callback_signing.token; do
        if [[ -s "$SECRETS_DIR/$name" ]]; then
            echo "secret $name: kept"
        else
            openssl rand -hex 32 > "$SECRETS_DIR/$name"
            chmod 0600 "$SECRETS_DIR/$name"
            echo "secret $name: generated"
        fi
    done
}

write_configs() {
    local callback_url="${CALLBACK_URL:-$CALLBACK_URL_DEFAULT}" callback_enable="${CALLBACK_ENABLE:-false}"
    [[ "$callback_enable" == true || "$callback_enable" == false ]] || die "CALLBACK_ENABLE must be true|false"
    [[ "$(container_state)" != running ]] || die "stop the candidate before rewriting its config"
    install -d -m 0700 "$CONFIG_DIR"
    WEBUI_TOKEN="$(read_secret webui.token)" ONEBOT_TOKEN="$(read_secret onebot_http.token)" \
    CALLBACK_TOKEN="$(read_secret callback_signing.token)" CALLBACK_URL="$callback_url" \
    CALLBACK_ENABLE="$callback_enable" CONFIG_DIR="$CONFIG_DIR" WEBUI_PORT_IN=6099 python3 - <<'PY'
import json, os
d = os.environ["CONFIG_DIR"]
def write(name, data):
    path = os.path.join(d, name)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)
        fh.write("\n")
    os.chmod(path, 0o600)
write("webui.json", {"host": "0.0.0.0", "port": int(os.environ["WEBUI_PORT_IN"]), "prefix": "",
                     "token": os.environ["WEBUI_TOKEN"], "loginRate": 3})
write("napcat.json", {"fileLog": False, "consoleLog": True, "fileLogLevel": "error", "consoleLogLevel": "info",
                      "packetBackend": "auto", "packetServer": "", "o3HookMode": 1,
                      "bypass": {k: False for k in ("hook", "window", "module", "process", "container", "js")}})
write("napcat_protocol.json", {"enable": False, "network": {"httpServers": [], "websocketServers": [], "websocketClients": []}})
write("onebot11.json", {
    "network": {
        "httpServers": [{"name": "wmtewi-core-outbound", "enable": True, "host": "0.0.0.0", "port": 3000,
                         "enableCors": False, "enableWebsocket": False, "messagePostFormat": "array",
                         "token": os.environ["ONEBOT_TOKEN"], "debug": False}],
        "httpSseServers": [], "websocketServers": [], "websocketClients": [], "plugins": [],
        "httpClients": [{"name": "wmtewi-core-signed-callback", "enable": os.environ["CALLBACK_ENABLE"] == "true",
                         "url": os.environ["CALLBACK_URL"], "messagePostFormat": "array", "reportSelfMessage": False,
                         "token": os.environ["CALLBACK_TOKEN"], "debug": False}],
    },
    "musicSignUrl": "", "enableLocalFile2Url": False, "parseMultMsg": False, "imageDownloadProxy": "",
    "timeout": {"baseTimeout": 10000, "uploadSpeedKBps": 256, "downloadSpeedKBps": 256, "maxTimeout": 1800000},
})
PY
    # Account-specific copies are derived from onebot11.json after login; keep them in sync on reconfigure.
    local f
    for f in "$CONFIG_DIR"/onebot11_*.json; do
        [[ -e "$f" ]] || continue
        cp "$CONFIG_DIR/onebot11.json" "$f"
    done
    echo "configs written: webui.json napcat.json napcat_protocol.json onebot11.json callback_enable=$callback_enable"
}

create_candidate() {
    verify_image
    container_exists && die "$CONTAINER already exists; refusing to recreate"
    [[ -s "$CONFIG_DIR/onebot11.json" && -s "$CONFIG_DIR/webui.json" ]] || die "run: $0 configure"
    ! ss -ltnH | awk '{print $4}' | grep -qE "[:.]$WEBUI_PORT\$" || die "127.0.0.1:$WEBUI_PORT already in use"
    podman network exists "$NETWORK" || podman network create --driver bridge --label wmtewi.scope=r13-09-napcat "$NETWORK" >/dev/null
    podman volume exists "$VOLUME" || podman volume create --label wmtewi.scope=r13-09-napcat "$VOLUME" >/dev/null
    [[ -z "$(podman volume inspect "$VOLUME" --format '{{.Mountpoint}}' | xargs ls -A)" ]] || die "$VOLUME is not empty"
    podman create --name "$CONTAINER" --hostname "$HOSTNAME_IN_CONTAINER" \
        --label wmtewi.scope=r13-09-napcat --label wmtewi.login=manual-only \
        --network "$NETWORK" --publish "127.0.0.1:$WEBUI_PORT:6099" \
        --restart=no --security-opt no-new-privileges \
        --cap-drop NET_RAW --cap-drop MKNOD --cap-drop AUDIT_WRITE --cap-drop SYS_CHROOT --cap-drop SETFCAP \
        --memory 3g --memory-swap 3g --pids-limit 2048 --shm-size 512m \
        --log-driver k8s-file --log-opt max-size=20mb \
        --env NAPCAT_UID=1000 --env NAPCAT_GID=1000 --env TZ=Asia/Shanghai \
        --volume "$CONFIG_DIR:/app/napcat/config:rw" \
        --volume "$VOLUME:/app/.config/QQ:rw" \
        "$IMAGE_ID" >/dev/null
    echo "created $CONTAINER (not started)"
    status
}

status() {
    echo "container=$CONTAINER state=$(container_state)"
    if container_exists; then
        podman inspect "$CONTAINER" --format 'image={{.Image}}
privileged={{.HostConfig.Privileged}} restart={{.HostConfig.RestartPolicy.Name}} security_opt={{.HostConfig.SecurityOpt}}
ports={{range $p, $b := .HostConfig.PortBindings}}{{$p}}->{{range $b}}{{.HostIP}}:{{.HostPort}} {{end}}{{end}}
networks={{range $n, $_ := .NetworkSettings.Networks}}{{$n}} {{end}}
mounts={{range .Mounts}}{{.Destination}}<={{if .Name}}volume:{{.Name}}{{else}}{{.Source}}{{end}} {{end}}'
    fi
    podman network exists "$NETWORK" && echo "network=$NETWORK present" || echo "network=$NETWORK absent"
    podman volume exists "$VOLUME" && echo "volume=$VOLUME present" || echo "volume=$VOLUME absent"
    if [[ "$(container_state)" == running ]]; then
        echo "webui_http=$(curl -s -o /dev/null -w '%{http_code}' --max-time 5 "http://127.0.0.1:$WEBUI_PORT/webui/" || echo unreachable)"
    fi
}

login_status() {
    [[ "$(container_state)" == running ]] || { echo "login=UNAVAILABLE (container not running)"; return 0; }
    local hash credential
    hash="$(printf '%s.napcat' "$(read_secret webui.token)" | sha256sum | awk '{print $1}')"
    credential="$(curl -fsS --max-time 10 -H 'Content-Type: application/json' \
        --data-binary "{\"hash\":\"$hash\"}" "http://127.0.0.1:$WEBUI_PORT/api/auth/login" | jq -r '.data.Credential // empty')" || true
    [[ -n "$credential" ]] || { echo "login=UNAVAILABLE (webui auth failed)"; return 0; }
    curl -fsS --max-time 10 -X POST -H "Authorization: Bearer $credential" \
        "http://127.0.0.1:$WEBUI_PORT/api/QQLogin/CheckLoginStatus" \
        | jq -r '"isLogin=\(.data.isLogin) coreReady=\(.data.coreReady // "n/a") loginPhase=\(.data.loginPhase // "n/a") isOffline=\(.data.isOffline // "n/a") qrcode_available=\((.data.qrcodeurl // "") != "") loginError=\(.data.loginError // "")"' \
        | redact
}

start_candidate() {
    [[ "${1:-}" == --approved-login-window ]] || die "start requires --approved-login-window (manual QR login must be separately authorised)"
    verify_image >/dev/null
    container_exists || die "$CONTAINER absent (run: $0 create)"
    podman start "$CONTAINER" >/dev/null
    echo "started $CONTAINER; WebUI only on 127.0.0.1:$WEBUI_PORT (use an SSH local forward)"
}

case "$ACTION" in
    verify-image) verify_image ;;
    secrets) make_secrets ;;
    configure) write_configs ;;
    create) create_candidate ;;
    status) status ;;
    login-status) login_status ;;
    start) start_candidate "${1:-}" ;;
    stop)
        if [[ "$(container_state)" == running ]]; then podman stop -t 30 "$CONTAINER" >/dev/null; fi
        echo "state=$(container_state)" ;;
    logs) container_exists || die "$CONTAINER absent"; podman logs --tail "${1:-200}" "$CONTAINER" 2>&1 | redact ;;
    rollback)
        # Non-destructive: stop NapCat and disable the callback; image, volume and container stay for audit.
        if [[ "$(container_state)" == running ]]; then podman stop -t 30 "$CONTAINER" >/dev/null; fi
        if [[ -s "$CONFIG_DIR/onebot11.json" ]]; then CALLBACK_ENABLE=false write_configs >/dev/null; fi
        echo "rollback: $CONTAINER state=$(container_state); callback disabled; Core QQ outbound must stay off"
        echo "rollback: removal requires explicit operator action: podman rm $CONTAINER; podman volume rm $VOLUME; podman network rm $NETWORK" ;;
esac
