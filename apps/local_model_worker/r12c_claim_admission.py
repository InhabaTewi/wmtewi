"""Durable coordination between worker job claims and local model lifecycle."""

import hashlib
import json
import math
import os
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator
from uuid import uuid4

from apps.local_model_worker.config import _require_private_directory, _require_private_file


class ClaimAdmissionError(RuntimeError):
    pass


class ClaimAdmissionFile:
    MAX_BYTES = 16384

    def __init__(self, path: Path, worker_id: str) -> None:
        if not path.is_absolute() or not worker_id:
            raise ClaimAdmissionError("CLAIM_ADMISSION_CONFIGURATION_INVALID")
        self.path = path
        self.worker_id = worker_id
        self.lock_path = path.with_name(path.name + ".lock")

    @contextmanager
    def _locked(self) -> Iterator[None]:
        _require_private_directory(self.path.parent)
        if self.lock_path.is_symlink():
            raise ClaimAdmissionError("CLAIM_ADMISSION_LOCK_INVALID")
        from apps.local_model_worker.private_file import PrivateSingleInstanceLock

        lock = PrivateSingleInstanceLock(self.lock_path)
        if not lock.acquire():
            raise ClaimAdmissionError("CLAIM_ADMISSION_BUSY")
        try:
            _require_private_file(self.lock_path)
            yield
        finally:
            lock.release()

    def _read(self) -> dict | None:
        if self.path.is_symlink():
            raise ClaimAdmissionError("CLAIM_ADMISSION_FILE_INVALID")
        try:
            self.path.lstat()
        except FileNotFoundError:
            return None
        try:
            from apps.local_model_worker.private_file import open_private

            stream_context = open_private(self.path, "a+b")
        except FileNotFoundError:
            return None
        with stream_context as stream:
            stream.seek(0)
            raw = stream.read(self.MAX_BYTES + 1)
        if len(raw) > self.MAX_BYTES:
            raise ClaimAdmissionError("CLAIM_ADMISSION_FILE_INVALID")
        try:
            envelope = json.loads(raw)
            state = envelope["state"]
            digest = envelope["sha256"]
        except (ValueError, TypeError, KeyError) as exc:
            raise ClaimAdmissionError("CLAIM_ADMISSION_FILE_INVALID") from exc
        canonical = json.dumps(state, sort_keys=True, separators=(",", ":")).encode("utf-8")
        if (not isinstance(envelope, dict) or set(envelope) != {"state", "sha256"}
                or not isinstance(digest, str) or hashlib.sha256(canonical).hexdigest() != digest
                or not self._valid_state(state) or state["worker_id"] != self.worker_id):
            raise ClaimAdmissionError("CLAIM_ADMISSION_FILE_INVALID")
        return state

    @staticmethod
    def _valid_state(state: object) -> bool:
        if not isinstance(state, dict) or set(state) != {
            "version", "worker_id", "session_id", "admission", "claim", "updated_at"
        }:
            return False
        if (state["version"] != 1 or not isinstance(state["worker_id"], str)
                or (state["session_id"] is not None and not isinstance(state["session_id"], str))
                or not isinstance(state["admission"], str)
                or state["admission"] not in {"OPEN", "CLOSED"}
                or not isinstance(state["updated_at"], (int, float))
                or not math.isfinite(state["updated_at"])):
            return False
        claim = state["claim"]
        if claim is None:
            return True
        return (isinstance(claim, dict)
                and set(claim) == {"attempt_id", "status", "job_id", "lease_expires_at"}
                and isinstance(claim["attempt_id"], str)
                and isinstance(claim["status"], str)
                and claim["status"] in {"CLAIM_PENDING", "ACTIVE", "UNCERTAIN"}
                and (claim["job_id"] is None or isinstance(claim["job_id"], str))
                and (claim["lease_expires_at"] is None or isinstance(claim["lease_expires_at"], str)))

    def _write(self, state: dict) -> None:
        state["updated_at"] = time.time()
        canonical = json.dumps(state, sort_keys=True, separators=(",", ":")).encode("utf-8")
        payload = json.dumps({"state": state, "sha256": hashlib.sha256(canonical).hexdigest()},
                             sort_keys=True, separators=(",", ":")).encode("utf-8")
        temporary = self.path.with_name(f"{self.path.name}.{uuid4().hex}.tmp")
        try:
            from apps.local_model_worker.private_file import open_private

            with open_private(temporary, "x") as stream:
                stream.write(payload.decode("utf-8"))
                stream.flush()
                os.fsync(stream.fileno())
            _require_private_file(temporary)
            os.replace(temporary, self.path)
            _require_private_file(self.path)
        finally:
            try:
                temporary.unlink()
            except FileNotFoundError:
                pass

    def _new_state(self, admission: str, session_id: str | None) -> dict:
        return {"version": 1, "worker_id": self.worker_id, "session_id": session_id,
                "admission": admission, "claim": None, "updated_at": time.time()}

    def initialize_worker(self, session_id: str) -> None:
        with self._locked():
            state = self._read()
            if state is None:
                state = self._new_state("OPEN", session_id)
            else:
                state["session_id"] = session_id
            self._write(state)

    def begin_claim(self, session_id: str, job_id: str | None = None) -> str:
        with self._locked():
            state = self._read()
            if state is None or state["session_id"] != session_id:
                raise ClaimAdmissionError("CLAIM_ADMISSION_SESSION_MISMATCH")
            if state["admission"] != "OPEN":
                raise ClaimAdmissionError("WORKER_CLAIMS_PAUSED")
            if state["claim"] is not None:
                raise ClaimAdmissionError("CLAIM_OUTCOME_UNRESOLVED")
            attempt_id = uuid4().hex
            state["claim"] = {"attempt_id": attempt_id, "status": "CLAIM_PENDING",
                              "job_id": job_id, "lease_expires_at": None}
            self._write(state)
            return attempt_id

    def record_no_claim(self, session_id: str, attempt_id: str) -> None:
        self._update_claim(session_id, attempt_id, None)

    def record_claim(self, session_id: str, attempt_id: str, job_id: str,
                     lease_expires_at: str | None) -> None:
        self._update_claim(session_id, attempt_id,
                           {"attempt_id": attempt_id, "status": "ACTIVE", "job_id": job_id,
                            "lease_expires_at": lease_expires_at})

    def mark_uncertain(self, session_id: str, attempt_id: str) -> None:
        with self._locked():
            state = self._read()
            claim = self._require_attempt(state, session_id, attempt_id)
            claim["status"] = "UNCERTAIN"
            self._write(state)

    def finish_claim(self, session_id: str, attempt_id: str) -> None:
        self._update_claim(session_id, attempt_id, None)

    def _update_claim(self, session_id: str, attempt_id: str, claim: dict | None) -> None:
        with self._locked():
            state = self._read()
            self._require_attempt(state, session_id, attempt_id)
            state["claim"] = claim
            self._write(state)

    @staticmethod
    def _require_attempt(state: dict | None, session_id: str, attempt_id: str) -> dict:
        if (state is None or state["session_id"] != session_id or state["claim"] is None
                or state["claim"]["attempt_id"] != attempt_id):
            raise ClaimAdmissionError("CLAIM_ADMISSION_ATTEMPT_MISMATCH")
        return state["claim"]

    def set_admission(self, admission: str, *, initialize: bool = False) -> dict:
        if admission not in {"OPEN", "CLOSED"}:
            raise ClaimAdmissionError("CLAIM_ADMISSION_STATE_INVALID")
        with self._locked():
            state = self._read()
            if state is None:
                if not initialize:
                    raise ClaimAdmissionError("CLAIM_ADMISSION_STATE_MISSING")
                state = self._new_state(admission, None)
            else:
                if admission == "OPEN" and state["claim"] is not None:
                    raise ClaimAdmissionError("CLAIM_OUTCOME_UNRESOLVED")
                state["admission"] = admission
            self._write(state)
            return state

    def snapshot(self) -> dict:
        with self._locked():
            state = self._read()
            if state is None:
                raise ClaimAdmissionError("CLAIM_ADMISSION_STATE_MISSING")
            return state

    def require_closed_and_idle(self) -> dict:
        state = self.snapshot()
        if state["admission"] != "CLOSED" or state["claim"] is not None:
            raise ClaimAdmissionError("WORKER_CLAIMS_NOT_DRAINED")
        return state
