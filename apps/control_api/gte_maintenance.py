"""Local administrator-only control of the shared GTE admission gate."""

import argparse
import getpass
import json
import sys

from fastapi import HTTPException

from apps.control_api import dependencies
from packages.knowledge.maintenance import GTEGate, GTEGateUnavailable
from packages.knowledge.service import KnowledgeService


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("enable", "status", "disable"))
    action = parser.parse_args().action
    if not sys.stdin.isatty():
        print("An interactive terminal is required", file=sys.stderr)
        return 1
    token = getpass.getpass("Administrator session token: ")
    try:
        with dependencies.SessionLocal() as session:
            user = dependencies.get_optional_current_user(authorization=f"Bearer {token}", session=session)
            dependencies.require_current_admin_user(dependencies.require_current_user(user))
        if dependencies.settings.embedding_model != KnowledgeService.GTE_INSTRUCT_MODEL:
            print("GTE_GATE_TARGET_MISMATCH", file=sys.stderr)
            return 1
        enabled = {"enable": True, "disable": False, "status": None}[action]
        print(json.dumps(GTEGate(dependencies.gate_engine).status(enabled=enabled)))
    except HTTPException:
        print("Administrator authentication required", file=sys.stderr)
        return 1
    except GTEGateUnavailable:
        print("GTE_GATE_UNAVAILABLE", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
