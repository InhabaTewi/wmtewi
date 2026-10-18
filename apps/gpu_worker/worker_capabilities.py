"""Shared worker capability state (R7 single source of truth).

R7 source synced from the Cloud deployment tree
(``/proj/wm/wmtewi/app/apps/gpu_worker/worker_capabilities.py``). The state is a
single JSON object ``{"training_enabled": <bool>}`` — *not* a capability list.
This differs from the legacy R5 module (``apps.local_model_worker.worker_capabilities``)
which stored ``{"capabilities": [...]}``. R7 is the canonical format going
forward.

Semantics:

* ``LLM_INFERENCE`` is always advertised (resident capability).
* ``MODEL_TRAINING_QLORA`` is advertised only when ``training_enabled`` is true.

The heartbeat worker *reads* this state fresh before every registration /
heartbeat so a training-window open/close is reflected on the next heartbeat
without restarting the worker. The training window is opened/closed by an
explicit operator/authorized action, not automatically.

Windows adaptation: ``DEFAULT_STATE_PATH`` is an absolute path under the worker
runtime directory, and the file is written atomically with an ACL restricted to
the current identity (see :mod:`apps.gpu_worker.worker_token`).
"""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

from apps.gpu_worker.worker_token import WORKER_RUNTIME_DIR, restrict_file_acl
from packages.schemas.worker import WorkerCapability

INFERENCE_CAPABILITY = WorkerCapability.LLM_INFERENCE
TRAINING_CAPABILITY = WorkerCapability.MODEL_TRAINING_QLORA

DEFAULT_STATE_PATH = WORKER_RUNTIME_DIR / "worker_capabilities.state.json"


class CapabilityStateError(RuntimeError):
    """Raised when the shared capability state is missing or corrupt."""


def capabilities_for(training_enabled: bool) -> list[WorkerCapability]:
    """Return the capability union for a given training window state."""
    capabilities = [INFERENCE_CAPABILITY]
    if training_enabled:
        capabilities.append(TRAINING_CAPABILITY)
    return capabilities


class WorkerCapabilityStore:
    """Read/write the shared ``training_enabled`` capability state file."""

    def __init__(self, path: Path = DEFAULT_STATE_PATH) -> None:
        self.path = path

    def training_enabled(self) -> bool:
        try:
            raw = self.path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return False
        except OSError as exc:
            raise CapabilityStateError(f"capability state is unreadable: {exc}") from exc
        try:
            payload = json.loads(raw)
        except ValueError as exc:
            raise CapabilityStateError("capability state is not valid JSON") from exc
        if not isinstance(payload, dict) or not isinstance(payload.get("training_enabled"), bool):
            raise CapabilityStateError("capability state must contain a boolean 'training_enabled'")
        return payload["training_enabled"]

    def current_capabilities(self) -> list[WorkerCapability]:
        return capabilities_for(self.training_enabled())

    def set_training_enabled(self, enabled: bool) -> None:
        self._atomic_write(json.dumps({"training_enabled": bool(enabled)}))

    def _atomic_write(self, data: str) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_path = tempfile.mkstemp(
            dir=str(self.path.parent), prefix=f".{self.path.name}.", suffix=".tmp"
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp_path, self.path)
        except BaseException:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
            raise
        restrict_file_acl(self.path)
