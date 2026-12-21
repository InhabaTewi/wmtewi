"""Per-worker token persistence shared between worker processes.

R7 source synced from the Cloud deployment tree
(``/proj/wm/wmtewi/app/apps/gpu_worker/worker_token.py``). This module keeps the
same public API and atomic-write semantics, with two Windows adaptations:

* ``DEFAULT_TOKEN_PATH`` is an absolute path under the worker runtime directory
  (``D:/inaba-local-model/worker``), not a CWD-relative path. Windows CLIs and
  services are started from varying working directories, so a relative path is
  not safe.
* After an atomic ``os.replace`` the file ACL is restricted to the current
  Windows identity using ``icacls``. POSIX ``chmod(0o600)`` alone does not
  guarantee access control on NTFS, so it is only used as a POSIX fallback.

Security invariants:

* Token contents are never logged, never interpolated into an exception
  message, never placed on a command line, and never committed to VCS.
* Empty tokens are rejected before any file write.
* The file is written atomically (mkstemp + fsync + os.replace) so a reader
  never observes a partial token.
"""

from __future__ import annotations

import getpass
import os
import subprocess
import tempfile
from pathlib import Path

WORKER_RUNTIME_DIR = Path("D:/inaba-local-model/worker")
DEFAULT_TOKEN_PATH = WORKER_RUNTIME_DIR / "worker_token.txt"


def _current_windows_identity() -> str | None:
    """Return ``DOMAIN\\USER`` for the current Windows process, else ``None``."""
    if os.name != "nt":
        return None
    user = os.environ.get("USERNAME")
    domain = os.environ.get("USERDOMAIN")
    if user:
        return f"{domain}\\{user}" if domain else user
    try:
        return getpass.getuser()
    except Exception:  # pragma: no cover - defensive only
        return None


def restrict_file_acl(path: Path) -> None:
    """Restrict a file to the current identity (the POSIX ``0600`` equivalent).

    On Windows this removes inherited ACL entries and grants the current
    identity Full control only. On POSIX it applies ``chmod(0o600)``. The
    function is a module-level callable so tests can monkeypatch it.
    """
    if os.name == "nt":
        identity = _current_windows_identity()
        if identity is None:
            os.chmod(path, 0o600)
            return
        result = subprocess.run(
            ["icacls", str(path), "/inheritance:r", "/grant:r", f"{identity}:(F)"],
            capture_output=True,
            text=True,
        )
        if result.returncode != 0:
            raise OSError(f"icacls failed to restrict ACL on {path}: {result.stderr.strip()}")
    else:
        os.chmod(path, 0o600)


class WorkerTokenStore:
    """Atomic, ACL-restricted persistence of the per-worker credential.

    The heartbeat worker is the sole registrant: it receives the fresh
    ``worker_token`` from the registry and persists it here. The training
    executor only ever *reads* this file and must never register/rotate the
    token itself, because rotating the token invalidates the heartbeat's copy.
    """

    def __init__(self, path: Path = DEFAULT_TOKEN_PATH) -> None:
        self.path = path

    def write(self, token: str) -> None:
        if not token or not token.strip():
            raise ValueError("worker token must be a non-empty string")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_path = tempfile.mkstemp(
            dir=str(self.path.parent), prefix=f".{self.path.name}.", suffix=".tmp"
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(token)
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

    def read(self) -> str | None:
        try:
            content = self.path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return None
        except OSError:
            return None
        token = content.strip()
        return token or None

    def clear(self) -> None:
        try:
            self.path.unlink()
        except FileNotFoundError:
            pass
