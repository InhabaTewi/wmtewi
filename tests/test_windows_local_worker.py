import asyncio
import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import httpx
import pytest
from pydantic import ValidationError

from apps.local_model_worker.client import (
    CloudAuthenticationError,
    CloudProtocolError,
    CloudUnavailableError,
    WorkerCloudClient,
    build_api_url,
    preview_api_urls,
)
from apps.local_model_worker.config import WorkerConfig, load_config, read_token
from apps.local_model_worker.runtime import (
    LocalInferenceClient,
    LocalInferenceInvalidResult,
    LocalInferenceUnavailable,
    LocalWorkerRuntime,
    redact,
)
from packages.schemas.inference import InferenceJobClaim, InferenceJobPayload
from packages.schemas.worker import WorkerStatus
from scripts.windows_worker import _parser, _run
from scripts.windows_scoped_eval import (
    FullDialogueContextMissing,
    ScopedEvalAbort,
    _validate_claim,
)


def make_config(tmp_path: Path, **overrides) -> WorkerConfig:
    values = {
        "worker_id": "test-worker",
        "cloud_base_url": "https://cloud.example/tewi",
        "worker_token_file": str(tmp_path / "service_token.txt"),
        "artifact_root": str(tmp_path / "artifacts"),
        "log_root": str(tmp_path / "logs"),
    }
    values.update(overrides)
    return WorkerConfig.model_validate(values)


def worker_payload() -> dict:
    now = datetime.now(UTC).isoformat()
    return {
        "id": str(uuid4()),
        "worker_id": "test-worker",
        "status": "ONLINE",
        "effective_status": "ONLINE",
        "capabilities": ["llm.inference"],
        "gpu_name": "NVIDIA GeForce RTX 5090",
        "gpu_count": 1,
        "vram_total_mb": 32607,
        "vram_used_mb": 1000,
        "vram_free_mb": 31607,
        "loaded_model": "Qwen/Qwen3.5-9B",
        "model_version": "c202236235762e1c871ad0ccb60c8ee5ba337b9a",
        "model_alias": "inaba-local-qwen",
        "last_heartbeat_at": now,
        "last_seen_at": now,
        "created_at": now,
        "updated_at": now,
    }


def registry_response() -> dict:
    return {"worker": worker_payload(), "heartbeat_interval_seconds": 10, "server_time": datetime.now(UTC).isoformat()}


def claim_payload(worker_id: str = "test-worker") -> dict:
    return {
        "id": str(uuid4()),
        "request_id": str(uuid4()),
        "trace_id": str(uuid4()),
        "worker_id": worker_id,
        "claim_token": "c" * 40,
        "lease_expires_at": datetime.now(UTC).isoformat(),
        "payload": {
            "messages": [{"role": "user", "content": "hello"}],
            "response_schema": {"name": "AgentResponse", "schema": {"type": "object"}},
        },
        "model_alias": "inaba-local-qwen",
        "model_version_requirement": "c202236235762e1c871ad0ccb60c8ee5ba337b9a",
    }


def full_dialogue_claim_payload(worker_id: str = "test-worker") -> dict:
    base = claim_payload(worker_id)
    base["payload"].update(
        {
            "messages": [
                {"role": "system", "content": "你是因幡未梦，一位温柔可靠的角色。"},
                {"role": "user", "content": "请问你是谁？"},
            ],
            "evaluation_mode": "full_dialogue",
            "character_card_id": "card-7a2aa71e024b",
            "eval_run_id": "545d7231-6772-46ce-be67-4c6163ca200c",
            "eval_case_id": "c03",
            "requested_model": "Qwen/Qwen3.5-9B",
            "max_tokens": 512,
            "execution_timeout_seconds": 150,
            "queue_ttl_seconds": 1800,
        }
    )
    return base


def inference_info_payload(status: str = "SUCCEEDED") -> dict:
    now = datetime.now(UTC).isoformat()
    return {
        "id": str(uuid4()),
        "request_id": str(uuid4()),
        "trace_id": str(uuid4()),
        "status": status,
        "target_worker_id": "test-worker",
        "model_alias": "inaba-local-qwen",
        "model_version_requirement": "c202236235762e1c871ad0ccb60c8ee5ba337b9a",
        "claimed_by_worker_id": "test-worker",
        "result": {"structured_output": {"speech": "hello"}, "inference_ms": 5, "model": "Qwen/Qwen3.5-9B", "engine": "llama_cpp"} if status == "SUCCEEDED" else None,
        "error_code": "MODEL_UNAVAILABLE" if status == "FAILED" else None,
        "error_message": "Local inference service is unavailable" if status == "FAILED" else None,
        "created_at": now,
        "queued_at": now,
        "claimed_at": now,
        "completed_at": now if status == "SUCCEEDED" else None,
        "failed_at": now if status == "FAILED" else None,
        "expires_at": now,
        "lease_expires_at": now,
    }


class FakeCloud:
    def __init__(self, claim=None):
        self.claim = claim
        self.calls = []

    async def register(self, request):
        self.calls.append(("register", request))
        return type("RegisterResponse", (), {"heartbeat_interval_seconds": 10})()

    async def heartbeat(self, worker_id, request):
        self.calls.append(("heartbeat", worker_id, request))
        return None

    async def claim_inference_job(self, worker_id, *, wait_seconds=0):
        self.calls.append(("claim", worker_id, wait_seconds))
        return self.claim

    async def complete_inference_job(self, job_id, request):
        self.calls.append(("complete", job_id, request))
        return None

    async def fail_inference_job(self, job_id, request):
        self.calls.append(("fail", job_id, request))
        return None

    async def aclose(self):
        return None


class FakeInference:
    def __init__(self, available=True, result=None, error=None):
        self.available = available
        self.result = result or {"structured_output": {"speech": "local reply"}, "model_id": "inaba-local-qwen", "latency_ms": 4}
        self.error = error

    async def health(self, model_alias):
        return self.available, [model_alias] if self.available else []

    async def generate(self, messages, model_id=None, response_schema=None):
        if self.error:
            raise self.error
        if not self.available:
            raise LocalInferenceUnavailable("offline")
        return self.result

    async def aclose(self):
        return None


def test_config_loads_environment_overrides_without_printing_secrets(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".env.worker").write_text(
        "INABA_CLOUD_BASE_URL=https://cloud.example/tewi\nINABA_WORKER_ID=env-worker\nINABA_SERVICE_TOKEN=hidden-value\n",
        encoding="utf-8",
    )
    config_path = tmp_path / "worker" / "config.json"
    config_path.parent.mkdir()
    config_path.write_text(json.dumps({"worker_id": "json-worker"}), encoding="utf-8")

    config = load_config(config_path)

    assert config.worker_id == "env-worker"
    assert config.cloud_base_url == "https://cloud.example/tewi"
    assert "hidden-value" not in repr(config)


def test_explicit_env_worker_config_supports_utf8_bom_and_token_file(tmp_path: Path) -> None:
    token_file = tmp_path / "service_token.txt"
    token_file.write_text("a-secret-token\n", encoding="utf-8")
    env_file = tmp_path / ".env.worker"
    env_file.write_text(
        "INABA_CLOUD_BASE_URL=http://127.0.0.1:18151/tewi\n"
        f"INABA_SERVICE_TOKEN_FILE={token_file}\n"
        "INABA_WORKER_ID=windows-test-worker\n"
        "INABA_LOCAL_INFERENCE_BASE_URL=http://127.0.0.1:18081/v1\n",
        encoding="utf-8-sig",
    )

    config = load_config(env_file)

    assert config.cloud_base_url == "http://127.0.0.1:18151/tewi"
    assert config.worker_id == "windows-test-worker"
    assert config.worker_token_file == token_file
    assert read_token(config.worker_token_file, env_file=env_file) == "a-secret-token"


@pytest.mark.parametrize("url", ["http://192.168.1.4:18081/v1", "https://127.0.0.1/v1", "http://localhost/v1?key=x"])
def test_config_rejects_non_loopback_inference_urls(url: str, tmp_path: Path) -> None:
    with pytest.raises(ValidationError):
        make_config(tmp_path, local_inference_base_url=url)


def test_cloud_url_requires_https_outside_loopback(tmp_path: Path) -> None:
    with pytest.raises(ValidationError):
        make_config(tmp_path, cloud_base_url="http://cloud.example")


def test_token_loads_from_file_or_env_without_echo(tmp_path: Path) -> None:
    token_file = tmp_path / "service_token.txt"
    token_file.write_text("file-secret-value\n", encoding="utf-8")
    assert read_token(token_file, env_file=tmp_path / "missing.env") == "file-secret-value"
    env_file = tmp_path / ".env.worker"
    env_file.write_text("INABA_SERVICE_TOKEN=env-secret-value\n", encoding="utf-8")
    assert read_token(None, env_file=env_file) == "env-secret-value"


def test_missing_token_file_reports_stable_error_without_leaking(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="WORKER_TOKEN_FILE_NOT_FOUND") as missing:
        read_token(tmp_path / "missing-token.txt", env_file=tmp_path / "missing.env")
    assert "missing-token" not in str(missing.value)


def test_absent_token_uses_required_error_without_leaking(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv("INABA_SERVICE_TOKEN", raising=False)
    monkeypatch.delenv("INABA_SERVICE_TOKEN_FILE", raising=False)
    with pytest.raises(ValueError, match="WORKER_TOKEN_REQUIRED"):
        read_token(None, env_file=tmp_path / "missing.env")


def test_read_token_prefers_file_over_env_and_strips_bom(tmp_path: Path, monkeypatch) -> None:
    token_file = tmp_path / "service_token.txt"
    token_file.write_bytes(b"\xef\xbb\xbffile-secret-value\n")
    env_file = tmp_path / ".env.worker"
    env_file.write_text(
        f"INABA_SERVICE_TOKEN_FILE={token_file}\nINABA_SERVICE_TOKEN=env-secret-value\n",
        encoding="utf-8",
    )
    monkeypatch.delenv("INABA_SERVICE_TOKEN", raising=False)
    monkeypatch.delenv("INABA_SERVICE_TOKEN_FILE", raising=False)
    assert read_token(None, env_file=env_file) == "file-secret-value"


def test_local_inference_url_prefers_new_name(tmp_path: Path) -> None:
    env_file = tmp_path / ".env.worker"
    env_file.write_text(
        "INABA_WORKER_ID=url-worker\n"
        "INABA_LOCAL_INFERENCE_BASE_URL=http://127.0.0.1:18081/v1\n"
        "INABA_LOCAL_LLM_BASE_URL=http://127.0.0.1:19999/v1\n",
        encoding="utf-8",
    )
    assert load_config(env_file).local_inference_base_url == "http://127.0.0.1:18081/v1"


def test_local_inference_url_falls_back_to_legacy_name(tmp_path: Path) -> None:
    env_file = tmp_path / ".env.worker"
    env_file.write_text(
        "INABA_WORKER_ID=url-worker\n"
        "INABA_LOCAL_LLM_BASE_URL=http://127.0.0.1:18081/v1\n",
        encoding="utf-8",
    )
    assert load_config(env_file).local_inference_base_url == "http://127.0.0.1:18081/v1"


def test_max_tokens_configurable_via_env(tmp_path: Path) -> None:
    env_file = tmp_path / ".env.worker"
    env_file.write_text(
        "INABA_WORKER_ID=token-worker\n"
        "INABA_LOCAL_INFERENCE_MAX_TOKENS=1024\n",
        encoding="utf-8",
    )
    assert load_config(env_file).max_tokens == 1024
    assert make_config(tmp_path).max_tokens == 512


def test_build_and_preview_api_urls_join_without_duplicate_prefix() -> None:
    assert build_api_url("https://wmtewi.space/tewi/", "/workers") == "https://wmtewi.space/tewi/api/workers"
    urls = preview_api_urls("https://wmtewi.space/tewi", "windows-rtx5090-01")
    assert urls["GET workers"] == "https://wmtewi.space/tewi/api/workers"
    assert urls["POST register"] == "https://wmtewi.space/tewi/api/workers/register"
    assert urls["POST heartbeat"] == "https://wmtewi.space/tewi/api/workers/windows-rtx5090-01/heartbeat"
    assert urls["POST claim"] == "https://wmtewi.space/tewi/api/inference/jobs/claim"
    assert preview_api_urls("", "windows-rtx5090-01") == {}


def test_redaction_masks_sensitive_fields_and_bearer_values() -> None:
    value = {"worker_id": "test", "api_key": "private", "detail": "Authorization: Bearer private-token"}
    result = redact(value)
    assert result["api_key"] == "<redacted>"
    assert "private-token" not in result["detail"]
    assert result["worker_id"] == "test"


@pytest.mark.asyncio
async def test_cloud_client_supports_only_documented_routes_and_schemas(tmp_path: Path) -> None:
    config = make_config(tmp_path)
    seen = []

    async def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.method, request.url.path, request.headers.get("authorization"), json.loads(request.content) if request.content else None))
        if request.url.path.endswith("/workers") and request.method == "GET":
            return httpx.Response(200, json=[worker_payload()])
        if request.url.path.endswith("/workers/test-worker") and request.method == "GET":
            return httpx.Response(200, json=worker_payload())
        if request.url.path.endswith("/workers/register") or request.url.path.endswith("/heartbeat"):
            return httpx.Response(200, json=registry_response())
        if request.url.path.endswith("/inference/jobs/claim"):
            return httpx.Response(200, json=claim_payload())
        return httpx.Response(200, json=inference_info_payload())

    cloud = WorkerCloudClient(config, "test-cloud-secret", transport=httpx.MockTransport(handler))
    from packages.schemas.inference import InferenceJobCompleteRequest, InferenceJobFailRequest, InferenceJobResult
    from packages.schemas.worker import WorkerHeartbeatRequest, WorkerRegisterRequest

    await cloud.register(WorkerRegisterRequest(worker_id="test-worker", capabilities=["llm.inference"]))
    await cloud.heartbeat("test-worker", WorkerHeartbeatRequest(capabilities=["llm.inference"]))
    assert len(await cloud.list_workers()) == 1
    assert (await cloud.get_worker("test-worker")).worker_id == "test-worker"
    assert (await cloud.claim_inference_job("test-worker", wait_seconds=2)).worker_id == "test-worker"
    await cloud.complete_inference_job(
        str(uuid4()),
        InferenceJobCompleteRequest(
            worker_id="test-worker",
            claim_token="c" * 40,
            result=InferenceJobResult(structured_output={"speech": "done"}),
        ),
    )
    await cloud.fail_inference_job(
        str(uuid4()),
        InferenceJobFailRequest(
            worker_id="test-worker",
            claim_token="c" * 40,
            error_code="MODEL_UNAVAILABLE",
            error_message="model unavailable",
        ),
    )
    expected = [
        ("POST", "/tewi/api/workers/register"),
        ("POST", "/tewi/api/workers/test-worker/heartbeat"),
        ("GET", "/tewi/api/workers"),
        ("GET", "/tewi/api/workers/test-worker"),
        ("POST", "/tewi/api/inference/jobs/claim"),
    ]
    assert [(method, path) for method, path, _, _ in seen[:5]] == expected
    assert seen[5][0] == seen[6][0] == "POST"
    assert seen[5][1].startswith("/tewi/api/inference/jobs/") and seen[5][1].endswith("/complete")
    assert seen[6][1].startswith("/tewi/api/inference/jobs/") and seen[6][1].endswith("/fail")
    assert all(auth == "Bearer test-cloud-secret" for _, _, auth, _ in seen)
    assert seen[0][3]["capabilities"] == ["llm.inference"]
    assert seen[4][3] == {"worker_id": "test-worker", "wait_seconds": 2}
    assert not any("/log" in path or "/artifacts" in path or "/poll" in path for _, path, _, _ in seen)
    await cloud.aclose()


@pytest.mark.asyncio
async def test_claim_handles_no_job_204(tmp_path: Path) -> None:
    cloud = WorkerCloudClient(
        make_config(tmp_path),
        "test-token",
        transport=httpx.MockTransport(lambda _request: httpx.Response(204)),
    )
    assert await cloud.claim_inference_job("test-worker") is None
    await cloud.aclose()


@pytest.mark.asyncio
async def test_cloud_client_maps_auth_protocol_and_temporary_errors(tmp_path: Path) -> None:
    for status, exception in ((401, CloudAuthenticationError), (503, CloudUnavailableError), (409, CloudProtocolError)):
        cloud = WorkerCloudClient(
            make_config(tmp_path),
            "not-logged-token",
            transport=httpx.MockTransport(lambda _request, code=status: httpx.Response(code)),
        )
        with pytest.raises(exception) as failure:
            await cloud.list_workers()
        assert "not-logged-token" not in str(failure.value)
        await cloud.aclose()


@pytest.mark.asyncio
async def test_cloud_client_does_not_inherit_system_proxy(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        httpx._utils,
        "get_environment_proxies",
        lambda: {"http://": "http://127.0.0.1:9", "https://": "http://127.0.0.1:9", "all://": "http://127.0.0.1:9"},
    )
    cloud = WorkerCloudClient(make_config(tmp_path), "test-token")
    assert cloud._client._mounts == {}
    await cloud.aclose()


@pytest.mark.asyncio
async def test_local_inference_client_does_not_inherit_system_proxy(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        httpx._utils,
        "get_environment_proxies",
        lambda: {"http://": "http://127.0.0.1:9", "https://": "http://127.0.0.1:9", "all://": "http://127.0.0.1:9"},
    )
    client = LocalInferenceClient(make_config(tmp_path))
    assert client._client._mounts == {}
    await client.aclose()


@pytest.mark.asyncio
async def test_local_inference_probe_and_chat_schema_contract(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v1/models":
            return httpx.Response(200, json={"data": [{"id": "inaba-local-qwen"}]})
        payload = json.loads(request.content)
        assert payload["chat_template_kwargs"] == {"enable_thinking": False}
        assert payload["response_format"]["json_schema"]["name"] == "AgentResponse"
        return httpx.Response(200, json={"model": "inaba-local-qwen", "choices": [{"message": {"content": '{"speech":"hello"}'}}]})

    client = LocalInferenceClient(make_config(tmp_path), transport=httpx.MockTransport(handler))
    assert await client.health("inaba-local-qwen") == (True, ["inaba-local-qwen"])
    result = await client.generate(
        [{"role": "user", "content": "hi"}],
        "inaba-local-qwen",
        {"name": "AgentResponse", "schema": {"type": "object"}},
    )
    assert result["structured_output"] == {"speech": "hello"}
    await client.aclose()


@pytest.mark.asyncio
async def test_generate_forwards_configured_max_tokens(tmp_path: Path) -> None:
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["payload"] = json.loads(request.content)
        return httpx.Response(200, json={"model": "inaba-local-qwen", "choices": [{"message": {"content": "ok"}}]})

    client = LocalInferenceClient(make_config(tmp_path, max_tokens=1024), transport=httpx.MockTransport(handler))
    await client.generate([{"role": "user", "content": "hi"}], "inaba-local-qwen")
    assert captured["payload"]["max_tokens"] == 1024
    await client.aclose()


@pytest.mark.asyncio
async def test_local_inference_offline_and_invalid_json(tmp_path: Path) -> None:
    offline = LocalInferenceClient(
        make_config(tmp_path),
        transport=httpx.MockTransport(lambda _request: (_ for _ in ()).throw(httpx.ConnectError("offline"))),
    )
    assert await offline.health("inaba-local-qwen") == (False, [])
    with pytest.raises(LocalInferenceUnavailable):
        await offline.generate([{"role": "user", "content": "test"}])
    await offline.aclose()

    malformed = LocalInferenceClient(
        make_config(tmp_path),
        transport=httpx.MockTransport(lambda _request: httpx.Response(200, json={"choices": [{"message": {"content": "not-json"}}]})),
    )
    with pytest.raises(LocalInferenceInvalidResult):
        await malformed.generate([], response_schema={"name": "AgentResponse", "schema": {}})
    await malformed.aclose()


@pytest.mark.asyncio
async def test_runtime_registers_heartbeats_claims_and_completes_only_inference(tmp_path: Path) -> None:
    claim = InferenceJobClaim.model_validate(claim_payload())
    cloud = FakeCloud(claim)
    runtime = LocalWorkerRuntime(make_config(tmp_path), cloud, FakeInference(), repo_root=tmp_path)

    result = await runtime.run_once()

    assert result == "succeeded"
    assert [call[0] for call in cloud.calls] == ["register", "heartbeat", "claim", "complete"]
    assert cloud.calls[0][1].status == WorkerStatus.REGISTERING
    assert cloud.calls[0][1].capabilities == ["llm.inference"]
    completion = cloud.calls[-1][2]
    assert completion.claim_token == "c" * 40
    assert completion.result.structured_output == {"speech": "local reply"}
    assert runtime.current_job is None


@pytest.mark.asyncio
async def test_runtime_offline_heartbeat_skips_ineligible_claim(tmp_path: Path) -> None:
    cloud = FakeCloud()
    runtime = LocalWorkerRuntime(make_config(tmp_path), cloud, FakeInference(available=False), repo_root=tmp_path)

    result = await runtime.run_once()

    assert result == "LOCAL_INFERENCE_UNAVAILABLE"
    assert [call[0] for call in cloud.calls] == ["register", "heartbeat"]
    assert cloud.calls[1][2].status == WorkerStatus.DEGRADED


@pytest.mark.asyncio
async def test_runtime_failures_use_contract_fail_request(tmp_path: Path) -> None:
    claim = InferenceJobClaim.model_validate(claim_payload())
    cloud = FakeCloud()
    runtime = LocalWorkerRuntime(
        make_config(tmp_path),
        cloud,
        FakeInference(error=LocalInferenceUnavailable("offline")),
        repo_root=tmp_path,
    )

    result = await runtime.execute_inference_job(claim)

    assert result == "failed"
    failure = next(call[2] for call in cloud.calls if call[0] == "fail")
    assert failure.claim_token == claim.claim_token
    assert failure.error_code == "MODEL_UNAVAILABLE"


@pytest.mark.asyncio
async def test_runtime_executes_eval_shaped_claim_without_model_requirements(tmp_path: Path) -> None:
    # An eval case is an inference job whose payload carries messages plus a named
    # response_schema and, optionally, model_alias / model_version_requirement.
    # The worker must parse these fields (the optional model requirements are
    # absent here) and return a structured completion.
    claim = InferenceJobClaim.model_validate({
        "id": str(uuid4()),
        "request_id": str(uuid4()),
        "trace_id": str(uuid4()),
        "worker_id": "test-worker",
        "claim_token": "c" * 40,
        "lease_expires_at": datetime.now(UTC).isoformat(),
        "payload": {
            "messages": [{"role": "user", "content": "1+1?"}],
            "response_schema": {"name": "EvalVerdict", "schema": {"type": "object", "properties": {"correct": {"type": "boolean"}}}},
        },
    })
    captured = {}

    class RecordingInference(FakeInference):
        async def generate(self, messages, model_id=None, response_schema=None):
            captured["messages"] = messages
            captured["response_schema"] = response_schema
            return {"structured_output": {"correct": True}, "model_id": model_id, "latency_ms": 6}

    cloud = FakeCloud(claim)
    runtime = LocalWorkerRuntime(make_config(tmp_path), cloud, RecordingInference(), repo_root=tmp_path)

    result = await runtime.execute_inference_job(claim)

    assert result == "succeeded"
    assert captured["messages"] == [{"role": "user", "content": "1+1?"}]
    assert captured["response_schema"]["name"] == "EvalVerdict"
    completion = next(call[2] for call in cloud.calls if call[0] == "complete")
    assert completion.result.structured_output == {"correct": True}
    assert completion.result.model == "Qwen/Qwen3.5-9B"


@pytest.mark.asyncio
async def test_runtime_rejects_mismatched_model_version_requirement(tmp_path: Path) -> None:
    claim = InferenceJobClaim.model_validate({**claim_payload(), "model_version_requirement": "different-revision"})
    cloud = FakeCloud()
    runtime = LocalWorkerRuntime(make_config(tmp_path), cloud, FakeInference(), repo_root=tmp_path)

    result = await runtime.execute_inference_job(claim)

    assert result == "failed"
    failure = next(call[2] for call in cloud.calls if call[0] == "fail")
    assert failure.error_code == "MODEL_MISMATCH"


@pytest.mark.asyncio
async def test_http_clients_apply_configured_timeouts(tmp_path: Path) -> None:
    config = make_config(tmp_path, job_timeout_seconds=200, connect_timeout_seconds=7)
    cloud = WorkerCloudClient(config, "test-token")
    local = LocalInferenceClient(config)
    try:
        for client in (cloud, local):
            timeout = client._client._timeout
            assert timeout.connect == 7.0
            assert timeout.read == 200.0
    finally:
        await cloud.aclose()
        await local.aclose()


@pytest.mark.asyncio
async def test_mock_train_and_eval_are_local_only(tmp_path: Path) -> None:
    runtime = LocalWorkerRuntime(make_config(tmp_path), None, FakeInference(), repo_root=tmp_path)

    trained = runtime.mock_train_local()
    evaluated = runtime.mock_eval_local([
        {"case_id": "pass", "expected": "yes", "actual": "yes"},
        {"case_id": "fail", "expected": "yes", "actual": "no"},
    ])

    artifact_path = tmp_path / "artifacts" / trained["artifact"]["name"]
    assert hashlib.sha256(artifact_path.read_bytes()).hexdigest() == trained["artifact"]["sha256"]
    assert trained["integration"] == "LOCAL_ONLY"
    assert trained["real_training"] is False
    assert trained["weights_changed"] is False
    assert evaluated["integration"] == "LOCAL_ONLY"
    assert (evaluated["pass_count"], evaluated["fail_count"], evaluated["score"]) == (1, 1, 0.5)


@pytest.mark.asyncio
async def test_cli_dry_run_never_contacts_cloud(tmp_path: Path, monkeypatch, capsys) -> None:
    monkeypatch.chdir(tmp_path)
    config_path = tmp_path / "config.json"
    config_path.write_text(json.dumps({"worker_id": "dry-run-worker"}), encoding="utf-8")

    result = await _run(_parser().parse_args(["--config", str(config_path), "--dry-run"]))

    output = json.loads(capsys.readouterr().out)
    assert result == 0
    assert output["cloud_contacted"] is False
    assert output["status"]["local_inference"]["status"] == "offline"


@pytest.mark.asyncio
async def test_cli_missing_token_prints_required_code_without_leaking(tmp_path: Path, monkeypatch, capsys) -> None:
    monkeypatch.chdir(tmp_path)
    config_path = tmp_path / "config.json"
    config_path.write_text(json.dumps({"worker_id": "offline-worker", "worker_token_file": "missing.txt"}), encoding="utf-8")

    result = await _run(_parser().parse_args(["--config", str(config_path), "--once"]))

    output = capsys.readouterr().out
    assert result == 2
    assert output.strip() == "WORKER_TOKEN_FILE_NOT_FOUND"
    assert "missing" not in output


def eval_batch_payload() -> dict:
    now = datetime.now(UTC).isoformat()
    return {
        "batch_id": "batch-98506e484ad3",
        "eval_run_id": "263f4a26-4f09-4c91-8826-26306fede432",
        "eval_name": "windows-scoped-claim",
        "target_worker_id": "test-worker",
        "model_id": "Qwen/Qwen3.5-9B",
        "model_version_id": "29fa0499-8d4b-43b8-810f-6b55bb05d922",
        "dataset_id": "dataset-cde824d6db57",
        "case_ids": ["c09"],
        "eval_type": "fixed_qa",
        "eval_mode": "raw_model",
        "execution_parameters": {"max_tokens": 512, "max_retries": 0, "queue_ttl_seconds": 1800, "execution_timeout_seconds": 150},
        "authorization_status": "authorized",
        "status": "prepared",
        "max_jobs": 1,
        "created_at": now,
        "updated_at": now,
    }


def eval_activation_payload() -> dict:
    return {
        "batch_id": "batch-98506e484ad3",
        "eval_run_id": "263f4a26-4f09-4c91-8826-26306fede432",
        "status": "activated",
        "jobs": [
            {
                "job_id": str(uuid4()),
                "case_id": "c09",
                "status": "queued",
                "expires_at": datetime.now(UTC).isoformat(),
                "queue_ttl_seconds": 1800,
                "execution_timeout_seconds": 150,
            }
        ],
    }


@pytest.mark.asyncio
async def test_scoped_claim_includes_batch_id_and_omits_none(tmp_path: Path) -> None:
    seen_bodies = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_bodies.append(json.loads(request.content) if request.content else None)
        return httpx.Response(200, json=claim_payload())

    cloud = WorkerCloudClient(make_config(tmp_path), "test-token", transport=httpx.MockTransport(handler))
    await cloud.claim_inference_job("test-worker", batch_id="batch-98506e484ad3")
    await cloud.claim_inference_job("test-worker")
    await cloud.aclose()

    assert seen_bodies[0] == {"worker_id": "test-worker", "wait_seconds": 0, "batch_id": "batch-98506e484ad3"}
    assert seen_bodies[1] == {"worker_id": "test-worker", "wait_seconds": 0}
    assert "batch_id" not in seen_bodies[1]


@pytest.mark.asyncio
async def test_list_eval_batches_and_activate_parse(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/eval/batches") and request.method == "GET":
            return httpx.Response(200, json=[eval_batch_payload()])
        if request.url.path.endswith("/activate"):
            return httpx.Response(200, json=eval_activation_payload())
        return httpx.Response(404)

    cloud = WorkerCloudClient(make_config(tmp_path), "test-token", transport=httpx.MockTransport(handler))
    batches = await cloud.list_eval_batches("test-worker")
    assert len(batches) == 1
    assert batches[0].batch_id == "batch-98506e484ad3"
    assert batches[0].eval_mode.value == "raw_model"

    activation = await cloud.activate_eval_batch("batch-98506e484ad3", "test-worker")
    assert activation.status == "activated"
    assert activation.jobs[0].case_id == "c09"
    assert activation.jobs[0].execution_timeout_seconds == 150
    await cloud.aclose()


@pytest.mark.asyncio
async def test_cli_dry_run_reports_token_source_and_routes(tmp_path: Path, monkeypatch, capsys) -> None:
    monkeypatch.chdir(tmp_path)
    token_file = tmp_path / "service_token.txt"
    token_file.write_text("cloud-secret\n", encoding="utf-8")
    config_path = tmp_path / "config.json"
    config_path.write_text(
        json.dumps(
            {
                "worker_id": "dry-run-worker",
                "cloud_base_url": "https://wmtewi.space/tewi",
                "worker_token_file": str(token_file),
            }
        ),
        encoding="utf-8",
    )

    result = await _run(_parser().parse_args(["--config", str(config_path), "--dry-run"]))

    output = json.loads(capsys.readouterr().out)
    assert result == 0
    assert output["cloud_contacted"] is False
    assert output["token_source"] == "file"
    assert output["authorization_header_present"] is True
    assert output["routes"]["GET workers"] == "https://wmtewi.space/tewi/api/workers"
    assert output["routes"]["POST register"] == "https://wmtewi.space/tewi/api/workers/register"
    assert output["routes"]["POST heartbeat"] == "https://wmtewi.space/tewi/api/workers/dry-run-worker/heartbeat"
    assert output["routes"]["POST claim"] == "https://wmtewi.space/tewi/api/inference/jobs/claim"


@pytest.mark.asyncio
async def test_cli_mock_modes_are_local_only(tmp_path: Path, monkeypatch, capsys) -> None:
    monkeypatch.chdir(tmp_path)
    config_path = tmp_path / "config.json"
    config_path.write_text(
        json.dumps({"worker_id": "mock-worker", "artifact_root": str(tmp_path / "artifacts"), "log_root": str(tmp_path / "logs")}),
        encoding="utf-8",
    )
    parser = _parser()

    train_result = await _run(parser.parse_args(["--config", str(config_path), "--mock-train"]))
    train_output = json.loads(capsys.readouterr().out)
    eval_result = await _run(parser.parse_args(["--config", str(config_path), "--mock-eval"]))
    eval_output = json.loads(capsys.readouterr().out)

    assert train_result == eval_result == 0
    assert train_output["integration"] == eval_output["integration"] == "LOCAL_ONLY"
    assert train_output["weights_changed"] is False


def test_env_example_has_only_safe_template_values() -> None:
    contents = Path(".env.worker.example").read_text(encoding="utf-8")
    assert "INABA_CLOUD_BASE_URL=https://<cloud-host>/tewi" in contents
    assert "INABA_SERVICE_TOKEN_FILE=D:\\inaba-local-model\\worker\\service_token.txt" in contents
    assert "INABA_LOCAL_INFERENCE_BASE_URL=http://127.0.0.1:18081/v1" in contents
    assert "CHANGE_ME" in contents
    assert "Authorization: Bearer " not in contents


FULL_DIALOGUE_EVAL_RUN_ID = "545d7231-6772-46ce-be67-4c6163ca200c"
FULL_DIALOGUE_CARD_ID = "card-7a2aa71e024b"


def test_validate_claim_raw_model_ok(tmp_path: Path) -> None:
    config = make_config(tmp_path)
    payload = claim_payload()
    payload["payload"].update(
        {
            "evaluation_mode": "raw_model",
            "eval_run_id": "263f4a26-4f09-4c91-8826-26306fede432",
            "eval_case_id": "c09",
        }
    )
    claim = InferenceJobClaim.model_validate(payload)
    _validate_claim(claim, config, "batch-x", "263f4a26-4f09-4c91-8826-26306fede432", "Qwen/Qwen3.5-9B", "c09", "raw_model")


def test_validate_claim_full_dialogue_ok(tmp_path: Path) -> None:
    config = make_config(tmp_path)
    claim = InferenceJobClaim.model_validate(full_dialogue_claim_payload())
    _validate_claim(
        claim, config, "batch-a333ea3f9244", FULL_DIALOGUE_EVAL_RUN_ID, "Qwen/Qwen3.5-9B", "c03",
        "full_dialogue", FULL_DIALOGUE_CARD_ID,
    )


def test_validate_claim_full_dialogue_bare_question_blocked(tmp_path: Path) -> None:
    config = make_config(tmp_path)
    payload = full_dialogue_claim_payload()
    payload["payload"]["messages"] = [{"role": "user", "content": "请问你是谁？"}]
    claim = InferenceJobClaim.model_validate(payload)
    with pytest.raises(FullDialogueContextMissing):
        _validate_claim(
            claim, config, "batch-a333ea3f9244", FULL_DIALOGUE_EVAL_RUN_ID, "Qwen/Qwen3.5-9B", "c03",
            "full_dialogue", FULL_DIALOGUE_CARD_ID,
        )


def test_validate_claim_full_dialogue_missing_card_blocked(tmp_path: Path) -> None:
    config = make_config(tmp_path)
    payload = full_dialogue_claim_payload()
    payload["payload"]["character_card_id"] = None
    claim = InferenceJobClaim.model_validate(payload)
    with pytest.raises(FullDialogueContextMissing):
        _validate_claim(
            claim, config, "batch-a333ea3f9244", FULL_DIALOGUE_EVAL_RUN_ID, "Qwen/Qwen3.5-9B", "c03",
            "full_dialogue", FULL_DIALOGUE_CARD_ID,
        )


def test_validate_claim_full_dialogue_wrong_card_aborts(tmp_path: Path) -> None:
    config = make_config(tmp_path)
    claim = InferenceJobClaim.model_validate(full_dialogue_claim_payload())
    with pytest.raises(ScopedEvalAbort):
        _validate_claim(
            claim, config, "batch-a333ea3f9244", FULL_DIALOGUE_EVAL_RUN_ID, "Qwen/Qwen3.5-9B", "c03",
            "full_dialogue", "card-000000000000",
        )


def test_validate_claim_full_dialogue_wrong_mode_aborts(tmp_path: Path) -> None:
    config = make_config(tmp_path)
    claim = InferenceJobClaim.model_validate(full_dialogue_claim_payload())
    with pytest.raises(ScopedEvalAbort):
        _validate_claim(
            claim, config, "batch-a333ea3f9244", FULL_DIALOGUE_EVAL_RUN_ID, "Qwen/Qwen3.5-9B", "c03",
            "raw_model",
        )
