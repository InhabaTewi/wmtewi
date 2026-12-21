"""Local explicit-job spool and durable at-most-once claim attempts."""

import json
import os
from pathlib import Path
from uuid import UUID

from apps.local_model_worker.config import _require_private_directory, _require_private_file


class ExactJobJournal:
    def __init__(self, identity_directory: Path) -> None:
        _require_private_directory(identity_directory)
        self.directory = identity_directory
        self.path = identity_directory / "r12c09-job-attempts.jsonl"
        if self.path.is_symlink():
            raise ValueError("Job journal must not be a symlink")
        if not self.path.exists():
            with self.path.open("x", encoding="utf-8"):
                pass
        _require_private_file(self.path)

    def attempted(self) -> set[UUID]:
        _require_private_file(self.path)
        attempted = set()
        for line in self.path.read_text(encoding="utf-8").splitlines():
            entry = json.loads(line)
            if not isinstance(entry, dict) or entry.get("event") != "claim_attempt":
                raise ValueError("Job journal contains an invalid entry")
            attempted.add(UUID(entry["job_id"]))
        return attempted

    def record_attempt(self, job_id: UUID) -> None:
        _require_private_file(self.path)
        if job_id in self.attempted():
            raise ValueError("A claim attempt for this job already exists")
        with self.path.open("a", encoding="utf-8") as file:
            file.write(json.dumps({"event": "claim_attempt", "job_id": str(job_id)}) + "\n")
            file.flush()
            os.fsync(file.fileno())

    def read_spool(self, path: Path) -> list[UUID]:
        if path.parent != self.directory or path.is_symlink():
            raise ValueError("Job spool must be a private file in the identity directory")
        _require_private_file(path)
        if path.stat().st_size > 1024 * 1024:
            raise ValueError("Job spool exceeds its size limit")
        return [UUID(line.strip()) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
