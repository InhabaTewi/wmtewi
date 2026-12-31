"""Compatibility adapter between legacy and GPU-pool worker representations.

Historically the local-model console read ``WorkerNode.capabilities`` as a
``dict`` (``{"enabled": bool, "capabilities": [...], "gpu": ...}``). The GPU-pool
worker protocol now stores capabilities as a ``list[str]`` and keeps runtime state
in dedicated columns on ``WorkerNode``. This module centralises the translation so
neither representation can crash the read path, no real field is lost, and
historical/abnormal shapes degrade to an explicit, deterministic result instead of
raising ``AttributeError``.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from packages.persistence.models import WorkerNode
from packages.schemas.local_model import WorkerRead
from packages.schemas.worker import WorkerStatus, effective_worker_status


def normalize_capabilities(value: Any) -> list[str]:
    """Return a stable ``list[str]`` for any historical/current capabilities shape.

    Accepts a list (current GPU-pool protocol), a legacy dict carrying a
    ``capabilities`` list, ``None``/empty values, a bare string, and other
    abnormal shapes. Unknown fields are ignored; non-string entries are coerced.
    """
    if isinstance(value, dict):
        value = value.get("capabilities", [])
    if value is None:
        return []
    if isinstance(value, str):
        return [value] if value.strip() else []
    if isinstance(value, (list, tuple, set)):
        result: list[str] = []
        for item in value:
            if item is None:
                continue
            if isinstance(item, str):
                if item.strip():
                    result.append(item)
            else:
                result.append(str(item))
        return result
    return []


def _legacy_dict(node: WorkerNode) -> dict[str, Any]:
    return node.capabilities if isinstance(node.capabilities, dict) else {}


def _legacy_text(node: WorkerNode, key: str) -> str | None:
    value = _legacy_dict(node).get(key)
    return value if isinstance(value, str) and value else None


def coerce_status(raw: str | None) -> str:
    """Normalise a ``WorkerNode.status`` value to a lowercase console string."""
    if not raw:
        return "registering"
    upper = raw.upper()
    for status in WorkerStatus:
        if upper == status.value:
            return status.value.lower()
    return "unknown"


def effective_status_string(node: WorkerNode, now: datetime, timeout_seconds: int) -> str:
    """Compute the effective status (heartbeat-aware) as a lowercase string."""
    try:
        reported = WorkerStatus(node.status.upper())
    except ValueError:
        reported = WorkerStatus.OFFLINE
    effective = effective_worker_status(reported, node.last_heartbeat_at, now, timeout_seconds)
    return effective.value.lower()


def is_online(node: WorkerNode, now: datetime, timeout_seconds: int) -> bool:
    """True when the node is actively online (heartbeat not stale)."""
    return effective_status_string(node, now, timeout_seconds) == "online"


def worker_read(node: WorkerNode, now: datetime, heartbeat_timeout_seconds: int) -> WorkerRead:
    """Map a ``WorkerNode`` to the legacy ``WorkerRead`` schema without data loss."""
    capabilities = normalize_capabilities(node.capabilities)
    legacy = _legacy_dict(node)

    # Legacy dict fallbacks only apply when the dedicated column is unset, so
    # current GPU-pool data always wins and historical dict data is preserved.
    vram_gb = node.vram_total_mb / 1024.0 if node.vram_total_mb is not None else None
    if vram_gb is None and isinstance(legacy.get("vram_gb"), (int, float)):
        vram_gb = float(legacy["vram_gb"])

    return WorkerRead(
        worker_id=node.id,
        hostname=node.node_name,
        status=effective_status_string(node, now, heartbeat_timeout_seconds),
        enabled=node.enabled,
        last_heartbeat=node.last_heartbeat_at,
        gpu=node.gpu_name or _legacy_text(node, "gpu"),
        vram_gb=vram_gb,
        current_job=node.current_task_id or _legacy_text(node, "current_job"),
        queue_length=0,
        version=node.service_version or _legacy_text(node, "version"),
        branch=_legacy_text(node, "branch"),
        commit=_legacy_text(node, "commit"),
        capabilities=capabilities,
        loaded_model=node.loaded_model,
        capability_statuses=node.capability_statuses or {},
        last_error=node.last_error_category or _legacy_text(node, "last_error"),
    )
