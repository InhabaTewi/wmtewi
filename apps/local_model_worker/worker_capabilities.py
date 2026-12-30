"""Unified worker capability state (T09-25D-3B-R5).

Single source of truth for the capability set shared by the inference
heartbeat and the training executor. This resolves the last-writer-wins race
where the inference heartbeat (``["llm.inference"]``) overwrote the training
capability declared by ``register_training_worker``
(``["llm.inference", "model.training.qlora"]``) on the shared
``windows-rtx5090-01`` worker ID.

Design rules (all enforced here, so every consumer gets the same behavior):

* The default capability set is ``["llm.inference"]``.
* ``model.training.qlora`` is **OFF by default** and only appears after an
  explicit, authorized local operation (``enable_training_capability``).
* Every heartbeat re-reads the validated shared state (atomic read), so a
  long-running process never serves a stale, cached capability set.
* The training executor reads the *same* state at registration time.
* The state file contains **only** capability names — never tokens or any
  other credential.
* Updates are atomic (temp file + ``os.replace``) with validation, dedupe and
  a stable ordering derived from the ``WorkerCapability`` enum declaration.
"""

from __future__ import annotations

import json
import logging
import os
import tempfile
from collections.abc import Iterable
from pathlib import Path

from packages.schemas.worker import WorkerCapability

logger = logging.getLogger(__name__)

DEFAULT_CAPABILITY_STATE_PATH = Path("D:/inaba-local-model/worker/worker_capabilities.state.json")

TRAINING_CAPABILITY = WorkerCapability.MODEL_TRAINING_QLORA.value

# Stable canonical order == enum declaration order. This guarantees a
# deterministic, deduplicated serialization regardless of caller ordering.
_CANONICAL_ORDER = {member.value: index for index, member in enumerate(WorkerCapability)}

DEFAULT_CAPABILITIES: list[str] = [WorkerCapability.LLM_INFERENCE.value]


class CapabilityStateError(ValueError):
    """Raised when the shared capability state is invalid or disallowed."""


def allowed_capabilities() -> frozenset[str]:
    return frozenset(member.value for member in WorkerCapability)


def normalize_capabilities(values: Iterable[str]) -> list[str]:
    """Validate, dedupe and stably order a capability sequence.

    Raises :class:`CapabilityStateError` for any unknown capability. Returns a
    new list of canonical capability strings in stable enum-declaration order.
    """
    allowed = allowed_capabilities()
    seen: set[str] = set()
    result: list[str] = []
    for value in values:
        if not isinstance(value, str) or value not in allowed:
            raise CapabilityStateError(f"invalid worker capability: {value!r}")
        if value not in seen:
            seen.add(value)
            result.append(value)
    result.sort(key=lambda cap: _CANONICAL_ORDER[cap])
    return result


def default_capabilities() -> list[str]:
    return list(DEFAULT_CAPABILITIES)


def resolve_capabilities(path: Path | None = None, *, strict: bool = True) -> list[str]:
    """Read the validated shared capability state.

    * Missing file -> ``DEFAULT_CAPABILITIES`` (never assumes training).
    * ``strict=True`` raises :class:`CapabilityStateError` on invalid content.
    * ``strict=False`` falls back to ``DEFAULT_CAPABILITIES`` on any error, so a
      corrupt state file can never take the heartbeat offline or drop the
      resident inference capability.
    """
    state_path = path or DEFAULT_CAPABILITY_STATE_PATH
    try:
        raw = state_path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return default_capabilities()
    except OSError as exc:
        if strict:
            raise CapabilityStateError(f"cannot read capability state: {exc}") from exc
        logger.warning("capability state unreadable (%s); using default capabilities", exc)
        return default_capabilities()

    try:
        payload = json.loads(raw)
    except ValueError as exc:
        if strict:
            raise CapabilityStateError(f"capability state is not valid JSON: {exc}") from exc
        logger.warning("capability state is not valid JSON; using default capabilities")
        return default_capabilities()

    if not isinstance(payload, dict) or not isinstance(payload.get("capabilities"), list):
        if strict:
            raise CapabilityStateError("capability state must be an object with a 'capabilities' list")
        logger.warning("capability state shape invalid; using default capabilities")
        return default_capabilities()

    try:
        return normalize_capabilities(payload["capabilities"])
    except CapabilityStateError:
        if strict:
            raise
        logger.warning("capability state contains an invalid capability; using default capabilities")
        return default_capabilities()


def write_capabilities(path: Path, capabilities: Iterable[str]) -> list[str]:
    """Atomically persist a validated, normalized capability set (no secrets)."""
    normalized = normalize_capabilities(capabilities)
    state_path = path or DEFAULT_CAPABILITY_STATE_PATH
    state_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {"capabilities": normalized}
    fd, tmp_name = tempfile.mkstemp(dir=str(state_path.parent), prefix=".capabilities-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=True, indent=2)
            handle.write("\n")
        os.replace(tmp_name, state_path)
    finally:
        if os.path.exists(tmp_name):
            try:
                os.remove(tmp_name)
            except OSError:
                pass
    return normalized


def enable_training_capability(path: Path | None = None) -> list[str]:
    """Explicit, authorized local operation: turn the training capability on."""
    return write_capabilities(
        path or DEFAULT_CAPABILITY_STATE_PATH,
        [WorkerCapability.LLM_INFERENCE.value, WorkerCapability.MODEL_TRAINING_QLORA.value],
    )


def disable_training_capability(path: Path | None = None) -> list[str]:
    """Explicit, authorized local operation: turn the training capability off."""
    return write_capabilities(path or DEFAULT_CAPABILITY_STATE_PATH, [WorkerCapability.LLM_INFERENCE.value])


def capabilities_to_enums(values: Iterable[str]) -> list[WorkerCapability]:
    return [WorkerCapability(value) for value in values]
