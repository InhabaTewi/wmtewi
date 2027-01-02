from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

from packages.persistence.constants import DEFAULT_EMBEDDING_DIMENSION

DEVELOPMENT_DATABASE_URL = "postgresql+psycopg://inaba:inaba@localhost:5432/inaba"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_env: Literal["development", "test", "production"] = "development"
    database_url: str = DEVELOPMENT_DATABASE_URL
    database_pool_size: int = Field(default=5, ge=1)
    database_max_overflow: int = Field(default=10, ge=0)
    database_pool_recycle: int = Field(default=1800, ge=0)
    database_connect_timeout: int = Field(default=10, gt=0)

    web_pool_worker_id: str | None = Field(default=None, pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
    web_allow_external_analysis: bool = False
    web_managed_models_enabled: bool = False
    external_model_endpoints: list[str] = Field(default_factory=list)
    external_model_internal_endpoints: list[str] = Field(default_factory=list)
    external_model_user_daily_calls: int = Field(default=25, ge=1, le=10000)
    external_model_user_daily_budget_micros: dict[Literal["USD", "CNY"], int] = Field(default_factory=dict)
    external_model_provider_daily_budget_micros: dict[Literal["USD", "CNY"], int] = Field(default_factory=dict)
    external_model_system_daily_budget_micros: dict[Literal["USD", "CNY"], int] = Field(default_factory=dict)
    external_model_ca_bundle: Path | None = None
    web_tts_voice_name: str | None = Field(default=None, min_length=1, max_length=100)
    web_local_context_tokens: int = Field(default=4096, ge=2048, le=32768)
    personal_gte_enabled: bool = False
    personal_background_work_enabled: bool = False
    personal_gte_chat_timeout_seconds: float = Field(default=2.0, gt=0, le=8)
    personal_memory_candidate_limit: int = Field(default=80, ge=10, le=300)
    personal_memory_context_limit: int = Field(default=6, ge=1, le=10)
    llm_provider: str = "openai-compatible"
    llm_provider_mode: Literal["cloud", "local_worker", "prefer_local_with_cloud_fallback"] = "cloud"
    r12c10_exact_worker_id: str | None = Field(default=None, min_length=1, max_length=128, pattern=r"^[A-Za-z0-9._-]+$")
    llm_base_url: str | None = None
    llm_api_key: SecretStr | None = None
    llm_model: str = "gpt-4o-mini"
    llm_connect_timeout: float = Field(default=10.0, gt=0)
    llm_read_timeout: float = Field(default=60.0, gt=0)
    llm_max_retries: int = Field(default=1, ge=0, le=2)
    local_job_claim_timeout_seconds: float = Field(default=5.0, gt=0, le=120)
    # GPU Pool only: bound for a queued job while its Worker keeps serving other jobs (see LocalWorkerProvider).
    local_job_queue_max_wait_seconds: float = Field(default=45.0, gt=0, le=170)
    local_inference_timeout_seconds: float = Field(default=120.0, gt=0, le=600)
    chat_total_timeout_seconds: float = Field(default=180.0, gt=0, le=900)
    local_worker_job_lease_seconds: int = Field(default=150, gt=0, le=600)
    local_worker_job_ttl_seconds: int = Field(default=180, gt=0, le=900)
    local_worker_result_poll_interval_seconds: float = Field(default=0.2, gt=0, le=2)
    local_worker_job_retention_hours: int = Field(default=24, gt=0, le=720)

    embedding_provider: str = "openai-compatible"
    embedding_base_url: str | None = None
    embedding_unix_socket: Path | None = None
    embedding_api_key: SecretStr | None = None
    embedding_model: str = "text-embedding-3-small"
    embedding_dimension: int = DEFAULT_EMBEDDING_DIMENSION
    embedding_connect_timeout: float = Field(default=10.0, gt=0)
    embedding_read_timeout: float = Field(default=30.0, gt=0)
    embedding_max_retries: int = Field(default=1, ge=0, le=2)

    service_token: SecretStr | None = None
    qq_channel_token: SecretStr | None = None
    qq_chat_mode: Literal["LOCAL_ONLY", "EXTERNAL_ONLY", "HYBRID_AGENT"] = "LOCAL_ONLY"
    qq_allow_external_analysis: bool = False
    qq_group_enabled: bool = False
    qq_group_require_mention: bool = True
    qq_group_allowlist: Annotated[list[str], NoDecode] = Field(default_factory=list)
    qq_batch_window_ms: int = Field(default=0, ge=0, le=1500)
    qq_batch_max_wait_ms: int = Field(default=3000, ge=1500, le=3000)
    qq_batch_max_items: int = Field(default=5, ge=2, le=5)
    qq_known_bot_user_ids: Annotated[list[str], NoDecode] = Field(default_factory=list)
    # Personal memory follows a QQ identity only in private chat and only once it is bound to a Web account.
    qq_private_personal_memory_enabled: bool = False
    qq_outbound_enabled: bool = False
    qq_napcat_api_base_url: str | None = None
    qq_napcat_access_token: SecretStr | None = None
    qq_napcat_timeout_seconds: float = Field(default=5.0, gt=0, le=30)
    qq_broker_enabled: bool = False
    qq_broker_url: str = "http://qq-login-broker"
    qq_broker_socket: str | None = None
    qq_broker_token_file: str = "/run/inaba/qq-login-broker.token"
    qq_broker_timeout_seconds: float = Field(default=5.0, gt=0, le=30)
    enable_dev_auth: bool = False
    auth_session_ttl_seconds: int = Field(default=86400, gt=0, le=2592000)
    worker_service_token_file: Path | None = Field(default=None, validation_alias="INABA_WORKER_SERVICE_TOKEN_FILE")
    worker_bootstrap_new_only: bool = True
    training_artifact_dir: Path = Path("data/training/artifacts")
    training_max_artifact_bytes: int = Field(default=512 * 1024 * 1024, gt=0)
    training_job_lease_seconds: int = Field(default=900, gt=0, le=86400)
    training_job_ttl_seconds: int = Field(default=86400, gt=0, le=604800)
    training_execution_timeout_seconds: int = Field(default=86400, gt=0, le=1209600)
    training_required_capability: str = "model.training.qlora"
    training_canary_execution_enabled: bool = False
    training_canary_max_steps: int = Field(default=8, ge=1)
    worker_heartbeat_timeout_seconds: int = Field(default=45, gt=0, le=3600)
    worker_telemetry_history_enabled: bool = False
    isolated_worker_observer_user_ids: Annotated[list[str], NoDecode] = Field(default_factory=list)
    isolated_control_worker_id: str | None = None
    isolated_control_operator_user_id: str | None = None
    journal_index_path: Path | None = None
    readiness_timeout: float = Field(default=5.0, gt=0, le=15)
    log_level: str = "INFO"
    allowed_hosts: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["localhost", "127.0.0.1", "testserver"]
    )
    cors_origins: Annotated[list[str], NoDecode] = Field(default_factory=list)
    knowledge_data_path: Path = Path("data/knowledge")
    knowledge_max_file_bytes: int = Field(default=5 * 1024 * 1024, gt=0)
    backup_path: Path = Path("data/backups")
    graph_memory_backend: Literal["in_memory", "neo4j"] = "in_memory"
    graph_neo4j_uri: str | None = None
    graph_neo4j_user: str | None = None
    graph_neo4j_password_file: Path | None = None
    graph_neo4j_database: str = "neo4j"

    @field_validator(
        "allowed_hosts", "cors_origins", "isolated_worker_observer_user_ids",
        "qq_group_allowlist", "qq_known_bot_user_ids", mode="before",
    )
    @classmethod
    def split_csv(cls, value: str | list[str]) -> list[str]:
        if isinstance(value, str):
            return [item.strip() for item in value.split(",") if item.strip()]
        return value

    @field_validator("embedding_dimension")
    @classmethod
    def validate_embedding_dimension(cls, value: int) -> int:
        if value != DEFAULT_EMBEDDING_DIMENSION:
            raise ValueError(
                f"EMBEDDING_DIMENSION must be {DEFAULT_EMBEDDING_DIMENSION} until the database schema changes"
            )
        return value

    @field_validator(
        "external_model_user_daily_budget_micros",
        "external_model_provider_daily_budget_micros",
        "external_model_system_daily_budget_micros",
    )
    @classmethod
    def validate_external_model_budgets(cls, value: dict[str, int]) -> dict[str, int]:
        if any(amount < 0 or amount > 10**12 for amount in value.values()):
            raise ValueError("external model daily budgets must be between 0 and 10^12 micros")
        return value

    @model_validator(mode="after")
    def validate_production(self) -> "Settings":
        budget_currencies = [
            set(self.external_model_user_daily_budget_micros),
            set(self.external_model_provider_daily_budget_micros),
            set(self.external_model_system_daily_budget_micros),
        ]
        if any(budget_currencies) and not all(currencies == budget_currencies[0] for currencies in budget_currencies):
            raise ValueError("user, provider, and system budget currency sets must match")
        if self.r12c10_exact_worker_id is not None and (
            self.app_env != "test" or self.llm_provider_mode != "local_worker"
        ):
            raise ValueError("R12C10 exact test mode requires test environment and local_worker provider")
        if self.embedding_unix_socket is not None and (
            self.embedding_base_url is not None or not self.embedding_unix_socket.is_absolute()
        ):
            raise ValueError("EMBEDDING_UNIX_SOCKET must be absolute and replaces EMBEDDING_BASE_URL")
        if self.app_env != "production":
            return self

        required = {
            "LLM_BASE_URL": self.llm_base_url,
            "LLM_API_KEY": self.llm_api_key,
            "LLM_MODEL": self.llm_model,
            "EMBEDDING_BASE_URL or EMBEDDING_UNIX_SOCKET": self.embedding_base_url or self.embedding_unix_socket,
            "EMBEDDING_API_KEY": self.embedding_api_key,
            "EMBEDDING_MODEL": self.embedding_model,
            "SERVICE_TOKEN": self.service_token,
        }
        missing = [name for name, value in required.items() if value is None or value == ""]
        if missing:
            raise ValueError(f"production configuration requires: {', '.join(missing)}")
        if self.database_url == DEVELOPMENT_DATABASE_URL or "inaba:inaba@" in self.database_url:
            raise ValueError("production DATABASE_URL must not use the development credentials")
        if not self.allowed_hosts or "*" in self.allowed_hosts:
            raise ValueError("production ALLOWED_HOSTS must contain explicit hosts")
        for field_name, endpoint in {
            "LLM_BASE_URL": self.llm_base_url,
            "EMBEDDING_BASE_URL": self.embedding_base_url,
        }.items():
            if endpoint is not None and any(host in endpoint.lower() for host in ("localhost", "127.0.0.1")):
                raise ValueError(f"production {field_name} must not use a local development endpoint")
        for field_name, value in required.items():
            plain_value = value.get_secret_value() if isinstance(value, SecretStr) else value
            if isinstance(plain_value, str) and plain_value.lower() in {"change-me", "example", "placeholder"}:
                raise ValueError(f"production {field_name} must not use a placeholder value")
        return self

    @property
    def external_llm_base_url(self) -> str | None:
        """Compatibility alias for pre-M01 callers."""
        return self.llm_base_url

    @property
    def external_llm_api_key(self) -> SecretStr | None:
        """Compatibility alias for pre-M01 callers."""
        return self.llm_api_key

    @property
    def external_llm_model(self) -> str:
        """Compatibility alias for pre-M01 callers."""
        return self.llm_model


settings = Settings()
