"""Training resource gate + dataset verification (T09-25D).

These are the two safety checks the worker runs *before* it starts any real
training step:

* :func:`check_gpu_gate` — refuses to train when the GPU lacks free VRAM or is
  already saturated (protects the resident llama-server at 127.0.0.1:18081).
* :func:`verify_dataset` — refuses to train on a dataset whose checksum, path,
  or structure does not match the cloud claim.

Both return plain result objects (never raise on a *failed* gate) so the caller
can map each outcome to a TrainingFailRequest error_category.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class GpuGateResult:
    passed: bool
    reason: str
    free_vram_mb: int | None = None
    total_vram_mb: int | None = None
    util_percent: int | None = None


@dataclass
class DatasetVerificationResult:
    passed: bool
    reason: str
    sha256: str | None = None
    sample_count: int | None = None
    format: str | None = None


def check_gpu_gate(
    min_free_vram_mb: int,
    max_util_percent: int,
    *,
    required: bool = True,
    nvidia_smi: str = "nvidia-smi",
) -> GpuGateResult:
    """Check GPU availability via ``nvidia-smi`` (safe list-arg invocation)."""
    if not shutil.which(nvidia_smi):
        if required:
            return GpuGateResult(False, "GPU_UNAVAILABLE_NO_NVIDIA_SMI")
        return GpuGateResult(True, "GPU_CHECK_SKIPPED_NO_NVIDIA_SMI")

    cmd = [
        nvidia_smi,
        "--query-gpu=memory.free,memory.total,utilization.gpu",
        "--format=csv,noheader,nounits",
    ]
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
    except (subprocess.TimeoutExpired, OSError) as exc:
        return GpuGateResult(False, f"GPU_QUERY_FAILED:{type(exc).__name__}")

    if proc.returncode != 0:
        return GpuGateResult(False, f"GPU_QUERY_FAILED:rc={proc.returncode}")

    line = proc.stdout.strip().splitlines()[0] if proc.stdout.strip() else ""
    parts = [p.strip() for p in line.split(",")]
    if len(parts) < 3:
        return GpuGateResult(False, "GPU_QUERY_PARSE_FAILED")

    try:
        free_vram = int(float(parts[0]))
        total_vram = int(float(parts[1]))
        util = int(float(parts[2]))
    except ValueError:
        return GpuGateResult(False, "GPU_QUERY_PARSE_FAILED")

    if free_vram < min_free_vram_mb:
        return GpuGateResult(
            False,
            f"GPU_INSUFFICIENT_VRAM:free={free_vram}<min={min_free_vram_mb}",
            free_vram_mb=free_vram,
            total_vram_mb=total_vram,
            util_percent=util,
        )
    if util > max_util_percent:
        return GpuGateResult(
            False,
            f"GPU_UTILIZATION_TOO_HIGH:util={util}>max={max_util_percent}",
            free_vram_mb=free_vram,
            total_vram_mb=total_vram,
            util_percent=util,
        )
    return GpuGateResult(
        True,
        "GPU_OK",
        free_vram_mb=free_vram,
        total_vram_mb=total_vram,
        util_percent=util,
    )


def _iter_files_sorted(root: Path) -> list[Path]:
    if root.is_file():
        return [root]
    return sorted(p for p in root.rglob("*") if p.is_file())


def _dataset_sha256(root: Path) -> str:
    """Deterministic dataset checksum: SHA256 over the sorted (path, sha256)
    manifest. Stable across file mtimes and directory listing order."""
    digest = hashlib.sha256()
    for path in _iter_files_sorted(root):
        rel = path.relative_to(root).as_posix()
        file_digest = hashlib.sha256()
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                file_digest.update(chunk)
        digest.update(rel.encode("utf-8"))
        digest.update(b"\x00")
        digest.update(file_digest.hexdigest().encode("ascii"))
        digest.update(b"\n")
    return digest.hexdigest()


def _count_jsonl_samples(root: Path) -> tuple[int, str | None]:
    """Count samples and detect the dataset format for a directory of JSONL."""
    files = [p for p in _iter_files_sorted(root) if p.suffix.lower() in {".jsonl", ".json"}]
    if not files:
        return 0, None
    total = 0
    fmt: str | None = None
    for path in files:
        try:
            with path.open("r", encoding="utf-8") as handle:
                for line in handle:
                    line = line.strip()
                    if not line:
                        continue
                    obj = json.loads(line)
                    total += 1
                    if fmt is None:
                        if "messages" in obj:
                            fmt = "chat_messages"
                        elif "conversations" in obj:
                            fmt = "chat_conversations"
                        elif "text" in obj:
                            fmt = "text"
        except (json.JSONDecodeError, OSError):
            return total, fmt or "unknown"
    return total, fmt


def verify_dataset(
    dataset_dir: Path,
    *,
    expected_sha256: str | None,
    min_samples: int = 1,
    allowed_formats: frozenset[str] | None = None,
) -> DatasetVerificationResult:
    """Verify a local dataset against the cloud claim before training.

    ``dataset_dir`` MUST already be under the whitelisted training root (the
    caller enforces the path whitelist via TrainingConfig validation).
    """
    allowed_formats = allowed_formats or frozenset({"chat_messages", "chat_conversations", "text"})
    dataset_dir = dataset_dir.expanduser().resolve()
    if not dataset_dir.exists():
        return DatasetVerificationResult(False, "DATASET_NOT_FOUND")

    sha256 = _dataset_sha256(dataset_dir)
    if expected_sha256 and expected_sha256.lower() != sha256:
        return DatasetVerificationResult(
            False,
            f"DATASET_CHECKSUM_MISMATCH:expected={expected_sha256[:16]}...actual={sha256[:16]}...",
            sha256=sha256,
        )

    sample_count, fmt = _count_jsonl_samples(dataset_dir)
    if sample_count < min_samples:
        return DatasetVerificationResult(
            False, f"DATASET_EMPTY:samples={sample_count}<min={min_samples}", sha256=sha256, sample_count=sample_count, format=fmt
        )
    if fmt is None or fmt not in allowed_formats:
        return DatasetVerificationResult(
            False, f"DATASET_FORMAT_UNSUPPORTED:format={fmt}", sha256=sha256, sample_count=sample_count, format=fmt
        )

    return DatasetVerificationResult(True, "DATASET_OK", sha256=sha256, sample_count=sample_count, format=fmt)
