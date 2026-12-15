"""Cross-platform filesystem privacy and Windows DACL inspection helpers."""

from __future__ import annotations

import ctypes
import os
from pathlib import Path


def ensure_private_directory(path: Path) -> None:
    """Create missing directories with owner-only permissions on POSIX."""

    target = Path(path)
    missing: list[Path] = []
    current = target
    while not current.exists():
        missing.append(current)
        parent = current.parent
        if parent == current:
            break
        current = parent

    if os.name == "nt":
        target.mkdir(parents=True, exist_ok=True)
        return

    for directory in reversed(missing):
        directory.mkdir(mode=0o700, exist_ok=True)
        try:
            os.chmod(directory, 0o700)
        except OSError:
            pass
    if not missing and target.is_dir():
        return


def set_private_file_permissions(path: Path) -> None:
    """Restrict a private file to owner read/write on POSIX."""

    if os.name == "nt":
        return
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def check_windows_broad_access(directory: Path) -> bool:
    """Return True if a Windows directory DACL allows broad local read/write access."""

    if os.name != "nt":
        return False
    try:
        return _windows_dacl_has_broad_access(directory)
    except OSError:
        return False


def _windows_dacl_has_broad_access(directory: Path) -> bool:
    """Inspect non-inherit-only ALLOW ACEs for Everyone, Authenticated Users, or Users."""

    from ctypes import wintypes

    SE_FILE_OBJECT = 1
    DACL_SECURITY_INFORMATION = 0x00000004
    ACL_SIZE_INFORMATION_CLASS = 2
    ACCESS_ALLOWED_ACE_TYPE = 0
    INHERIT_ONLY_ACE = 0x08
    # FILE_READ_DATA | FILE_WRITE_DATA | GENERIC_READ | GENERIC_WRITE | GENERIC_ALL
    BROAD_DATA_MASK = 0x00000001 | 0x00000002 | 0x80000000 | 0x40000000 | 0x10000000
    WELL_KNOWN_BROAD_SIDS = (
        1,   # WinWorldSid (Everyone)
        17,  # WinAuthenticatedUserSid
        27,  # WinBuiltinUsersSid (BUILTIN\Users)
    )

    class ACL_SIZE_INFORMATION(ctypes.Structure):
        _fields_ = [
            ("AceCount", wintypes.DWORD),
            ("AclBytesInUse", wintypes.DWORD),
            ("AclBytesFree", wintypes.DWORD),
        ]

    class ACE_HEADER(ctypes.Structure):
        _fields_ = [
            ("AceType", ctypes.c_ubyte),
            ("AceFlags", ctypes.c_ubyte),
            ("AceSize", wintypes.WORD),
        ]

    class ACCESS_ALLOWED_ACE(ctypes.Structure):
        _fields_ = [
            ("Header", ACE_HEADER),
            ("Mask", wintypes.DWORD),
            ("SidStart", wintypes.DWORD),
        ]

    advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    advapi32.GetNamedSecurityInfoW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        ctypes.POINTER(ctypes.c_void_p),
        ctypes.POINTER(ctypes.c_void_p),
        ctypes.POINTER(ctypes.c_void_p),
        ctypes.POINTER(ctypes.c_void_p),
        ctypes.POINTER(ctypes.c_void_p),
    ]
    advapi32.GetNamedSecurityInfoW.restype = wintypes.DWORD
    advapi32.GetAclInformation.argtypes = [
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.DWORD,
        wintypes.DWORD,
    ]
    advapi32.GetAclInformation.restype = wintypes.BOOL
    advapi32.GetAce.argtypes = [
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(ctypes.c_void_p),
    ]
    advapi32.GetAce.restype = wintypes.BOOL
    advapi32.CreateWellKnownSid.argtypes = [
        wintypes.DWORD,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.POINTER(wintypes.DWORD),
    ]
    advapi32.CreateWellKnownSid.restype = wintypes.BOOL
    advapi32.EqualSid.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    advapi32.EqualSid.restype = wintypes.BOOL
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p

    dacl = ctypes.c_void_p()
    security_descriptor = ctypes.c_void_p()
    status = advapi32.GetNamedSecurityInfoW(
        str(directory),
        SE_FILE_OBJECT,
        DACL_SECURITY_INFORMATION,
        None,
        None,
        ctypes.byref(dacl),
        None,
        ctypes.byref(security_descriptor),
    )
    if status != 0:
        return False
    try:
        if not dacl.value:
            # A NULL DACL grants unrestricted access to Everyone.
            return True

        broad_sids: list[ctypes.Array] = []
        for sid_type in WELL_KNOWN_BROAD_SIDS:
            buf_size = wintypes.DWORD(68)
            buf = ctypes.create_string_buffer(buf_size.value)
            if advapi32.CreateWellKnownSid(
                sid_type, None, buf, ctypes.byref(buf_size)
            ):
                broad_sids.append(buf)
        if not broad_sids:
            return False

        acl_info = ACL_SIZE_INFORMATION()
        if not advapi32.GetAclInformation(
            dacl,
            ctypes.byref(acl_info),
            ctypes.sizeof(acl_info),
            ACL_SIZE_INFORMATION_CLASS,
        ):
            return False

        sid_offset = ACCESS_ALLOWED_ACE.SidStart.offset
        for index in range(acl_info.AceCount):
            ace_ptr = ctypes.c_void_p()
            if not advapi32.GetAce(dacl, index, ctypes.byref(ace_ptr)):
                continue
            header = ACE_HEADER.from_address(ace_ptr.value)
            if header.AceType != ACCESS_ALLOWED_ACE_TYPE:
                continue
            if header.AceFlags & INHERIT_ONLY_ACE:
                continue
            ace = ACCESS_ALLOWED_ACE.from_address(ace_ptr.value)
            if not (ace.Mask & BROAD_DATA_MASK):
                continue
            sid_ptr = ctypes.c_void_p(ace_ptr.value + sid_offset)
            for well_known in broad_sids:
                if advapi32.EqualSid(sid_ptr, well_known):
                    return True
        return False
    finally:
        if security_descriptor.value:
            kernel32.LocalFree(security_descriptor)
