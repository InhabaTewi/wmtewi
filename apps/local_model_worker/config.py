import json
from pathlib import Path
from urllib.parse import urlsplit

from pydantic import BaseModel, Field, field_validator


class WorkerConfig(BaseModel):
    worker_id: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9._-]+$")
    cloud_base_url: str = ""
    worker_token_file: Path | None = None
    local_inference_base_url: str = "http://127.0.0.1:18081/v1"
    local_inference_api_key_file: Path | None = None
    capabilities: list[str] = Field(default_factory=lambda: ["inference", "mock_train", "mock_eval", "gguf"])
    poll_interval_seconds: float = Field(default=5, ge=1, le=300)
    job_timeout_seconds: float = Field(default=120, ge=1, le=3600)
    connect_timeout_seconds: float = Field(default=5, gt=0, le=60)
    artifact_root: Path = Path("D:/inaba-local-model/artifacts")
    log_root: Path = Path("D:/inaba-local-model/logs")
    register_path: str = "/worker/register"
    heartbeat_path: str = "/worker/heartbeat"
    poll_path: str = "/worker/jobs/poll"
    job_heartbeat_path: str = "/worker/jobs/{job_id}/heartbeat"
    job_log_path: str = "/worker/jobs/{job_id}/log"
    job_complete_path: str = "/worker/jobs/{job_id}/complete"
    job_fail_path: str = "/worker/jobs/{job_id}/fail"
    artifact_register_path: str = "/worker/artifacts/register"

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
    raw = json.loads(config_path.read_text(encoding="utf-8"))
    config = WorkerConfig.model_validate(raw)
    for field in ("worker_token_file", "local_inference_api_key_file", "artifact_root", "log_root"):
        value = getattr(config, field)
        if value is not None and not value.is_absolute():
            setattr(config, field, (config_path.parent / value).resolve())
    return config


def read_token(path: Path | None) -> str:
    if path is None or not path.is_file():
        raise ValueError("dedicated worker token file is missing")
    value = path.read_text(encoding="utf-8").strip()
    if not value:
        raise ValueError("dedicated worker token file is empty")
    return value