"""Windows root grants and file operations with handle-based reparse checks."""

from __future__ import annotations

import ctypes
import hashlib
import os
import re
import stat
from contextlib import ExitStack, contextmanager
from ctypes import wintypes
from pathlib import Path

from .registry import ToolError

_RESERVED = re.compile(r"(?i)(con|prn|aux|nul|com[1-9¹²³]|lpt[1-9¹²³])(?:\.|$)")
_MAX_READ = 64 * 1024
_MAX_COPY = 8 * 1024 * 1024


def relative_parts(value: str, *, directory: bool = False) -> tuple[str, ...]:
    if directory and value == ".":
        return ()
    parts = tuple(value.replace("\\", "/").split("/"))
    if any(
        not item or item in {".", ".."} or item.endswith((".", " ")) or len(item) > 255
        or any(ord(char) < 32 or char in '<>:"|?*' for char in item) or _RESERVED.match(item)
        for item in parts
    ):
        raise ToolError("unsafe_relative_path")
    return parts


def local_root(value: str) -> Path:
    path = Path(value)
    if not path.is_absolute() or not re.fullmatch(r"[A-Za-z]:", path.drive) or len(path.parts) < 2:
        raise ToolError("root_must_be_local_directory")
    relative_parts("/".join(path.parts[1:]))
    return path


class _HandleInfo(ctypes.Structure):
    _fields_ = [
        ("attributes", wintypes.DWORD), ("creation", wintypes.FILETIME),
        ("access", wintypes.FILETIME), ("modified", wintypes.FILETIME),
        ("volume", wintypes.DWORD), ("size_high", wintypes.DWORD), ("size_low", wintypes.DWORD),
        ("links", wintypes.DWORD), ("index_high", wintypes.DWORD), ("index_low", wintypes.DWORD),
    ]


class WindowsFiles:
    def __init__(self):
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        self._create = k32.CreateFileW
        self._create.argtypes = [
            wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
            wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE,
        ]
        self._create.restype = wintypes.HANDLE
        self._info = k32.GetFileInformationByHandle
        self._info.argtypes = [wintypes.HANDLE, ctypes.POINTER(_HandleInfo)]
        self._info.restype = wintypes.BOOL
        self._close = k32.CloseHandle
        self._close.argtypes = [wintypes.HANDLE]
        self._close.restype = wintypes.BOOL
        self._delete = k32.SetFileInformationByHandle
        self._delete.argtypes = [wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD]
        self._delete.restype = wintypes.BOOL

    def _open(self, path: Path, *, directory: bool = False, create: bool = False):
        # FILE_LIST_DIRECTORY participates in sharing checks. Attribute-only
        # access does not reserve a directory against rename on Windows.
        access = 0x81 if directory else (0xC0010000 if create else 0x80000000)
        share = 1 if not create else 0
        flags = 0x00200000 | (0x02000000 if directory else 0)
        handle = self._create(str(path), access, share, None, 1 if create else 3, flags, None)
        if handle == ctypes.c_void_p(-1).value:
            error = ctypes.get_last_error()
            if error in {80, 183}:
                raise ToolError("destination_exists")
            if error in {5, 32}:
                raise ToolError("path_access_denied")
            raise ToolError("path_not_available", "not_available")
        info = _HandleInfo()
        if not self._info(handle, ctypes.byref(info)):
            self._close(handle)
            raise ToolError("file_identity_unavailable")
        if info.attributes & 0x400 or bool(info.attributes & 0x10) != directory or not directory and info.links != 1:
            self._close(handle)
            raise ToolError("unsafe_file_identity")
        return handle

    @contextmanager
    def parents(self, root: Path, parts: tuple[str, ...]):
        """Hold directories without sharing writes/deletes until the effect ends."""
        with ExitStack() as cleanup:
            current = Path(root.anchor)
            for name in (*root.parts[1:], *parts):
                current /= name
                cleanup.callback(self._close, self._open(current, directory=True))
            yield current

    @contextmanager
    def file(self, path: Path, *, create: bool = False):
        import msvcrt

        handle = self._open(path, create=create)
        try:
            fd = msvcrt.open_osfhandle(handle, os.O_BINARY | (os.O_RDWR if create else os.O_RDONLY))
        except OSError:
            self._close(handle)
            raise
        with os.fdopen(fd, "r+b" if create else "rb") as stream:
            try:
                yield stream
            except BaseException:
                if create:
                    requested = wintypes.BOOL(True)
                    if not self._delete(handle, 4, ctypes.byref(requested), ctypes.sizeof(requested)):
                        raise ToolError("created_file_cleanup_failed", "failed") from None
                raise

    def list(self, root: Path, relative: str, limit: int) -> dict:
        parts = relative_parts(relative, directory=True)
        with self.parents(root, parts) as folder, os.scandir(folder) as items:
            found = []
            for entry in items:
                if len(found) == limit:
                    return {"entries": sorted(found, key=lambda item: item["name"]), "truncated": True}
                info = entry.stat(follow_symlinks=False)
                flags = getattr(info, "st_file_attributes", 0)
                kind = "link" if flags & 0x400 else "directory" if stat.S_ISDIR(info.st_mode) else "file"
                found.append({"name": entry.name, "kind": kind})
            return {"entries": sorted(found, key=lambda item: item["name"]), "truncated": False}

    def read(self, root: Path, relative: str) -> dict:
        parts = relative_parts(relative)
        with self.parents(root, parts[:-1]) as parent, self.file(parent / parts[-1]) as stream:
            raw = stream.read(_MAX_READ + 1)
        if len(raw) > _MAX_READ:
            raise ToolError("file_size_limit")
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError as error:
            raise ToolError("file_requires_utf8_text") from error
        if "\x00" in text:
            raise ToolError("file_requires_utf8_text")
        return {"size_bytes": len(raw), "kind": "utf8_text", "text": text}

    def create(self, root: Path, relative: str, raw: bytes) -> dict:
        parts = relative_parts(relative)
        if len(raw) > _MAX_COPY:
            raise ToolError("file_size_limit")
        with self.parents(root, parts[:-1]) as parent, self.file(parent / parts[-1], create=True) as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
            stream.seek(0)
            if stream.read(len(raw) + 1) != raw:
                raise ToolError("file_postcondition_failed", "failed")
        return {"size_bytes": len(raw), "kind": "file", "sha256": hashlib.sha256(raw).hexdigest()}

    def copy(self, source: Path, relative: str, destination: Path, target: str) -> dict:
        parts = relative_parts(relative)
        with self.parents(source, parts[:-1]) as parent, self.file(parent / parts[-1]) as stream:
            raw = stream.read(_MAX_COPY + 1)
        return self.create(destination, target, raw)
