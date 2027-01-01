"""Prepare a dedicated Linux directory entry for an OpenSSH reverse socket."""

import errno
from contextlib import contextmanager
import os
import socket
import stat
import sys
from pathlib import Path
from typing import Optional


@contextmanager
def private_directory(path: Path, owner: int):
    import fcntl

    if owner != os.geteuid() and os.geteuid() != 0:
        raise PermissionError("Only the SSH administrator may use a different socket owner")
    directory = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        info = os.fstat(directory)
        if info.st_uid != owner or stat.S_IMODE(info.st_mode) != 0o700:
            raise PermissionError("Reverse socket requires a dedicated mode-0700 directory")
        fcntl.flock(directory, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield directory
    finally:
        os.close(directory)


def prepare(path: Path, owner: Optional[int] = None) -> None:
    owner = os.geteuid() if owner is None else owner
    with private_directory(path.parent, owner) as directory:
        try:
            original = os.stat(path.name, dir_fd=directory, follow_symlinks=False)
        except FileNotFoundError:
            return
        if original.st_uid not in (owner, os.geteuid()) or not stat.S_ISSOCK(original.st_mode):
            raise PermissionError("Reverse socket path is not an owned Unix socket")
        with socket.socket(socket.AF_UNIX) as probe:
            probe.settimeout(1)
            try:
                probe.connect(f"/proc/self/fd/{directory}/{path.name}")
            except FileNotFoundError:
                return
            except OSError as exc:
                if exc.errno != errno.ECONNREFUSED:
                    raise
            else:
                raise FileExistsError("Reverse socket already has an active listener")
        current = os.stat(path.name, dir_fd=directory, follow_symlinks=False)
        if not os.path.samestat(original, current):
            raise FileExistsError("Reverse socket entry changed during verification")
        os.unlink(path.name, dir_fd=directory)


def assign_socket(path: Path, owner: int) -> None:
    with private_directory(path.parent, owner) as directory:
        descriptor = os.open(path.name, os.O_PATH | os.O_NOFOLLOW, dir_fd=directory)
        try:
            info = os.fstat(descriptor)
            if info.st_uid != os.geteuid() or not stat.S_ISSOCK(info.st_mode) or stat.S_IMODE(info.st_mode) & 0o077:
                raise PermissionError("Only a private socket created by the SSH account may be assigned")
            # Pin the inode so a concurrent replacement cannot redirect the ownership change.
            os.chown(f"/proc/self/fd/{descriptor}", owner, os.fstat(directory).st_gid)
        finally:
            os.close(descriptor)


if __name__ == "__main__":
    try:
        path = Path(sys.argv[1])
        uid = int(sys.argv[2]) if len(sys.argv) > 2 else None
        if len(sys.argv) > 3 and sys.argv[3] == "assign" and uid is not None:
            assign_socket(path, uid)
        else:
            prepare(path, uid)
    except OSError as exc:
        print(f"EMBEDDING_SOCKET_PREPARE_FAILED {type(exc).__name__}", file=sys.stderr)
        sys.exit(1)
