"""Run one non-elevated, pull-only GPU Worker for Web Chat."""

import argparse
import asyncio
import hashlib
import logging
import os
from pathlib import Path
from urllib.parse import urlsplit

from apps.local_model_worker.client import WorkerCloudClient
from apps.local_model_worker.config import WorkerConfig, _require_private_file
from apps.local_model_worker.gpu_local_providers import private_directory
from apps.local_model_worker.gpu_supervisor_control import current_token_identity
from apps.local_model_worker.pool_worker import CAPABILITIES, PoolWorker
from apps.local_model_worker.private_file import PrivateSingleInstanceLock, open_private
from packages.schemas.worker import WorkerRegisterRequest
from scripts.gpu_pool import catalog, create_pool


async def serve(args: argparse.Namespace) -> None:
    url = urlsplit(args.core)
    if (url.scheme != "https" and not (url.scheme == "http" and url.hostname == "127.0.0.1")) or (
        not url.hostname or url.username or url.password or url.query or url.fragment
    ):
        raise ValueError("Core must use HTTPS or local loopback")
    config = WorkerConfig(worker_id=args.worker_id, cloud_base_url=args.core)
    if current_token_identity()[1]:
        raise RuntimeError("NON_ELEVATED_WORKER_REQUIRED")
    root = private_directory(Path(os.environ["LOCALAPPDATA"]) / "WMTEWI-R13-GPU")
    lock = PrivateSingleInstanceLock(root / "pool.lock")
    if not lock.acquire():
        raise RuntimeError("GPU_POOL_BUSY")
    try:
        pool, directory = create_pool(
            root, [s for s in catalog(windows_cloud=args.windows_cloud) if s.model_instance_id in CAPABILITIES],
            supports_scoped_stop=True,
        )
        print(f"Worker run: {directory.name}", flush=True)
        scope = hashlib.sha256(f"{args.core.rstrip('/')}|{config.worker_id}".encode()).hexdigest()
        token_file = root / f"{scope}.worker"
        stop_file = root / f"{scope}.stop"
        if not token_file.exists():
            if not args.bootstrap:
                raise ValueError("First registration requires a private bootstrap file")
            _require_private_file(args.bootstrap)
            bootstrap = WorkerCloudClient(config, args.bootstrap.read_text().strip())
            try:
                worker = PoolWorker(config.worker_id, bootstrap, pool)
                reply = await bootstrap.register(WorkerRegisterRequest(
                    worker_id=config.worker_id, **worker.metadata().model_dump()))
                if reply.worker.worker_id != config.worker_id or not reply.worker_token:
                    raise RuntimeError("INVALID_WORKER_REGISTRATION")
                with open_private(token_file, "x", encoding="utf-8") as out:
                    out.write(reply.worker_token)
            finally:
                await bootstrap.aclose()
        _require_private_file(token_file)
        cloud = WorkerCloudClient(config, token_file.read_text().strip())
        try:
            await PoolWorker(config.worker_id, cloud, pool).serve(
                idle_seconds=args.idle_seconds, max_jobs=args.max_jobs, stop_requested=stop_file.exists)
        finally:
            await cloud.aclose()
    finally:
        lock.release()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--worker-id", required=True)
    parser.add_argument("--core", required=True)
    parser.add_argument("--bootstrap", type=Path)
    parser.add_argument("--windows-cloud", action="store_true", help="Select the isolated Windows cloud GPU profile")
    parser.add_argument("--idle-seconds", type=int, default=90)
    parser.add_argument("--max-jobs", type=int, default=0)
    args = parser.parse_args()
    if args.max_jobs < 0 or args.idle_seconds < 0:
        parser.error("limits must be nonnegative")
    logging.basicConfig(format="%(asctime)s %(levelname)s %(name)s %(message)s")
    logging.getLogger(PoolWorker.__module__).setLevel(logging.INFO)
    asyncio.run(serve(args))


if __name__ == "__main__":
    main()
