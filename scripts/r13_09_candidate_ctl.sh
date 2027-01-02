#!/usr/bin/env bash
# R13-09 isolated QQ candidate control tool (Aliyun host side).
# Scope: only the wmtewi-r13-09-r1 network, its PostgreSQL, the synthetic OneBot
# contract sink, the inaba-core-r13-09 container on 127.0.0.1:25246 and the R1
# nginx/Web preview on 127.0.0.1:25247. It never touches R13-07/R13-08 or production.
set +x +v
set -Eeuo pipefail
IFS=$'\n\t'
umask 077

die() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }

ACTION="${1:-}"; shift || true
SOURCE_DIR=/proj/wm/source/r13-09-windows-qq
R1_DIR=/proj/wm/r13-09-r1-runtime
STAGE=/proj/wm/staging/r13-09-cloud
CONFIG="$STAGE/config/core.env"
BACKUPS="$STAGE/backups"
NETWORK=wmtewi-r13-09-r1
# The R1 network is internal (no published ports); only the Core also joins this loopback-published edge.
EDGE_NETWORK=wmtewi-r13-09-edge
PG_CONTAINER=wmtewi-r13-09-r1-pg
CONTRACT_CONTAINER=wmtewi-r13-09-r1-contract
# DNS is disabled on the internal R1 network; the R1 Core and this candidate address the sink by its fixed IP.
CONTRACT_IP=10.89.16.7
CORE_CONTAINER=inaba-core-r13-09
CORE_PORT=25246
WEB_PORT=25247
SOCKET_HOST_DIR=/var/lib/r13-09-gte/embedding
SOCKET_CONTAINER_DIR=/run/wmtewi-embedding-r13-09
WORKER_SECRET=wmtewi-r13-09-worker-bootstrap
GTE_SECRET=wmtewi-r13-09-embedding-api-key
WORKER_ID=r13-09-web-01
EXPECTED_HEAD_REVISION=20270105_0045
PREVIOUS_REVISION=20270104_0044
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"

[[ "$EUID" -eq 0 ]] || die "run as root"
case "$ACTION" in
    secrets|prepare|backup|build|migrate|deploy|restart|contract|web|status|rollback-core|rollback-web|rollback-db) ;;
    *) die "usage: $0 {secrets|prepare|backup|build|migrate|deploy|restart|contract|web|status|rollback-core|rollback-web|rollback-db} [args]" ;;
esac
for name in "$STAGE" "$R1_DIR" "$SOURCE_DIR"; do
    case "$name" in *r13-07*|*r13-08*|*prod*) die "refusing protected path $name" ;; esac
done

revision() {
    git -C "$SOURCE_DIR" rev-parse HEAD
}

database_revision() {
    podman exec "$PG_CONTAINER" sh -c \
        'psql -X -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Atc "SELECT version_num FROM alembic_version LIMIT 1"'
}

env_value() {
    local file=$1 key=$2
    awk -v key="$key" 'index($0, "=") && substr($0, 1, index($0, "=") - 1) == key { print substr($0, index($0, "=") + 1); exit }' "$file"
}

wait_core_ready() {
    for _ in {1..90}; do
        if curl --fail --silent --max-time 3 "http://127.0.0.1:$CORE_PORT/health/capabilities" 2>/dev/null |
           jq -e '.database == "ok"' >/dev/null; then
            return 0
        fi
        sleep 1
    done
    return 1
}

# Podman's CNI backend applies --publish to every network of the Core in map order. A DNAT rule on the
# internal R1 network (unreachable from the host) can then win and black-hole 127.0.0.1:$CORE_PORT after a
# restart. Nothing on R1 publishes ports, so drop its portmap plugin. Only call with the Core stopped so the
# old rules were torn down by the previous configuration.
ensure_internal_network_unpublished() {
    local conf=/etc/cni/net.d/$NETWORK.conflist
    [[ -f "$conf" ]] || die "missing $conf"
    jq -e '.plugins | any(.type == "bridge")' "$conf" >/dev/null || die "unexpected $NETWORK configuration"
    if jq -e '.plugins | any(.type == "portmap")' "$conf" >/dev/null; then
        [[ "$(podman inspect "$CORE_CONTAINER" --format '{{.State.Running}}' 2>/dev/null || echo false)" == false ]] \
            || die "stop $CORE_CONTAINER before changing $NETWORK"
        cp -a "$conf" "$STAGE/$NETWORK.conflist.pre-$STAMP"
        jq '.plugins |= map(select(.type != "portmap"))' "$conf" > "$conf.new"
        chmod --reference="$conf" "$conf.new"; mv "$conf.new" "$conf"
        printf 'INTERNAL_NETWORK_PORTMAP=REMOVED BACKUP=%s\n' "$STAGE/$NETWORK.conflist.pre-$STAMP"
    fi
}

assert_core_port_on_edge_only() {
    local subnet
    subnet="$(podman network inspect "$NETWORK" | jq -r '.[0].subnets[0].subnet' | sed -E 's#\.[0-9]+/[0-9]+$#.#')"
    if iptables -t nat -S 2>/dev/null | grep -E -- "--dport $CORE_PORT .*--to-destination ${subnet//./\\.}" >/dev/null; then
        die "Core port $CORE_PORT still has a DNAT rule into internal network $NETWORK"
    fi
}

# Secret-bearing keys become per-revision Podman secrets; everything else is a plain env file.
runtime_args() {
    local rev=$1 dir=$2 line key value name
    RUNTIME_ARGS=()
    : > "$dir/runtime.env"
    while IFS= read -r line || [[ -n "$line" ]]; do
        [[ -z "$line" || "$line" == \#* ]] && continue
        key=${line%%=*}; value=${line#*=}
        [[ "$key" =~ ^[A-Z_][A-Z0-9_]*$ ]] || die "invalid environment key"
        if [[ "$key" =~ (_TOKEN|_SECRET|_API_KEY|_PASSWORD)$ || "$key" == DATABASE_URL ]]; then
            name="wmtewi-r13-09-${rev:0:8}-${key,,}-$STAMP"
            printf '%s' "$value" | podman secret create "$name" - >/dev/null
            RUNTIME_ARGS+=(--secret "$name,type=env,target=$key")
        else
            printf '%s\n' "$line" >> "$dir/runtime.env"
        fi
    done < "$CONFIG"
}

case "$ACTION" in
    secrets)
        # stdin: line 1 Worker bootstrap token, line 2 GTE Bearer. Never echoed.
        IFS= read -r worker_token; IFS= read -r gte_token
        [[ "$worker_token" =~ ^[A-Za-z0-9_-]{32,128}$ && "$gte_token" =~ ^[A-Za-z0-9_-]{32,128}$ ]] \
            || die "secrets must be 32-128 url-safe characters"
        for pair in "$WORKER_SECRET:$worker_token" "$GTE_SECRET:$gte_token"; do
            name=${pair%%:*}; value=${pair#*:}
            if podman secret exists "$name"; then
                podman secret rm "$name" >/dev/null
            fi
            printf '%s' "$value" | podman secret create "$name" - >/dev/null
        done
        install -d -m 700 /var/lib/r13-09-gte "$SOCKET_HOST_DIR"
        printf 'SECRETS_READY=%s,%s SOCKET_DIR=%s\n' "$WORKER_SECRET" "$GTE_SECRET" "$SOCKET_HOST_DIR"
        ;;
    prepare)
        install -d -m 700 "$STAGE" "$STAGE/config" "$BACKUPS"
        [[ -f "$R1_DIR/core.env" ]] || die "R1 core.env is missing"
        [[ -f "$CONFIG" ]] && cp -a "$CONFIG" "$CONFIG.pre-$STAMP"
        db_url="$(env_value "$R1_DIR/core.env" DATABASE_URL)"
        channel_token="$(env_value "$R1_DIR/core.env" QQ_CHANNEL_TOKEN)"
        allowlist="$(env_value "$R1_DIR/core.env" QQ_GROUP_ALLOWLIST)"
        [[ -n "$db_url" && -n "$channel_token" && -n "$allowlist" ]] || die "R1 runtime values are incomplete"
        # A third synthetic group carries the second independent rule set in the R13-09 acceptance.
        [[ ",$allowlist," == *",1900000102,"* ]] || allowlist="$allowlist,1900000102"
        napcat_token="$(head -c 32 /dev/urandom | base64 | tr -dc 'A-Za-z0-9' | head -c 40)"
        cat > "$CONFIG.tmp" <<EOF
APP_ENV=development
ALLOWED_HOSTS=127.0.0.1,localhost
DATABASE_URL=$db_url
LLM_PROVIDER_MODE=local_worker
WEB_MANAGED_MODELS_ENABLED=true
WEB_POOL_WORKER_ID=$WORKER_ID
INABA_WORKER_SERVICE_TOKEN_FILE=/run/secrets/r13-09-worker-bootstrap
WEB_LOCAL_CONTEXT_TOKENS=8192
WEB_TTS_VOICE_NAME=因幡未梦v1
EMBEDDING_UNIX_SOCKET=$SOCKET_CONTAINER_DIR/gte.sock
EMBEDDING_MODEL=Alibaba-NLP/gte-Qwen2-1.5B-instruct
EMBEDDING_DIMENSION=1536
PERSONAL_GTE_ENABLED=true
PERSONAL_BACKGROUND_WORK_ENABLED=true
PERSONAL_GTE_CHAT_TIMEOUT_SECONDS=2
EXTERNAL_MODEL_ENDPOINTS=[]
EXTERNAL_MODEL_INTERNAL_ENDPOINTS=[]
QQ_CHANNEL_TOKEN=$channel_token
QQ_CHAT_MODE=LOCAL_ONLY
QQ_ALLOW_EXTERNAL_ANALYSIS=false
QQ_GROUP_ENABLED=true
QQ_GROUP_ALLOWLIST=$allowlist
QQ_BATCH_WINDOW_MS=1000
QQ_BATCH_MAX_WAIT_MS=3000
QQ_BATCH_MAX_ITEMS=5
QQ_KNOWN_BOT_USER_IDS=1900009999
QQ_PRIVATE_PERSONAL_MEMORY_ENABLED=true
QQ_OUTBOUND_ENABLED=true
QQ_NAPCAT_API_BASE_URL=http://$CONTRACT_IP:8081
QQ_NAPCAT_ACCESS_TOKEN=$napcat_token
QQ_BROKER_ENABLED=false
EOF
        chmod 600 "$CONFIG.tmp"; mv -f "$CONFIG.tmp" "$CONFIG"
        printf 'CONFIG_READY=%s KEYS=%s\n' "$CONFIG" "$(cut -d= -f1 "$CONFIG" | paste -sd, -)"
        ;;
    backup)
        dir="$BACKUPS/pre-r13-09-w01-$STAMP"
        install -d -m 700 "$dir"
        current="$(database_revision)"
        podman exec "$PG_CONTAINER" sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc' > "$dir/database-$current.dump"
        [[ -s "$dir/database-$current.dump" ]] || die "database dump is empty"
        podman exec -i "$PG_CONTAINER" pg_restore --list < "$dir/database-$current.dump" >/dev/null \
            || die "database dump is unreadable"
        cp -a "$R1_DIR/nginx.conf" "$dir/nginx.conf"
        cp -a "$R1_DIR/www" "$dir/www"
        printf '%s\n' "$current" > "$dir/database-revision.txt"
        (cd "$dir" && find . -type f ! -name SHA256SUMS -print0 | sort -z | xargs -0 sha256sum > SHA256SUMS)
        printf 'BACKUP_READY=%s DATABASE_REVISION=%s\n' "$dir" "$current"
        ;;
    build)
        [[ -z "$(git -C "$SOURCE_DIR" status --porcelain)" ]] || die "source worktree must be clean"
        [[ "$(git -C "$SOURCE_DIR" branch --show-current)" == integration/wmtewi-r13-09-windows-qq ]] \
            || die "source must be the R13-09 Windows QQ integration branch"
        rev="$(revision)"; image="localhost/inaba-core-r13-09:${rev:0:8}"
        podman build --pull=never --label "org.opencontainers.image.revision=$rev" \
            --tag "$image" --file "$SOURCE_DIR/Containerfile" "$SOURCE_DIR" >/dev/null
        printf 'CORE_IMAGE_BUILT=%s REVISION=%s\n' "$image" "$rev"
        ;;
    migrate)
        rev="$(revision)"; image="localhost/inaba-core-r13-09:${rev:0:8}"
        [[ -f "$CONFIG" ]] || die "run prepare first"
        ls -d "$BACKUPS"/pre-r13-09-w01-* >/dev/null 2>&1 || die "a verified backup is required before migration"
        before="$(database_revision)"
        db_url="$(env_value "$CONFIG" DATABASE_URL)"
        secret="wmtewi-r13-09-migrate-$STAMP"
        printf '%s' "$db_url" | podman secret create "$secret" - >/dev/null
        podman run --rm --network "$NETWORK" --secret "$secret,type=env,target=DATABASE_URL" \
            "$image" alembic upgrade head > "$STAGE/migration-$STAMP.log" 2>&1 || {
            podman secret rm "$secret" >/dev/null; die "migration failed; see migration log"; }
        podman secret rm "$secret" >/dev/null
        after="$(database_revision)"
        [[ "$after" == "$EXPECTED_HEAD_REVISION" ]] || die "unexpected revision after migration: $after"
        printf 'MIGRATED=%s->%s\n' "$before" "$after"
        ;;
    deploy)
        rev="$(revision)"; image="localhost/inaba-core-r13-09:${rev:0:8}"
        [[ "$(database_revision)" == "$EXPECTED_HEAD_REVISION" ]] || die "database is not at $EXPECTED_HEAD_REVISION"
        podman secret exists "$WORKER_SECRET" && podman secret exists "$GTE_SECRET" || die "run secrets first"
        [[ -d "$SOCKET_HOST_DIR" && "$(stat -c '%a' "$SOCKET_HOST_DIR")" == 700 ]] || die "GTE socket directory must be 0700"
        preserved=""
        if podman container exists "$CORE_CONTAINER"; then
            old="$(podman inspect "$CORE_CONTAINER" --format '{{index .Config.Labels "org.opencontainers.image.revision"}}')"
            preserved="$CORE_CONTAINER-pre-${old:0:8}-$STAMP"
            podman stop --time 10 "$CORE_CONTAINER" >/dev/null
            podman rename "$CORE_CONTAINER" "$preserved"
        fi
        ensure_internal_network_unpublished
        rundir="$(mktemp -d "$STAGE/runtime-$STAMP.XXXX")"
        runtime_args "$rev" "$rundir"
        podman network exists "$EDGE_NETWORK" || podman network create "$EDGE_NETWORK" >/dev/null
        mount_suffix=:ro
        [[ "$(getenforce 2>/dev/null || echo Disabled)" != Enforcing ]] || mount_suffix=:ro,z
        podman run --detach --name "$CORE_CONTAINER" --network "$EDGE_NETWORK" --network "$NETWORK" \
            --publish "127.0.0.1:$CORE_PORT:8080" --pids-limit 2048 --shm-size 64m --restart=no \
            --label "org.opencontainers.image.revision=$rev" \
            --env-file "$rundir/runtime.env" "${RUNTIME_ARGS[@]}" \
            --secret "$WORKER_SECRET,target=r13-09-worker-bootstrap,uid=0,gid=0,mode=0400" \
            --secret "$GTE_SECRET,type=env,target=EMBEDDING_API_KEY" \
            --volume "$SOCKET_HOST_DIR:$SOCKET_CONTAINER_DIR$mount_suffix" \
            "$image" >/dev/null
        rm -rf -- "$rundir"
        if ! wait_core_ready; then
            printf 'CORE_NOT_READY; preserved=%s\n' "${preserved:-none}" >&2
            podman logs --tail 30 "$CORE_CONTAINER" 2>&1 | sed -E 's/(token|key|password)=[^ ]+/\1=<redacted>/Ig' >&2
            exit 1
        fi
        printf '%s\t%s\t%s\n' "$rev" "${preserved:-none}" "$STAMP" >> "$STAGE/deployments.tsv"
        printf 'CORE_READY=%s REVISION=%s PRESERVED=%s\n' "$CORE_CONTAINER" "$rev" "${preserved:-none}"
        ;;
    restart)
        stop_timeout="${1:-10}"
        [[ "$stop_timeout" =~ ^[0-9]{1,3}$ ]] || die "stop timeout must be whole seconds"
        podman container exists "$CORE_CONTAINER" || die "$CORE_CONTAINER does not exist"
        podman stop --time "$stop_timeout" "$CORE_CONTAINER" >/dev/null
        ensure_internal_network_unpublished
        podman start "$CORE_CONTAINER" >/dev/null
        wait_core_ready || die "restarted Core is not reachable on 127.0.0.1:$CORE_PORT"
        assert_core_port_on_edge_only
        printf 'CORE_RESTARTED=%s STOP_TIMEOUT=%s\n' "$CORE_CONTAINER" "$stop_timeout"
        ;;
    contract)
        rev="$(revision)"; image="localhost/inaba-core-r13-09:${rev:0:8}"
        old_id="$(podman inspect "$CONTRACT_CONTAINER" --format '{{.Id}}')"
        preserved="$CONTRACT_CONTAINER-pre-$STAMP"
        podman stop --time 5 "$CONTRACT_CONTAINER" >/dev/null
        podman rename "$CONTRACT_CONTAINER" "$preserved"
        podman run --detach --name "$CONTRACT_CONTAINER" --network "$NETWORK" --ip "$CONTRACT_IP" --restart=no \
            --workdir /app/scripts --label "org.opencontainers.image.revision=$rev" \
            -v "$SOURCE_DIR/scripts/r13_09_onebot_contract.py:/app/scripts/r13_09_onebot_contract.py:ro" \
            "$image" uvicorn r13_09_onebot_contract:app --host 0.0.0.0 --port 8081 >/dev/null
        for _ in {1..30}; do
            if podman exec "$CORE_CONTAINER" python -c "import httpx,sys; r=httpx.get('http://$CONTRACT_IP:8081/health',timeout=2); sys.exit(r.json().get('kind')!='synthetic-contract')" 2>/dev/null; then
                printf 'CONTRACT_READY=%s PRESERVED=%s(%s)\n' "$CONTRACT_CONTAINER" "$preserved" "${old_id:0:12}"
                exit 0
            fi
            sleep 1
        done
        die "contract sink did not become healthy"
        ;;
    web)
        dist="${1:-}"; rev="$(revision)"
        [[ -d "$dist" && -f "$dist/index.html" && -f "$dist/build-info.json" ]] || die "web dist directory is required"
        jq -e --arg sha "$rev" '.commit == $sha and .app_base == "/tewi/" and .api_base == "/tewi"' \
            "$dist/build-info.json" >/dev/null || die "web build-info does not match $rev"
        cp -a "$R1_DIR/nginx.conf" "$STAGE/nginx.conf.pre-$STAMP"
        cp -a "$R1_DIR/www" "$STAGE/www.pre-$STAMP"
        sed -i -E "s#proxy_pass http://unix:[^;]*;#proxy_pass http://127.0.0.1:$CORE_PORT;#" "$R1_DIR/nginx.conf"
        grep -q "proxy_pass http://127.0.0.1:$CORE_PORT;" "$R1_DIR/nginx.conf" || die "nginx proxy target not updated"
        nginx -p "$R1_DIR/" -c nginx.conf -t >/dev/null 2>&1 || {
            cp -a "$STAGE/nginx.conf.pre-$STAMP" "$R1_DIR/nginx.conf"; die "nginx config test failed; restored"; }
        rm -rf "$R1_DIR/www/tewi.new"; cp -r "$dist" "$R1_DIR/www/tewi.new"
        chmod -R a+rX "$R1_DIR/www/tewi.new"
        mv "$R1_DIR/www/tewi" "$R1_DIR/www/tewi.old-$STAMP"; mv "$R1_DIR/www/tewi.new" "$R1_DIR/www/tewi"
        nginx -p "$R1_DIR/" -c nginx.conf -s reload
        sleep 1
        curl --fail --silent --max-time 5 "http://127.0.0.1:$WEB_PORT/tewi/build-info.json" | jq -e --arg sha "$rev" '.commit == $sha' >/dev/null \
            || die "served Web does not report $rev"
        curl --fail --silent --max-time 5 "http://127.0.0.1:$WEB_PORT/tewi/health" >/dev/null || die "Web proxy to Core failed"
        printf 'WEB_READY=%s NGINX_BACKUP=%s\n' "$rev" "$STAGE/nginx.conf.pre-$STAMP"
        ;;
    status)
        printf 'DATABASE_REVISION=%s\n' "$(database_revision)"
        if podman container exists "$CORE_CONTAINER"; then
            podman inspect "$CORE_CONTAINER" | jq -c '.[0] | {name:.Name,running:.State.Running,image:.ImageName,
                revision:.Config.Labels["org.opencontainers.image.revision"],network:(.NetworkSettings.Networks|keys),
                port:.HostConfig.PortBindings["8080/tcp"][0]}'
            podman exec -i "$CORE_CONTAINER" python - <<'PY'
import os
import httpx
print("WORKER_BINDING=" + ("READY" if os.environ.get("WEB_POOL_WORKER_ID") == "r13-09-web-01" else "MISMATCH"))
for key in ("QQ_CHAT_MODE", "QQ_OUTBOUND_ENABLED", "QQ_BROKER_ENABLED", "PERSONAL_GTE_ENABLED", "LLM_PROVIDER_MODE"):
    print(f"{key}={os.environ.get(key)}")
state = "NOT_CONFIGURED"
try:
    with httpx.Client(transport=httpx.HTTPTransport(uds=os.environ["EMBEDDING_UNIX_SOCKET"]), base_url="http://gte", timeout=2) as client:
        status = client.get("/v1/status", headers={"Authorization": "Bearer " + os.environ["EMBEDDING_API_KEY"]})
        body = status.json() if status.status_code == 200 else {}
        state = "READY" if body.get("model_ready") and body.get("dimensions") == 1536 else f"HTTP_{status.status_code}"
except httpx.RequestError:
    state = "PENDING"
print(f"REVERSE_GTE={state}")
r = httpx.get(os.environ["QQ_NAPCAT_API_BASE_URL"] + "/health", timeout=2)
print("OUTBOUND_SINK=" + str(r.json().get("kind")))
PY
        else
            printf 'CORE=ABSENT\n'
        fi
        curl --silent --max-time 5 "http://127.0.0.1:$WEB_PORT/tewi/build-info.json" | jq -c . || printf 'WEB=UNREACHABLE\n'
        ;;
    rollback-core)
        target="${1:-}"
        [[ "$target" == "$CORE_CONTAINER-pre-"* ]] && podman container exists "$target" || die "an exact preserved Core is required"
        failed="$CORE_CONTAINER-failed-$STAMP"
        podman stop --time 10 "$CORE_CONTAINER" >/dev/null; podman rename "$CORE_CONTAINER" "$failed"
        ensure_internal_network_unpublished
        podman rename "$target" "$CORE_CONTAINER"; podman start "$CORE_CONTAINER" >/dev/null
        wait_core_ready || die "restored Core is not ready"
        printf 'ROLLED_BACK_CORE=%s PRESERVED_FAILED=%s\n' "$target" "$failed"
        ;;
    rollback-web)
        conf="${1:-}"; www="${2:-}"
        [[ "$conf" == "$STAGE/nginx.conf.pre-"* && -f "$conf" && -d "$www/tewi" ]] || die "saved nginx.conf and www snapshot are required"
        cp -a "$conf" "$R1_DIR/nginx.conf"
        mv "$R1_DIR/www/tewi" "$R1_DIR/www/tewi.rolledback-$STAMP"; cp -a "$www/tewi" "$R1_DIR/www/tewi"
        nginx -p "$R1_DIR/" -c nginx.conf -t >/dev/null 2>&1 && nginx -p "$R1_DIR/" -c nginx.conf -s reload
        printf 'ROLLED_BACK_WEB=YES\n'
        ;;
    rollback-db)
        dump="${1:-}"
        [[ -f "$dump" && "$dump" == "$BACKUPS"/pre-r13-09-w01-*/database-*.dump ]] || die "an exact backup dump is required"
        podman container exists "$CORE_CONTAINER" && podman stop --time 10 "$CORE_CONTAINER" >/dev/null || true
        printf 'Stop every Core that uses %s, then restore with:\n' "$PG_CONTAINER"
        printf '  podman exec -i %s sh -c '\''pg_restore --clean --if-exists -U "$POSTGRES_USER" -d "$POSTGRES_DB"'\'' < %s\n' "$PG_CONTAINER" "$dump"
        ;;
esac
