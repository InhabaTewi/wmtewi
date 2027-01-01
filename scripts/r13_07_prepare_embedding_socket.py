"""Prepare a dedicated Linux directory entry for an OpenSSH reverse socket."""

import errno
import os
import socket
import stat
import sys
from pathlib import Path


def prepare(path: Path) -> None:
    import fcntl

    owner = os.geteuid()
    directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        info = os.fstat(directory)
        if info.st_uid != owner or stat.S_IMODE(info.st_mode) != 0o700:
            raise PermissionError("Reverse socket requires a dedicated mode-0700 directory")
        fcntl.flock(directory, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            original = os.stat(path.name, dir_fd=directory, follow_symlinks=False)
        except FileNotFoundError:
            return
        if original.st_uid != owner or not stat.S_ISSOCK(original.st_mode):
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
    finally:
        os.close(directory)


if __name__ == "__main__":
    try:
        prepare(Path(sys.argv[1]))
    except OSError as exc:
        print(f"EMBEDDING_SOCKET_PREPARE_FAILED {type(exc).__name__}", file=sys.stderr)
        sys.exit(1)
