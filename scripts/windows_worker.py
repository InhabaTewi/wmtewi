import argparse
import asyncio
import json
import sys
from pathlib import Path

from apps.local_model_worker.client import (
    CloudAuthenticationError,
    CloudProtocolError,
    CloudWorkerError,
    WorkerCloudClient,
    preview_api_urls,
)
from apps.local_model_worker.config import WorkerConfig, load_config, read_r12c_credentials, read_token, token_source
from apps.local_model_worker.runtime import LocalInferenceClient, LocalWorkerRuntime, close_runtime, redact


DEFAULT_CONFIG = Path("D:/inaba-local-model/worker/local_worker.config.json")


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Outbound local model inference worker")
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--once", action="store_true", help="register, heartbeat, and claim at most one inference job")
    modes.add_argument("--loop", action="store_true", help="poll Cloud for inference jobs with bounded backoff")
    modes.add_argument("--dry-run", action="store_true", help="inspect local status without contacting Cloud")
    modes.add_argument("--status", action="store_true", help="print local worker and inference status")
    modes.add_argument("--get-worker", action="store_true", help="fetch this worker's Cloud registry record")
    modes.add_argument("--mock-train", action="store_true", help="run a local-only synthetic training dry-run")
    modes.add_argument("--mock-eval", action="store_true", help="run a local-only synthetic evaluation")
    return parser


def _runtime(config: WorkerConfig, cloud: WorkerCloudClient | None = None) -> LocalWorkerRuntime:
    return LocalWorkerRuntime(config, cloud, LocalInferenceClient(config))


async def _run(args: argparse.Namespace) -> int:
    try:
        config = load_config(args.config)
    except (OSError, ValueError) as exc:
        print(json.dumps({"status": "CONFIG_ERROR", "detail": str(exc)}))
        return 2

    runtime = _runtime(config)
    if args.mock_train:
        try:
            print(json.dumps(redact(runtime.mock_train_local()), ensure_ascii=True))
            return 0
        finally:
            await close_runtime(runtime)
    if args.mock_eval:
        try:
            print(json.dumps(redact(runtime.mock_eval_local()), ensure_ascii=True))
            return 0
        finally:
            await close_runtime(runtime)

    if args.status or args.dry_run:
        try:
            status = await runtime.status()
            env_file = args.config if args.config.suffix.lower() != ".json" else Path(".env.worker")
            if config.auth_mode == "r12c":
                if config.r12c_worker_token_file and config.r12c_worker_token_file.is_file():
                    source = "worker"
                elif config.r12c_bootstrap_token_file and config.r12c_bootstrap_token_file.is_file():
                    source = "bootstrap"
                else:
                    source = "none"
            else:
                source = token_source(config.worker_token_file, env_file=env_file)
            output = redact({"status": status, "dry_run": bool(args.dry_run), "cloud_contacted": False})
            output["token_source"] = source
            output["authorization_header_present"] = source in {"file", "env", "worker", "bootstrap"}
            output["routes"] = preview_api_urls(config.cloud_base_url, config.worker_id)
            print(json.dumps(output, ensure_ascii=True))
            return 0
        finally:
            await close_runtime(runtime)

    env_file = args.config if args.config.suffix.lower() != ".json" else Path(".env.worker")
    try:
        if config.auth_mode == "r12c":
            token, credential_kind = read_r12c_credentials(config)
            runtime.registered = credential_kind == "worker"
        else:
            token = read_token(config.worker_token_file, env_file=env_file)
            credential_kind = "legacy"
    except ValueError as exc:
        print(str(exc))
        await close_runtime(runtime)
        return 2
    if not config.cloud_base_url:
        print("CLOUD_BASE_URL_REQUIRED")
        await close_runtime(runtime)
        return 2

    runtime.cloud = WorkerCloudClient(config, token, credential_kind=credential_kind)
    try:
        if args.get_worker:
            try:
                worker = await runtime.cloud.get_worker(config.worker_id)
            except CloudAuthenticationError:
                print("WORKER_AUTHENTICATION_FAILED")
                return 2
            except CloudWorkerError:
                print("CLOUD_WORKER_API_UNAVAILABLE")
                return 1
            print(json.dumps(redact(worker.model_dump(mode="json")), ensure_ascii=True))
            return 0
        if args.loop:
            retry_delay = 1.0
            while True:
                try:
                    result = await runtime.run_once()
                    print(json.dumps({"poll": result, "worker_id": config.worker_id}))
                    retry_delay = 1.0
                    await asyncio.sleep(config.poll_interval_seconds)
                except CloudAuthenticationError:
                    print("WORKER_AUTHENTICATION_FAILED")
                    return 2
                except CloudWorkerError as exc:
                    if config.auth_mode == "r12c" and isinstance(exc, CloudProtocolError):
                        print("CLOUD_WORKER_PROTOCOL_ERROR")
                        return 2
                    print(json.dumps({"poll": "cloud_unavailable", "retry_seconds": retry_delay}))
                    await asyncio.sleep(retry_delay)
                    retry_delay = min(retry_delay * 2, 30.0)
        try:
            result = await runtime.run_once()
        except CloudAuthenticationError:
            print("WORKER_AUTHENTICATION_FAILED")
            return 2
        except CloudWorkerError:
            print("CLOUD_WORKER_API_UNAVAILABLE")
            return 1
        print(json.dumps({"poll": result, "worker_id": config.worker_id}, ensure_ascii=True))
        return 0
    finally:
        await close_runtime(runtime)


def main() -> int:
    args = _parser().parse_args()
    try:
        return asyncio.run(_run(args))
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
