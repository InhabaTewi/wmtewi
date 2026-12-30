"""Private files used by the local GPU lifecycle candidate."""

import os
import stat
from pathlib import Path

from scripts.windows_worker_heartbeat import _lock_exclusive


def _require_private_windows_handle(handle, sid) -> None:
    import ntsecuritycon
    import win32security

    info = win32security.GetSecurityInfo(
        handle, win32security.SE_FILE_OBJECT,
        win32security.OWNER_SECURITY_INFORMATION | win32security.DACL_SECURITY_INFORMATION,
    )
    acl = info.GetSecurityDescriptorDacl()
    if info.GetSecurityDescriptorOwner() != sid or acl is None or acl.GetAceCount() != 1:
        raise ValueError("R12C_PRIVATE_FILE_ACL_INVALID")
    header, mask, trustee = acl.GetAce(0)
    if (header[0] != win32security.ACCESS_ALLOWED_ACE_TYPE or trustee != sid
            or mask & ntsecuritycon.FILE_ALL_ACCESS != ntsecuritycon.FILE_ALL_ACCESS):
        raise ValueError("R12C_PRIVATE_FILE_ACL_INVALID")


def open_private(path: Path, mode: str, *, encoding: str | None = None, buffering: int = -1):
    if mode not in {"x", "a", "a+b"}:
        raise ValueError("PRIVATE_FILE_MODE_INVALID")
    exclusive = mode == "x"
    flags = os.O_RDWR | (os.O_EXCL if exclusive else os.O_APPEND)
    if os.name == "nt":
        import msvcrt

        import ntsecuritycon
        import pywintypes
        import win32api
        import win32con
        import win32file
        import win32security

        token = win32security.OpenProcessToken(win32api.GetCurrentProcess(), win32con.TOKEN_QUERY)
        try:
            sid = win32security.GetTokenInformation(token, win32security.TokenUser)[0]
        finally:
            token.Close()
        acl = win32security.ACL()
        acl.AddAccessAllowedAce(win32security.ACL_REVISION, ntsecuritycon.FILE_ALL_ACCESS, sid)
        descriptor = win32security.SECURITY_DESCRIPTOR()
        descriptor.SetSecurityDescriptorOwner(sid, False)
        descriptor.SetSecurityDescriptorDacl(1, acl, 0)
        descriptor.SetSecurityDescriptorControl(win32security.SE_DACL_PROTECTED, win32security.SE_DACL_PROTECTED)
        attributes = win32security.SECURITY_ATTRIBUTES()
        attributes.SECURITY_DESCRIPTOR = descriptor
        try:
            handle = win32file.CreateFile(
                str(path), win32con.GENERIC_READ | win32con.GENERIC_WRITE,
                win32con.FILE_SHARE_READ | win32con.FILE_SHARE_WRITE, attributes,
                win32con.CREATE_NEW if exclusive else win32con.OPEN_ALWAYS,
                win32con.FILE_ATTRIBUTE_NORMAL | win32file.FILE_FLAG_OPEN_REPARSE_POINT, None,
            )
        except pywintypes.error as exc:
            if exclusive and exc.winerror in (80, 183):
                raise FileExistsError(str(path)) from exc
            raise
        try:
            info = win32file.GetFileInformationByHandle(handle)
            if info[0] & (win32con.FILE_ATTRIBUTE_REPARSE_POINT | win32con.FILE_ATTRIBUTE_DIRECTORY) or info[7] != 1:
                raise ValueError("R12C_PRIVATE_FILE_REQUIRED")
            _require_private_windows_handle(handle, sid)
            raw_handle = handle.Detach()
            try:
                fd = msvcrt.open_osfhandle(raw_handle, flags | os.O_BINARY)
            except BaseException:
                win32api.CloseHandle(raw_handle)
                raise
        finally:
            handle.Close()
    else:
        fd = os.open(path, flags | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0), 0o600)
        try:
            actual = os.fstat(fd)
            named = path.lstat()
            if (not stat.S_ISREG(actual.st_mode) or actual.st_nlink != 1
                    or (actual.st_dev, actual.st_ino) != (named.st_dev, named.st_ino)):
                raise ValueError("R12C_PRIVATE_FILE_REQUIRED")
            if actual.st_uid != os.getuid() or stat.S_IMODE(actual.st_mode) != 0o600:
                raise ValueError("R12C_PRIVATE_FILE_ACL_INVALID")
        except BaseException:
            os.close(fd)
            raise
    try:
        return os.fdopen(fd, "a+b" if mode == "a+b" else "a" if mode == "a" else "w",
                         buffering=buffering, encoding=encoding)
    except BaseException:
        os.close(fd)
        raise


class PrivateSingleInstanceLock:
    def __init__(self, path: Path):
        self.path = path
        self._handle = None

    def acquire(self) -> bool:
        handle = open_private(self.path, "a+b")
        try:
            _lock_exclusive(handle)
        except (OSError, ValueError):
            handle.close()
            return False
        self._handle = handle
        return True

    def release(self) -> None:
        if self._handle is not None:
            try:
                self._handle.close()
            finally:
                self._handle = None
