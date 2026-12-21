"""Local capability-state administration CLI (T09-25D-3B-R5).

Explicit, authorized local operation for switching the shared worker capability
state between inference-only (default) and inference + QLoRA-training (authorized
training window). The state file stores **only capability names** — never tokens.

Usage (all local, offline, no network):

    python scripts/windows_worker_capabilities.py --show
    python scripts/windows_worker_capabilities.py --enable-training --confirm windows-rtx5090-01
    python scripts/windows_worker_capabilities.py --disable-training

Enabling the training capability is a deliberate, double-confirmed action: it
requires ``--confirm <worker-id>`` to match the ``--worker-id`` value, so a
mistyped command cannot accidentally open the training window.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from apps.local_model_worker.worker_capabilities import (  # noqa: E402
    DEFAULT_CAPABILITY_STATE_PATH,
    CapabilityStateError,
    disable_training_capability,
    enable_training_capability,
    resolve_capabilities,
)


def _emit(state_path: Path, capabilities: list[str], action: str) -> None:
    print(
        json.dumps(
            {
                "action": action,
                "state_file": str(state_path),
                "capabilities": capabilities,
            },
            ensure_ascii=False,
            indent=2,
        )
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="Manage the shared worker capability state")
    parser.add_argument("--state", type=Path, default=DEFAULT_CAPABILITY_STATE_PATH, help="capability state file")
    parser.add_argument("--worker-id", default="windows-rtx5090-01", help="worker id used for the --confirm guard")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--show", action="store_true", help="print the current capability set")
    group.add_argument("--enable-training", action="store_true", help="open the training capability window")
    group.add_argument("--disable-training", action="store_true", help="close the training capability window")
    parser.add_argument("--confirm", help="for --enable-training, must equal --worker-id")
    args = parser.parse_args()

    state_path: Path = args.state
    try:
        if args.show:
            _emit(state_path, resolve_capabilities(state_path, strict=True), "show")
            return 0

        if args.enable_training:
            if args.confirm != args.worker_id:
                print(
                    json.dumps(
                        {
                            "action": "enable-training",
                            "status": "REFUSED",
                            "detail": "--confirm must equal --worker-id (an explicit, authorized acknowledgement)",
                        },
                        ensure_ascii=False,
                        indent=2,
                    )
                )
                return 2
            _emit(state_path, enable_training_capability(state_path), "enable-training")
            return 0

        # --disable-training
        _emit(state_path, disable_training_capability(state_path), "disable-training")
        return 0
    except CapabilityStateError as exc:
        print(json.dumps({"status": "ERROR", "detail": str(exc)}, ensure_ascii=False, indent=2))
        return 1


if __name__ == "__main__":
    sys.exit(main())
