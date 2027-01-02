set -eu
profile="${4:-r13-07}"
case "$profile:$2:$3" in
    r13-07:*:r13-07-*|r13-08:25236:r13-08-*|r13-09:25246:r13-09-*) ;;
    *) echo 'Unexpected isolated Core profile' >&2; exit 1 ;;
esac
core="inaba-core-$profile"
img=$(podman inspect --format '{{.Image}}' "$core")
revision=$(podman image inspect --format '{{ index .Labels "org.opencontainers.image.revision" }}' "$img")
test "$revision" = "$1"
test "$(podman port "$core" 8080/tcp)" = "127.0.0.1:$2"
printf 'CORE_SHA=%s\n' "$revision"
podman exec -i "$core" python - "$3" "$profile" <<'PY'
import os
import sys
import httpx

binding = os.environ.get("WEB_POOL_WORKER_ID")
if binding != sys.argv[1] and (binding or sys.argv[2] == "r13-07"):
    raise SystemExit("Candidate Core Worker binding mismatch")
print(f"WORKER_BINDING={'READY' if binding else 'NOT_CONFIGURED'}")
print("EXTERNAL_PROVIDER_CONFIGURATION=" + (
    "ENDPOINT_POLICY_PRESENT" if any(os.environ.get(k) not in (None, "", "[]")
                                     for k in ("EXTERNAL_MODEL_ENDPOINTS", "EXTERNAL_MODEL_INTERNAL_ENDPOINTS"))
    else "NOT_CONFIGURED"
))
if sys.argv[2] in ("r13-08", "r13-09"):
    from apps.control_api.dependencies import SessionLocal
    from packages.persistence.config import settings
    from packages.persistence.models import ManagedModel, ManagedProvider
    from sqlalchemy import select

    with SessionLocal() as db:
        enabled = [provider.config for model, provider in db.execute(select(ManagedModel, ManagedProvider)
                   .join(ManagedProvider)) if model.config.get("enabled") and provider.config.get("enabled")]
    def contract(provider):
        return (provider.get("internal") and "contract" in provider.get("name", "").lower()
                and provider.get("endpoint") in settings.external_model_internal_endpoints)

    print("ENABLED_PROVIDER_SCOPE=" + ("NONE" if not enabled else
          "CONTRACT_ONLY" if all(map(contract, enabled)) else "OTHER_PROVIDER_ENABLED"))
    print("MODEL_MODE=PER_SESSION_DEFAULT_LOCAL_ONLY")
profile = sys.argv[2]
socket_path = os.environ.get("EMBEDDING_UNIX_SOCKET")
api_key = os.environ.get("EMBEDDING_API_KEY")
state = "UNVERIFIED"
if profile in ("r13-08", "r13-09"):
    state = "PENDING" if socket_path and api_key else "NOT_CONFIGURED"
try:
    if not socket_path or not api_key:
        raise KeyError("Embedding channel is not configured")
    with httpx.Client(transport=httpx.HTTPTransport(uds=socket_path),
                      base_url="http://gte", timeout=2) as client:
        headers = {"Authorization": "Bearer " + api_key}
        status = client.get("/v1/status", headers=headers)
        models = client.get("/v1/models", headers=headers)
        if status.status_code == models.status_code == 200:
            if profile in ("r13-08", "r13-09"):
                state = "UNAVAILABLE"
            body = status.json()
            model = "Alibaba-NLP/gte-Qwen2-1.5B-instruct"
            if (body["model_ready"] and body["dimensions"] == 1536 and body["device"] == "cpu"
                    and model in [item["id"] for item in models.json()["data"]]):
                state = "READY"
        elif status.status_code == 401 or models.status_code == 401:
            state = "UNAUTHORIZED"
        elif profile in ("r13-08", "r13-09"):
            state = "UNAVAILABLE"
except httpx.RequestError:
    if profile in ("r13-08", "r13-09"):
        state = "PENDING"
except (KeyError, ValueError):
    if profile in ("r13-08", "r13-09"):
        state = "UNAVAILABLE" if socket_path and api_key else "NOT_CONFIGURED"
print(f"REVERSE_GTE={state}")
for setting in ("PERSONAL_GTE_ENABLED", "PERSONAL_BACKGROUND_WORK_ENABLED", "WEB_MANAGED_MODELS_ENABLED"):
    print(f"{setting}={os.environ.get(setting, '').lower() in ('true', '1')}")
PY
