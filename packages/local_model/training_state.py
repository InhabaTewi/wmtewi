"""T09-25D real QLoRA training state machine.

A pure, auditable state machine for real training jobs. Status names follow the
existing project convention (lowercase). The machine is intentionally strict:
every transition is validated so an out-of-order report can never silently move a
job into an illegal state, and terminal states never transition out.

States:

    DRAFT -> APPROVED -> QUEUED -> CLAIMED -> RUNNING -> SUCCEEDED / FAILED
                \\-> CANCELLED (any non-terminal)
    QUEUED    -> EXPIRED (queue TTL)
    CLAIMED   -> EXPIRED (lease expiry)  | QUEUED (release / recovery)
    RUNNING   -> EXPIRED (execution timeout)
    EXPIRED   -> QUEUED (admin recovery)
    CANCELLED (terminal), SUCCEEDED (terminal), FAILED (terminal)
"""

from __future__ import annotations

DRAFT = "draft"
APPROVED = "approved"
QUEUED = "queued"
CLAIMED = "claimed"
RUNNING = "running"
SUCCEEDED = "succeeded"
FAILED = "failed"
CANCELLED = "cancelled"
EXPIRED = "expired"

TERMINAL_STATES = frozenset({SUCCEEDED, FAILED, CANCELLED})

# Legal transitions. ``None`` is the implicit "no-op" self transition.
_TRANSITIONS: dict[str, frozenset[str]] = {
    DRAFT: frozenset({APPROVED, CANCELLED}),
    APPROVED: frozenset({QUEUED, CANCELLED}),
    QUEUED: frozenset({CLAIMED, CANCELLED, EXPIRED}),
    CLAIMED: frozenset({RUNNING, QUEUED, CANCELLED, EXPIRED, FAILED}),
    RUNNING: frozenset({SUCCEEDED, FAILED, CANCELLED, EXPIRED}),
    EXPIRED: frozenset({QUEUED}),
    SUCCEEDED: frozenset(),
    FAILED: frozenset(),
    CANCELLED: frozenset(),
}


class TrainingStateError(ValueError):
    pass


class TrainingStateMachine:
    def __init__(self) -> None:
        self._transitions = {state: set(next_states) for state, next_states in _TRANSITIONS.items()}

    def can_transition(self, current: str, target: str) -> bool:
        return current in self._transitions and target in self._transitions[current]

    def transition(self, current: str, target: str) -> str:
        """Return ``target`` when the transition is legal; raise otherwise.

        A no-op (``current == target``) is allowed for idempotency. Terminal
        states never transition out.
        """
        if current == target:
            return target
        if current not in self._transitions:
            raise TrainingStateError(f"unknown training state: {current!r}")
        if not self.can_transition(current, target):
            raise TrainingStateError(f"illegal training transition: {current!r} -> {target!r}")
        return target

    @staticmethod
    def is_terminal(state: str) -> bool:
        return state in TERMINAL_STATES
