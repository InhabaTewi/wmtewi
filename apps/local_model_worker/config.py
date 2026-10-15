import json
import os
from pathlib import Path
from urllib.parse import urlsplit

from pydantic import BaseModel, Field, field_validator


class WorkerConfig(BaseModel):
    worker_id: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9._-]+$")
    cloud_base_url: str = ""
    worker_token_file: Path | None = None
    local_inference_base_url: str = "http://127.0.0.1:18081/v1"
    local_inference_api_key_file: Path | None = None
    local_model_alias: str = "inaba-local-qwen"
    local_model_source: str = "Qwen/Qwen3.5-9B"
    local_model_revision: str = "c202236235762e1c871ad0ccb60c8ee5ba337b9a"
    capabilities: list[str] = Field(default_factory=lambda: ["inference", "mock_train", "mock_eval", "gguf"])
    poll_interval_seconds: float = Field(default=5, ge=1, le=300)
    heartbeat_interval_seconds: float = Field(default=10, ge=5, le=60)
    job_timeout_seconds: float = Field(default=120, ge=1, le=3600)
    connect_timeout_seconds: float = Field(default=5, gt=0, le=60)
    max_tokens: int = Field(default=512, ge=1, le=32768)
    artifact_root: Path = Path("D:/inaba-local-model/artifacts")
    log_root: Path = Path("D:/inaba-local-model/logs")

    @field_validator("local_inference_base_url")
    @classmethod
    def validate_local_inference_url(cls, value: str) -> str:
        parsed = urlsplit(value)
        if (
            parsed.scheme != "http"
            or parsed.hostname != "127.0.0.1"
            or parsed.username
            or parsed.password
            or parsed.path.rstrip("/") != "/v1"
            or parsed.query
            or parsed.fragment
        ):
            raise ValueError("local inference must use http://127.0.0.1:<port>/v1")
        return value.rstrip("/")

    @field_validator("cloud_base_url")
    @classmethod
    def validate_cloud_url(cls, value: str) -> str:
        value = value.strip().rstrip("/")
        if not value:
            return value
        parsed = urlsplit(value)
        local_http = parsed.scheme == "http" and parsed.hostname in {"127.0.0.1", "localhost"}
        if (
            (parsed.scheme != "https" and not local_http)
            or not parsed.netloc
            or parsed.username
            or parsed.password
            or parsed.query
            or parsed.fragment
        ):
            raise ValueError("cloud_base_url must be HTTPS (HTTP is allowed only for loopback tests)")
        return value


def load_config(path: Path) -> WorkerConfig:
    config_path = path.expanduser().resolve()
    if config_path.suffix.lower() == ".json":
        raw = json.loads(config_path.read_text(encoding="utf-8"))
        env_path = Path(".env.worker")
    else:
        raw = {}
        env_path = config_path
    env_values = _read_env_file(env_path)
    env_values.update({key: value for key, value in os.environ.items() if key.startswith("INABA_")})
    env_map = {
        "INABA_WORKER_ID": "worker_id",
        "INABA_CLOUD_BASE_URL": "cloud_base_url",
        "INABA_SERVICE_TOKEN_FILE": "worker_token_file",
        "INABA_LOCAL_LLM_API_KEY_FILE": "local_inference_api_key_file",
        "INABA_LOCAL_LLM_MODEL": "local_model_alias",
        "INABA_LOCAL_LLM_SOURCE_MODEL": "local_model_source",
        "INABA_LOCAL_LLM_MODEL_REVISION": "local_model_revision",
        "INABA_INFERENCE_JOB_POLL_INTERVAL_SECONDS": "poll_interval_seconds",
        "INABA_HEARTBEAT_INTERVAL_SECONDS": "heartbeat_interval_seconds",
        "INABA_LOCAL_INFERENCE_TIMEOUT_SECONDS": "job_timeout_seconds",
        "INABA_HTTP_CONNECT_TIMEOUT": "connect_timeout_seconds",
        "INABA_LOCAL_INFERENCE_MAX_TOKENS": "max_tokens",
    }
    for env_key, field in env_map.items():
        if env_values.get(env_key):
            raw[field] = env_values[env_key]
    # Local inference URL: the modern name wins; the legacy alias is a fallback.
    local_inference_url = env_values.get("INABA_LOCAL_INFERENCE_BASE_URL") or env_values.get("INABA_LOCAL_LLM_BASE_URL")
    if local_inference_url:
        raw["local_inference_base_url"] = local_inference_url
    config = WorkerConfig.model_validate(raw)
    for field in ("worker_token_file", "local_inference_api_key_file", "artifact_root", "log_root"):
        value = getattr(config, field)
        if value is not None and not value.is_absolute():
            setattr(config, field, (config_path.parent / value).resolve())
    return config


def _read_env_file(path: Path) -> dict[str, str]:
    if not path.is_file():
        return {}
    values = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.lstrip("\ufeff").split("=", 1)
        values[key.strip()] = value.strip().strip("\"'")
    return values


def _read_token_file(path: Path) -> str:
    raw = path.read_bytes()
    if raw.startswith(b"\xef\xbb\xbf"):
        raw = raw[3:]
    return raw.decode("utf-8", errors="replace").lstrip("\ufeff").strip()


def _resolve_token_path(path: Path | None, env_values: dict[str, str]) -> Path | None:
    if path is not None:
        return path
    configured_path = os.environ.get("INABA_SERVICE_TOKEN_FILE") or env_values.get("INABA_SERVICE_TOKEN_FILE")
    return Path(configured_path).expanduser() if configured_path else None


def read_token(path: Path | None, env_file: Path = Path(".env.worker")) -> str:
    env_values = _read_env_file(env_file)
    token_path = _resolve_token_path(path, env_values)
    if token_path is not None:
        if not token_path.is_file():
            raise ValueError("WORKER_TOKEN_FILE_NOT_FOUND")
        value = _read_token_file(token_path)
        if value and value != "CHANGE_ME":
            return value
    value = os.environ.get("INABA_SERVICE_TOKEN") or env_values.get("INABA_SERVICE_TOKEN")
    if value and value != "CHANGE_ME":
        return value
    raise ValueError("WORKER_TOKEN_REQUIRED")


def token_source(path: Path | None, env_file: Path = Path(".env.worker")) -> str:
    env_values = _read_env_file(env_file)
    token_path = _resolve_token_path(path, env_values)
    if token_path is not None and token_path.is_file():
        value = _read_token_file(token_path)
        if value and value != "CHANGE_ME":
            return "file"
    value = os.environ.get("INABA_SERVICE_TOKEN") or env_values.get("INABA_SERVICE_TOKEN")
    if value and value != "CHANGE_ME":
        return "env"
    return "none"