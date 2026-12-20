"""Windows adapters. Files, Git and audio are loaded only for the selected OS."""

from __future__ import annotations

import ctypes as c
import os
import secrets
import subprocess
import time
from ctypes import wintypes as wt
from dataclasses import dataclass
from pathlib import Path

import psutil

from .filesystem import WindowsFiles
from .git_read import GitReader, trusted_git
from .registry import ToolError
from .windows_audio import OutputAudio


@dataclass(frozen=True)
class Grant:
    path: Path
    write: bool = False


class WindowsDesktop:
    def __init__(self):
        self.user = c.WinDLL("user32", use_last_error=True)
        self.callback = c.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
        self.user.EnumWindows.argtypes = [self.callback, wt.LPARAM]
        self.user.EnumWindows.restype = wt.BOOL
        self.user.GetWindowThreadProcessId.argtypes = [wt.HWND, c.POINTER(wt.DWORD)]
        self.user.GetWindowThreadProcessId.restype = wt.DWORD
        self.user.GetForegroundWindow.restype = wt.HWND
        self.user.OpenInputDesktop.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
        self.user.OpenInputDesktop.restype = wt.HANDLE
        self.user.CloseDesktop.argtypes = [wt.HANDLE]
        self.user.CloseDesktop.restype = wt.BOOL
        for name in ("IsWindow", "IsWindowVisible", "SetForegroundWindow"):
            method = getattr(self.user, name)
            method.argtypes = [wt.HWND]
            method.restype = wt.BOOL
        self._windows: dict[str, tuple] = {}

    def available(self) -> bool:
        desktop = self.user.OpenInputDesktop(0, False, 0x0001)
        if not desktop:
            return False
        self.user.CloseDesktop(desktop)
        return True

    def _identity(self, hwnd):
        if not hwnd or not self.user.IsWindowVisible(hwnd):
            return None
        pid = wt.DWORD()
        if not self.user.GetWindowThreadProcessId(hwnd, c.byref(pid)) or not pid.value:
            return None
        try:
            p = psutil.Process(pid.value)
            return hwnd, p.pid, p.create_time(), p.name().lower()
        except psutil.Error:
            return None

    def _remember(self, identity) -> dict:
        for key, value in self._windows.items():
            if identity == value:
                return {"window_id": key, "app_id": identity[-1]}
        if len(self._windows) >= 1024:
            self._windows = {key: value for key, value in self._windows.items() if self.user.IsWindow(value[0])}
        if len(self._windows) >= 1024:
            raise ToolError("window_session_limit")
        key = secrets.token_hex(12)
        self._windows[key] = identity
        return {"window_id": key, "app_id": identity[-1]}

    def list(self, limit: int):
        windows = []

        @self.callback
        def collect(hwnd, _):
            identity = self._identity(hwnd)
            if identity:
                windows.append(identity)
            return len(windows) <= limit

        self.user.EnumWindows(collect, 0)
        return {"windows": [self._remember(item) for item in windows[:limit]], "truncated": len(windows) > limit}

    def active(self):
        current = self._identity(self.user.GetForegroundWindow())
        if not current:
            raise ToolError("foreground_window_unavailable", "not_available")
        return self._remember(current)

    def focus(self, window_id: str):
        identity = self._windows.get(window_id)
        if not identity or self._identity(identity[0]) != identity:
            raise ToolError("window_id_expired")
        hwnd = identity[0]
        if self.user.GetForegroundWindow() != hwnd:
            if not self.user.SetForegroundWindow(hwnd):
                raise ToolError("focus_not_granted")
        if self.user.GetForegroundWindow() != hwnd or self._identity(hwnd) != identity:
            raise ToolError("focus_not_observed")
        return {"window_id": window_id, "focused": True}


class _Luid(c.Structure):
    _fields_ = [("low", wt.DWORD), ("high", wt.LONG)]


class _Privilege(c.Structure):
    _fields_ = [("luid", _Luid), ("attributes", wt.DWORD)]


class _PrivilegeSet(c.Structure):
    _fields_ = [("count", wt.DWORD), ("control", wt.DWORD), ("privileges", _Privilege * 1)]


class WindowsPower:
    """Check already-enabled authority. Never request privilege changes."""

    @staticmethod
    def available() -> bool:
        advapi = c.WinDLL("advapi32", use_last_error=True)
        kernel = c.WinDLL("kernel32", use_last_error=True)
        kernel.GetCurrentProcess.restype = wt.HANDLE
        kernel.CloseHandle.argtypes = [wt.HANDLE]
        advapi.OpenProcessToken.argtypes = [wt.HANDLE, wt.DWORD, c.POINTER(wt.HANDLE)]
        advapi.OpenProcessToken.restype = wt.BOOL
        advapi.LookupPrivilegeValueW.argtypes = [wt.LPCWSTR, wt.LPCWSTR, c.POINTER(_Luid)]
        advapi.LookupPrivilegeValueW.restype = wt.BOOL
        advapi.PrivilegeCheck.argtypes = [wt.HANDLE, c.POINTER(_PrivilegeSet), c.POINTER(wt.BOOL)]
        advapi.PrivilegeCheck.restype = wt.BOOL
        token, enabled = wt.HANDLE(), wt.BOOL()
        if not advapi.OpenProcessToken(kernel.GetCurrentProcess(), 8, c.byref(token)):
            return False
        try:
            required = _PrivilegeSet(1, 1)
            if not advapi.LookupPrivilegeValueW(None, "SeShutdownPrivilege", c.byref(required.privileges[0].luid)):
                return False
            required.privileges[0].attributes = 2
            return bool(advapi.PrivilegeCheck(token, c.byref(required), c.byref(enabled)) and enabled.value)
        finally:
            kernel.CloseHandle(token)

    def request(self, restart: bool):
        if not self.available():
            raise ToolError("shutdown_privilege_not_enabled")
        operation = c.WinDLL("user32", use_last_error=True).ExitWindowsEx
        operation.argtypes = [wt.UINT, wt.DWORD]
        operation.restype = wt.BOOL
        if not operation(2 if restart else 1, 0x80000000):
            raise ToolError("windows_rejected_power_request")
        return "accepted", "power_request_sent", {}


class WindowsBackend:
    platform = "Windows"

    def __init__(self, roots=None, repos=None, *, power_enabled=False, audio=None, power=None, grants_current=None):
        self.roots = roots or {}
        self.repos = repos or {}
        self.power_enabled = power_enabled
        self.grants_current = grants_current
        self.files = WindowsFiles()
        self.git = GitReader(self.files)
        self.desktop = WindowsDesktop()
        self.audio = audio or OutputAudio()
        self.power = power or WindowsPower()

    def check_grant(self, kind: str, args: dict):
        if kind != "local_session" and self.grants_current and not self.grants_current():
            raise ToolError("grant_store_changed_reopen_session")
        if kind == "power_request" and not self.power_enabled:
            raise ToolError("power_grant_missing")
        if kind == "git_read" and args["repo_id"] not in self.repos:
            raise ToolError("repository_not_granted")
        if kind.startswith("file_"):
            grant = self.roots.get(args["root_id"])
            if grant is None or kind == "file_write" and not grant.write:
                raise ToolError("file_root_not_granted")
            if kind == "file_copy":
                destination = self.roots.get(args["destination_root_id"])
                if destination is None or not destination.write:
                    raise ToolError("destination_root_not_granted")

    def availability(self, spec):
        if spec.grant.startswith("file_") and not self.roots:
            return "not_available", "no_file_root_granted"
        if spec.grant == "git_read" and not self.repos:
            return "not_available", "no_repository_granted"
        if spec.grant == "power_request" and not self.power_enabled:
            return "not_available", "power_grant_missing"
        if spec.grant in {"file_write", "file_copy"} and not any(root.write for root in self.roots.values()):
            return "not_available", "no_writable_root_granted"
        if spec.grant == "power_request" and not self.power.available():
            return "not_available", "privilege_not_enabled"
        area = spec.tool_id.split(".", 1)[0]
        try:
            if area == "apps" and not self._apps():
                return "not_available", "application_inventory_unavailable"
            if area == "windows" and not self.desktop.available():
                return "not_available", "interactive_desktop_unavailable"
            if area == "git":
                trusted_git()
            if area == "audio":
                with self.audio.endpoint():
                    pass
        except ToolError as exc:
            return "not_available", exc.code
        except OSError:
            return "not_available", f"{area}_backend_unavailable"
        return "supported", "windows_adapter"

    @staticmethod
    def _apps():
        system_directory = c.WinDLL("kernel32", use_last_error=True).GetSystemDirectoryW
        system_directory.argtypes = [wt.LPWSTR, wt.UINT]
        system_directory.restype = wt.UINT
        buffer = c.create_unicode_buffer(32768)
        size = system_directory(buffer, len(buffer))
        if not 0 < size < len(buffer):
            return {}
        base = Path(buffer.value)
        choices = {"character_map": ("Mapa de caracteres", "charmap.exe"),
                   "notepad": ("Bloc de notas", "notepad.exe"), "calculator": ("Calculadora", "calc.exe")}
        return {key: (label, base / executable) for key, (label, executable) in choices.items()
                if (base / executable).is_file()}

    def perform(self, tool, args, timeout_ms):
        area, operation = tool.split(".", 1)
        if area == "apps":
            return self._application(operation, args, timeout_ms)
        if area == "system":
            return "succeeded", "system_measured", system_info(args)
        if area == "files":
            return self._file(operation, args)
        if area == "git":
            return self.git.query(self.repos[args["repo_id"]].path, tool, args, timeout_ms)
        if area == "audio":
            return self.audio.perform(tool, args)
        if area == "windows":
            return self._window(operation, args)
        if tool == "power.probe":
            privilege = self.power.available()
            available = self.power_enabled and privilege
            reason = "enabled" if available else "power_grant_missing" if not self.power_enabled else "privilege_not_enabled"
            return "succeeded", "power_probe_read", {"available": available, "reason": reason, "os_privilege_enabled": privilege}
        if tool in {"power.request_shutdown", "power.request_restart"}:
            self.check_grant("power_request", args)
            return self.power.request(operation == "request_restart")
        raise ToolError("unknown_tool")

    def _application(self, operation, args, timeout_ms):
        inventory = self._apps()
        if operation == "list":
            query = args["query"].casefold()
            items = [{"app_id": key, "name": label, "source": "windows_system32", "available": True}
                     for key, (label, _) in inventory.items() if query in f"{key} {label.casefold()}"]
            return "succeeded", "application_inventory_read", {"items": items}
        app_id = args["app_id"]
        if app_id not in inventory:
            raise ToolError("app_id_not_in_inventory")
        target = inventory[app_id][1]
        process = subprocess.Popen([str(target)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                   stderr=subprocess.DEVNULL, shell=False)
        end = time.monotonic() + min(timeout_ms, 700) / 1000
        while time.monotonic() < end and process.poll() is None:
            try:
                if Path(psutil.Process(process.pid).exe()).resolve() == target.resolve():
                    return "succeeded", "application_process_observed", {"app_id": app_id, "observed": True}
            except (psutil.Error, OSError):
                pass
            time.sleep(0.04)
        return "accepted", "application_dispatched", {"app_id": app_id, "observed": False}

    def _file(self, operation, args):
        root_id, relative = args["root_id"], args["relative_path"]
        root = self.roots[root_id].path
        if operation == "list":
            details = self.files.list(root, relative, args["limit"])
        elif operation == "read":
            details = self.files.read(root, relative)
        elif operation == "create":
            details = self.files.create(root, relative, args["content"].encode("utf-8"))
        else:
            destination_id, destination = args["destination_root_id"], args["destination_relative_path"]
            details = self.files.copy(root, relative, self.roots[destination_id].path, destination)
            root_id, relative = destination_id, destination
        return "succeeded", "file_postcondition_verified", details | {"root_id": root_id, "relative_path": relative}

    def _window(self, operation, args):
        if operation == "list":
            data = self.desktop.list(args["limit"])
        elif operation == "active":
            data = self.desktop.active()
        else:
            data = self.desktop.focus(args["window_id"])
        return "succeeded", "window_observed", data


class UnsupportedBackend:
    def __init__(self, platform: str):
        self.platform = platform

    def check_grant(self, kind, args):
        raise ToolError("platform_backend_unavailable", "unsupported")


def system_info(args):
    def cpu():
        return {"percent": psutil.cpu_percent(interval=.15), "sample_interval_ms": 150, "logical_count": psutil.cpu_count()}

    def memory():
        stat = psutil.virtual_memory()
        return {"total_bytes": stat.total, "available_bytes": stat.available}

    def disk():
        if not args["max_items"]:
            return []
        stat = psutil.disk_usage(os.environ["SystemDrive"] + "\\")
        return [{"volume": "system", "total_bytes": stat.total, "free_bytes": stat.free}]

    import platform

    operations = {
        "cpu": cpu, "memory": memory, "disk": disk,
        "os": lambda: {"name": platform.system(), "release": platform.release(), "version": platform.version()},
        "process_summary": lambda: {"count": len(psutil.pids())},
    }
    data, unavailable = {}, []
    for name in args["sections"]:
        try:
            data[name] = operations[name]()
        except (OSError, psutil.Error, KeyError):
            unavailable.append(name)
    return {"sections": data, "unavailable": unavailable}
