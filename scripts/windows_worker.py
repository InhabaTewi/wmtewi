import argparse
import asyncio
import json
import sys
from pathlib import Path

from apps.local_model_worker.client import (
    CloudAuthenticationError,
    CloudUnavailableError,
    CloudWorkerError,
    WorkerCloudClient,
)
from apps.local_model_worker.config import WorkerConfig, load_config, read_token
from apps.local_model_worker.runtime import LocalInferenceClient, LocalWorkerRuntime, close_runtime, redact


DEFAULT_CONFIG = Path("D:/inaba-local-model/worker/local_worker.config.json")


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Outbound local model task worker")
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--once", action="store_true", help="poll and process at most one job")
    modes.add_argument("--loop", action="store_true", help="poll continuously with bounded backoff")
    modes.add_argument("--dry-run", action="store_true", help="inspect local status without contacting Cloud")
    modes.add_argument("--status", action="store_true", help="print local worker and inference status")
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
    try:
        status = await runtime.status()
        if args.status or args.dry_run:
            output = {"status": status, "dry_run": bool(args.dry_run), "cloud_contacted": False}
            if args.dry_run:
                output["mock_train"] = "available; no weights or files changed"
                output["mock_eval"] = "available; synthetic in-memory case only"
            print(json.dumps(redact(output), ensure_ascii=True))
            return 0
    finally:
        if args.status or args.dry_run:
            await close_runtime(runtime)

    if not config.cloud_base_url:
        print("CLOUD_WORKER_TOKEN_REQUIRED: configure a dedicated Cloud worker URL and token file")
        await close_runtime(runtime)
        return 2
    try:
        token = read_token(config.worker_token_file)
    except ValueError:
        print("CLOUD_WORKER_TOKEN_REQUIRED: configure a dedicated Cloud worker token file")
        await close_runtime(runtime)
        return 2

    runtime.cloud = WorkerCloudClient(config, token)
    try:
        if args.loop:
            delay = config.poll_interval_seconds
            while True:
                try:
                    result = await runtime.run_once()
                    print(json.dumps({"poll": result, "worker_id": config.worker_id}))
                    delay = config.poll_interval_seconds
                except CloudAuthenticationError:
                    print("CLOUD_AUTHENTICATION_FAILED")
                    return 2
                except CloudWorkerError:
                    print(json.dumps({"poll": "cloud_unavailable", "retry_seconds": delay}))
                    await asyncio.sleep(delay)
                    delay = min(delay * 2, 30)
                    continue
                await asyncio.sleep(config.poll_interval_seconds)
        try:
            result = await runtime.run_once()
        except CloudAuthenticationError:
            print("CLOUD_AUTHENTICATION_FAILED")
            return 2
        except CloudUnavailableError:
            print("CLOUD_UNAVAILABLE")
            return 1
        except CloudWorkerError:
            print("CLOUD_API_PROTOCOL_ERROR")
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