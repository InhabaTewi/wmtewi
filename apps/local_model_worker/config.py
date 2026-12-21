import json
import os
import stat
import subprocess
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, Field, field_validator, model_validator


class WorkerConfig(BaseModel):
    worker_id: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9._-]+$")
    cloud_base_url: str = ""
    worker_token_file: Path | None = None
    auth_mode: Literal["legacy", "r12c"] = "legacy"
    r12c_isolated_claim_tunnel: bool = False
    r12c_capability_inventory: bool = False
    r12c_exact_only: bool = False
    r12c_worker_token_file: Path | None = None
    r12c_bootstrap_token_file: Path | None = None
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

    @model_validator(mode="after")
    def validate_r12c_identity(self) -> "WorkerConfig":
        if self.r12c_exact_only and self.auth_mode != "r12c":
            raise ValueError("R12C_EXACT_ONLY_REQUIRES_R12C_IDENTITY")
        if self.auth_mode == "r12c":
            allowed_url = (
                "http://127.0.0.1:25095" if self.r12c_isolated_claim_tunnel else "http://127.0.0.1:25094"
            )
            if self.cloud_base_url != allowed_url:
                raise ValueError("R12C_REQUIRES_LOCAL_SSH_TUNNEL")
            if self.r12c_worker_token_file is None:
                raise ValueError("R12C_WORKER_TOKEN_PATH_REQUIRED")
            if self.worker_token_file is not None:
                raise ValueError("R12C_LEGACY_TOKEN_PATH_FORBIDDEN")
            lock_path = self.r12c_worker_token_file.parent / "heartbeat.lock"
            for path in (self.r12c_worker_token_file, self.r12c_bootstrap_token_file):
                if path is not None and os.path.normcase(os.path.abspath(path)) == os.path.normcase(os.path.abspath(lock_path)):
                    raise ValueError("R12C_CREDENTIAL_PATH_CONFLICTS_WITH_LOCK")
            if self.worker_id in {"windows-rtx5090-01", "windows-r12c-synthetic-01"}:
                raise ValueError("R12C_NEW_WORKER_ID_REQUIRED")
        return self


def load_config(path: Path) -> WorkerConfig:
    config_path = path.expanduser().resolve()
    if config_path.suffix.lower() == ".json":
        raw = json.loads(config_path.read_text(encoding="utf-8"))
        env_path = Path(".env.worker")
    else:
        raw = {}
        env_path = config_path
    env_values = {}
    if raw.get("auth_mode") != "r12c":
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
    for field in ("worker_token_file", "r12c_worker_token_file", "r12c_bootstrap_token_file",
                  "local_inference_api_key_file", "artifact_root", "log_root"):
        value = getattr(config, field)
        if value is not None and not value.is_absolute():
            absolute = config_path.parent / value
            if config.auth_mode == "r12c" and field in ("r12c_worker_token_file", "r12c_bootstrap_token_file"):
                setattr(config, field, Path(os.path.abspath(absolute)))
            else:
                setattr(config, field, absolute.resolve())
    return config


def read_r12c_credentials(config: WorkerConfig) -> tuple[str, Literal["bootstrap", "worker"]]:
    worker_path = config.r12c_worker_token_file
    bootstrap_path = config.r12c_bootstrap_token_file
    if config.auth_mode != "r12c" or worker_path is None:
        raise ValueError("R12C_WORKER_TOKEN_PATH_REQUIRED")
    if bootstrap_path is not None and worker_path.resolve() == bootstrap_path.resolve():
        raise ValueError("R12C_CREDENTIAL_PATHS_MUST_DIFFER")
    _require_private_directory(worker_path.parent)
    marker = r12c_registration_marker(worker_path)
    if marker.exists() or marker.is_symlink():
        raise ValueError("R12C_REGISTRATION_RECOVERY_REQUIRED")
    try:
        _require_private_file(worker_path)
        token = _read_token_file(worker_path)
    except FileNotFoundError:
        if bootstrap_path is None:
            raise ValueError("R12C_BOOTSTRAP_REQUIRED") from None
        _require_private_directory(bootstrap_path.parent)
        try:
            _require_private_file(bootstrap_path)
            token = _read_token_file(bootstrap_path)
        except FileNotFoundError:
            raise ValueError("R12C_BOOTSTRAP_REQUIRED") from None
        except OSError:
            raise ValueError("R12C_BOOTSTRAP_READ_FAILED") from None
        if not token:
            raise ValueError("R12C_BOOTSTRAP_EMPTY")
        return token, "bootstrap"
    except OSError:
        raise ValueError("R12C_WORKER_TOKEN_READ_FAILED") from None
    if not token:
        raise ValueError("R12C_WORKER_TOKEN_EMPTY")
    return token, "worker"


def r12c_registration_marker(worker_path: Path) -> Path:
    return worker_path.with_name(worker_path.name + ".registration-pending")


def _require_private_file(path: Path) -> None:
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise ValueError("R12C_PRIVATE_FILE_REQUIRED")
    if os.name == "nt":
        command = (
            "$ErrorActionPreference='Stop';"
            "$acl=Get-Acl -LiteralPath $env:R12C_ACL_FILE;"
            "$sid=[Security.Principal.WindowsIdentity]::GetCurrent().User;"
            "$rules=@($acl.GetAccessRules($true,$true,[Security.Principal.SecurityIdentifier]));"
            "$owner=$acl.GetOwner([Security.Principal.SecurityIdentifier]);"
            "if($owner.Value -ne $sid.Value -or $rules.Count -ne 1 -or "
            "$rules[0].IdentityReference.Value -ne $sid.Value -or "
            "$rules[0].AccessControlType -ne 'Allow' -or "
            "($rules[0].FileSystemRights -band [Security.AccessControl.FileSystemRights]::FullControl) "
            "-ne [Security.AccessControl.FileSystemRights]::FullControl){exit 1}"
        )
        try:
            result = subprocess.run(
                ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", command],
                env={**os.environ, "R12C_ACL_FILE": str(path.absolute())},
                capture_output=True,
                timeout=10,
                check=False,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise ValueError("R12C_PRIVATE_FILE_CHECK_FAILED") from exc
        if result.returncode:
            raise ValueError("R12C_PRIVATE_FILE_ACL_INVALID")
    elif info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o600:
        raise ValueError("R12C_PRIVATE_FILE_ACL_INVALID")


def _require_private_directory(path: Path) -> None:
    if not path.is_dir() or path.is_symlink():
        raise ValueError("R12C_PRIVATE_DIRECTORY_REQUIRED")
    if os.name == "nt":
        command = (
            "$ErrorActionPreference='Stop';"
            "$acl=Get-Acl -LiteralPath $env:R12C_ACL_DIRECTORY;"
            "$sid=[Security.Principal.WindowsIdentity]::GetCurrent().User;"
            "$rules=@($acl.GetAccessRules($true,$true,[Security.Principal.SecurityIdentifier]));"
            "$owner=$acl.GetOwner([Security.Principal.SecurityIdentifier]);"
            "if(-not $acl.AreAccessRulesProtected -or $owner.Value -ne $sid.Value -or "
            "$rules.Count -ne 1 -or $rules[0].IdentityReference.Value -ne $sid.Value -or "
            "$rules[0].AccessControlType -ne 'Allow' -or "
            "($rules[0].FileSystemRights -band [Security.AccessControl.FileSystemRights]::FullControl) "
            "-ne [Security.AccessControl.FileSystemRights]::FullControl -or "
            "($rules[0].InheritanceFlags -band [Security.AccessControl.InheritanceFlags]::ObjectInherit) "
            "-eq 0 -or "
            "($rules[0].InheritanceFlags -band [Security.AccessControl.InheritanceFlags]::ContainerInherit) "
            "-eq 0){exit 1}"
        )
        try:
            result = subprocess.run(
                ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", command],
                env={**os.environ, "R12C_ACL_DIRECTORY": str(path.resolve())},
                capture_output=True,
                timeout=10,
                check=False,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise ValueError("R12C_PRIVATE_DIRECTORY_CHECK_FAILED") from exc
        if result.returncode:
            raise ValueError("R12C_PRIVATE_DIRECTORY_ACL_INVALID")
    else:
        info = path.stat()
        if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700:
            raise ValueError("R12C_PRIVATE_DIRECTORY_ACL_INVALID")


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