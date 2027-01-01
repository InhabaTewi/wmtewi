set -eu
core=inaba-core-r13-07
img=$(podman inspect --format '{{.Image}}' "$core")
test "$(podman image inspect --format '{{ index .Labels "org.opencontainers.image.revision" }}' "$img")" = "$1"
test "$(podman port "$core" 8080/tcp)" = "127.0.0.1:$2"
podman exec -i "$core" python - "$3" <<'PY'
import os
import sys
import httpx

if os.environ.get("WEB_POOL_WORKER_ID") != sys.argv[1]:
    raise SystemExit("Candidate Core Worker binding mismatch")
state = "UNVERIFIED"
try:
    with httpx.Client(transport=httpx.HTTPTransport(uds=os.environ["EMBEDDING_UNIX_SOCKET"]),
                      base_url="http://gte", timeout=2) as client:
        headers = {"Authorization": "Bearer " + os.environ["EMBEDDING_API_KEY"]}
        status = client.get("/v1/status", headers=headers)
        models = client.get("/v1/models", headers=headers)
        if status.status_code == models.status_code == 200:
            body = status.json()
            model = "Alibaba-NLP/gte-Qwen2-1.5B-instruct"
            if (body["model_ready"] and body["dimensions"] == 1536 and body["device"] == "cpu"
                    and model in [item["id"] for item in models.json()["data"]]):
                state = "READY"
        elif status.status_code == 401 or models.status_code == 401:
            state = "UNAUTHORIZED"
except (httpx.RequestError, KeyError, ValueError):
    pass
print(f"REVERSE_GTE={state}")
for setting in ("PERSONAL_GTE_ENABLED", "PERSONAL_BACKGROUND_WORK_ENABLED"):
    print(f"{setting}={os.environ.get(setting, '').lower() in ('true', '1')}")
PY
