import asyncio
import hashlib
import json
from pathlib import Path

import httpx
import pytest
from pydantic import ValidationError

from scripts.windows_worker import _parser, _run
from apps.local_model_worker.client import (
    CloudAuthenticationError,
    CloudUnavailableError,
    WorkerCloudClient,
)
from apps.local_model_worker.config import WorkerConfig, load_config, read_token
from apps.local_model_worker.runtime import (
    LocalInferenceClient,
    LocalInferenceUnavailable,
    LocalWorkerRuntime,
    redact,
)


def make_config(tmp_path: Path, **overrides) -> WorkerConfig:
    values = {
        "worker_id": "test-worker",
        "cloud_base_url": "https://cloud.example",
        "worker_token_file": str(tmp_path / "worker-token.txt"),
        "artifact_root": str(tmp_path / "artifacts"),
        "log_root": str(tmp_path / "logs"),
    }
    values.update(overrides)
    return WorkerConfig.model_validate(values)


class FakeCloud:
    def __init__(self, job=None):
        self.job = job
        self.calls = []

    async def register(self, body):
        self.calls.append(("register", body))
        return {}

    async def heartbeat(self, body):
        self.calls.append(("heartbeat", body))
        return {}

    async def poll_job(self, worker_id):
        self.calls.append(("poll", worker_id))
        return self.job

    async def job_heartbeat(self, job_id, body):
        self.calls.append(("job_heartbeat", job_id, body))
        return {}

    async def job_log(self, job_id, body):
        self.calls.append(("job_log", job_id, body))
        return {}

    async def complete_job(self, job_id, body):
        self.calls.append(("complete", job_id, body))
        return {}

    async def fail_job(self, job_id, body):
        self.calls.append(("fail", job_id, body))
        return {}

    async def register_artifact(self, body):
        self.calls.append(("artifact", body))
        return {}

    async def aclose(self):
        return None


class FakeInference:
    def __init__(self, available=True):
        self.available = available

    async def health(self):
        return self.available, ["inaba-local-qwen"] if self.available else []

    async def generate(self, messages, model_id=None):
        if not self.available:
            raise LocalInferenceUnavailable("offline")
        return {"response": "local reply", "model_id": model_id or "inaba-local-qwen", "latency_ms": 4, "fallback_used": False}

    async def aclose(self):
        return None


def test_config_loads_relative_paths_and_does_not_need_a_token_for_local_use(tmp_path: Path) -> None:
    config_path = tmp_path / "worker" / "config.json"
    config_path.parent.mkdir()
    config_path.write_text(json.dumps({"worker_id": "test-worker", "worker_token_file": "worker-token.txt"}))

    config = load_config(config_path)

    assert config.worker_token_file == (config_path.parent / "worker-token.txt").resolve()
    assert config.local_inference_base_url == "http://127.0.0.1:18081/v1"


@pytest.mark.parametrize("url", ["http://192.168.1.4:18081/v1", "https://127.0.0.1/v1", "http://localhost/v1?key=x"])
def test_config_rejects_non_loopback_inference_urls(url: str) -> None:
    with pytest.raises(ValidationError):
        make_config(Path("."), local_inference_base_url=url)


def test_cloud_url_requires_https_outside_loopback() -> None:
    with pytest.raises(ValidationError):
        make_config(Path("."), cloud_base_url="http://cloud.example")


def test_token_loader_reports_only_safe_status(tmp_path: Path) -> None:
    token_path = tmp_path / "worker-token.txt"
    token_path.write_text("test-secret-token\n")

    assert read_token(token_path) == "test-secret-token"
    with pytest.raises(ValueError) as missing:
        read_token(tmp_path / "missing")
    assert "test-secret-token" not in str(missing.value)


def test_redaction_masks_sensitive_fields_and_bearer_values() -> None:
    value = {"worker_id": "test", "api_key": "private", "detail": "Authorization: Bearer private-token"}

    result = redact(value)

    assert result["api_key"] == "<redacted>"
    assert "private-token" not in result["detail"]
    assert result["worker_id"] == "test"


@pytest.mark.asyncio
async def test_status_reports_local_inference_offline_without_failing(tmp_path: Path) -> None:
    runtime = LocalWorkerRuntime(make_config(tmp_path), None, FakeInference(available=False), repo_root=tmp_path)

    status = await runtime.status()

    assert status["local_inference"] == {"status": "offline", "models": []}
    assert status["queue_status"] == "offline"
    assert status["current_job"] is None


@pytest.mark.asyncio
async def test_run_once_registers_heartbeats_polls_and_executes_job(tmp_path: Path) -> None:
    cloud = FakeCloud({"id": "job-1", "type": "mock_eval", "payload": {"cases": [{"case_id": "a", "expected": "x", "actual": "x"}]}})
    runtime = LocalWorkerRuntime(make_config(tmp_path), cloud, FakeInference(), repo_root=tmp_path)

    result = await runtime.run_once()

    assert result == "succeeded"
    assert [call[0] for call in cloud.calls[:3]] == ["register", "heartbeat", "poll"]
    completion = next(call[2] for call in cloud.calls if call[0] == "complete")
    assert completion["result"]["pass_count"] == 1
    assert completion["result"]["fail_count"] == 0
    assert completion["result"]["score"] == 1.0


@pytest.mark.asyncio
async def test_mock_train_creates_hashed_artifact_metadata_and_no_weights(tmp_path: Path) -> None:
    cloud = FakeCloud()
    runtime = LocalWorkerRuntime(make_config(tmp_path), cloud, FakeInference(), repo_root=tmp_path)

    result = await runtime.execute_job({"id": "train-1", "type": "mock_train", "payload": {}})

    assert result == "succeeded"
    artifact_call = next(call[1] for call in cloud.calls if call[0] == "artifact")
    artifact = artifact_call["name"]
    content = (tmp_path / "artifacts" / artifact).read_bytes()
    assert hashlib.sha256(content).hexdigest() == artifact_call["sha256"]
    completion = next(call[2] for call in cloud.calls if call[0] == "complete")
    assert completion["result"]["real_training"] is False
    assert "D:\\" not in json.dumps(artifact_call)


@pytest.mark.asyncio
async def test_mock_eval_reports_per_case_counts_and_score(tmp_path: Path) -> None:
    cloud = FakeCloud()
    runtime = LocalWorkerRuntime(make_config(tmp_path), cloud, FakeInference(), repo_root=tmp_path)

    await runtime.execute_job(
        {"id": "eval-1", "type": "mock_eval", "payload": {"cases": [
            {"case_id": "pass", "expected": "yes", "actual": "yes"},
            {"case_id": "fail", "expected": "yes", "actual": "no"},
        ]}},
    )

    completion = next(call[2] for call in cloud.calls if call[0] == "complete")
    assert completion["result"]["score"] == 0.5
    assert completion["result"]["pass_count"] == 1
    assert completion["result"]["fail_count"] == 1
    assert [case["passed"] for case in completion["result"]["cases"]] == [True, False]


@pytest.mark.asyncio
async def test_local_inference_unavailable_fails_job_without_crashing(tmp_path: Path) -> None:
    cloud = FakeCloud()
    runtime = LocalWorkerRuntime(make_config(tmp_path), cloud, FakeInference(available=False), repo_root=tmp_path)

    result = await runtime.execute_job({"id": "inference-1", "type": "local_inference", "payload": {"prompt": "hello"}})

    failure = next(call[2] for call in cloud.calls if call[0] == "fail")
    assert result == "failed"
    assert failure["error_code"] == "LOCAL_INFERENCE_UNAVAILABLE"
    assert runtime.current_job is None


@pytest.mark.asyncio
async def test_invalid_mock_task_is_failed_without_stopping_worker(tmp_path: Path) -> None:
    cloud = FakeCloud()
    config = make_config(tmp_path, capabilities=["inference", "mock_eval", "gguf"])
    runtime = LocalWorkerRuntime(config, cloud, FakeInference(), repo_root=tmp_path)

    result = await runtime.execute_job({"id": "train-disabled", "type": "mock_train", "payload": {}})

    failure = next(call[2] for call in cloud.calls if call[0] == "fail")
    assert result == "failed"
    assert failure["error_code"] == "INVALID_JOB"


@pytest.mark.asyncio
async def test_local_inference_client_uses_openai_compatible_endpoints(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v1/models":
            return httpx.Response(200, json={"data": [{"id": "inaba-local-qwen"}]})
        assert request.url.path == "/v1/chat/completions"
        assert json.loads(request.content)["chat_template_kwargs"] == {"enable_thinking": False}
        return httpx.Response(200, json={"model": "inaba-local-qwen", "choices": [{"message": {"content": "hello"}}]})

    client = LocalInferenceClient(make_config(tmp_path), transport=httpx.MockTransport(handler))

    assert await client.health() == (True, ["inaba-local-qwen"])
    result = await client.generate([{"role": "user", "content": "hi"}])
    assert result["response"] == "hello"
    assert result["fallback_used"] is False
    await client.aclose()


@pytest.mark.asyncio
async def test_cloud_client_uses_outbound_worker_contract_and_redacts_errors(tmp_path: Path) -> None:
    config = make_config(tmp_path, cloud_base_url="https://cloud.example/tewi")
    seen = []

    async def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.method, request.url.path, request.headers.get("authorization")))
        if request.url.path.endswith("/worker/jobs/poll"):
            return httpx.Response(200, json={"job": {"id": "job-1", "type": "mock_eval", "payload": {}}})
        return httpx.Response(200, json={"ok": True})

    cloud = WorkerCloudClient(config, "test-worker-secret", transport=httpx.MockTransport(handler))
    assert (await cloud.poll_job("test-worker"))["id"] == "job-1"
    await cloud.register({"worker_id": "test-worker"})
    await cloud.heartbeat({"worker_id": "test-worker"})
    await cloud.job_heartbeat("job-1", {"progress": 50})
    await cloud.job_log("job-1", {"summary": "safe"})
    await cloud.complete_job("job-1", {"result": {}})
    await cloud.fail_job("job-1", {"error_code": "TEST"})
    await cloud.register_artifact({"name": "artifact.json"})
    assert [(method, path) for method, path, _ in seen] == [
        ("GET", "/tewi/worker/jobs/poll"),
        ("POST", "/tewi/worker/register"),
        ("POST", "/tewi/worker/heartbeat"),
        ("POST", "/tewi/worker/jobs/job-1/heartbeat"),
        ("POST", "/tewi/worker/jobs/job-1/log"),
        ("POST", "/tewi/worker/jobs/job-1/complete"),
        ("POST", "/tewi/worker/jobs/job-1/fail"),
        ("POST", "/tewi/worker/artifacts/register"),
    ]
    assert all(auth == "Bearer test-worker-secret" for _, _, auth in seen)
    await cloud.aclose()


@pytest.mark.asyncio
async def test_cloud_client_maps_auth_and_temporary_failures(tmp_path: Path) -> None:
    config = make_config(tmp_path)
    for status, exception in ((401, CloudAuthenticationError), (503, CloudUnavailableError)):
        cloud = WorkerCloudClient(
            config,
            "not-logged-token",
            transport=httpx.MockTransport(lambda _request, code=status: httpx.Response(code)),
        )
        with pytest.raises(exception) as failure:
            await cloud.poll_job("test-worker")
        assert "not-logged-token" not in str(failure.value)
        await cloud.aclose()


@pytest.mark.asyncio
async def test_inference_transport_failure_is_reported_as_offline(tmp_path: Path) -> None:
    client = LocalInferenceClient(
        make_config(tmp_path),
        transport=httpx.MockTransport(lambda _request: (_ for _ in ()).throw(httpx.ConnectError("offline"))),
    )

    assert await client.health() == (False, [])
    with pytest.raises(LocalInferenceUnavailable):
        await client.generate([{"role": "user", "content": "test"}])
    await client.aclose()


@pytest.mark.asyncio
async def test_cli_dry_run_never_requires_or_contacts_cloud(tmp_path: Path, capsys) -> None:
    config_path = tmp_path / "config.json"
    config_path.write_text(json.dumps({"worker_id": "dry-run-worker"}), encoding="utf-8")

    result = await _run(_parser().parse_args(["--config", str(config_path), "--dry-run"]))

    output = json.loads(capsys.readouterr().out)
    assert result == 0
    assert output["cloud_contacted"] is False
    assert "mock_train" in output
    assert output["status"]["local_inference"]["status"] in {"online", "offline"}


@pytest.mark.asyncio
async def test_cli_once_requires_dedicated_cloud_token(tmp_path: Path, capsys) -> None:
    config_path = tmp_path / "config.json"
    config_path.write_text(
        json.dumps({"worker_id": "offline-worker", "worker_token_file": "missing-worker-token.txt"}),
        encoding="utf-8",
    )

    result = await _run(_parser().parse_args(["--config", str(config_path), "--once"]))

    assert result == 2
    assert capsys.readouterr().out.startswith("CLOUD_WORKER_TOKEN_REQUIRED:")


def test_config_example_is_secret_free_and_json_valid() -> None:
    example = Path("configs/local_worker.config.example.json")
    data = json.loads(example.read_text(encoding="utf-8"))

    assert data["cloud_base_url"] == ""
    assert data["worker_token_file"]
    contents = example.read_text(encoding="utf-8")
    assert "CHANGE_ME" not in contents
    assert "Bearer " not in contents
    assert "Authorization" not in contents