"""Run deliberately on an interactive Windows desktop. Outputs only test evidence."""

from __future__ import annotations

import argparse
import ctypes as c
import json
import os
import subprocess
import time
from ctypes import wintypes as wt
from pathlib import Path
from unittest.mock import patch

from nucleo.platform_tools.registry import ToolRuntime
from nucleo.platform_tools.windows import WindowsBackend
from nucleo.platform_tools.windows_audio import _call, _check, _HRESULT, _PTR
from nucleo.tool_policy import ToolSession


def run(runtime, key, **args):
    return runtime.run(runtime.prepare(key, args, "local_text"))


def until(check, seconds=3):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if value := check():
            return value
        time.sleep(.04)
    return None


def configure(user):
    user.PostMessageW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
    user.PostMessageW.restype = wt.BOOL
    user.CreateWindowExW.argtypes = [
        wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD, c.c_int, c.c_int, c.c_int, c.c_int,
        wt.HWND, wt.HMENU, wt.HINSTANCE, wt.LPVOID,
    ]
    user.CreateWindowExW.restype = wt.HWND
    user.DestroyWindow.argtypes = [wt.HWND]
    user.DestroyWindow.restype = wt.BOOL


def select_fixture(user, hwnd):
    """Give the test process foreground eligibility through its own fixture."""
    user.SetWindowPos.argtypes = [wt.HWND, wt.HWND, c.c_int, c.c_int, c.c_int, c.c_int, wt.UINT]
    user.GetWindowRect.argtypes = [wt.HWND, c.POINTER(wt.RECT)]
    user.WindowFromPoint.argtypes = [wt.POINT]
    user.WindowFromPoint.restype = wt.HWND
    user.GetCursorPos.argtypes = [c.POINTER(wt.POINT)]
    user.SetCursorPos.argtypes = [c.c_int, c.c_int]
    user.mouse_event.argtypes = [wt.DWORD, wt.DWORD, wt.DWORD, wt.DWORD, c.c_void_p]
    user.PeekMessageW.argtypes = [c.POINTER(wt.MSG), wt.HWND, wt.UINT, wt.UINT, wt.UINT]
    user.DispatchMessageW.argtypes = [c.POINTER(wt.MSG)]
    rect, cursor = wt.RECT(), wt.POINT()
    if not user.GetWindowRect(hwnd, c.byref(rect)) or not user.GetCursorPos(c.byref(cursor)):
        return False
    flags = 0x0013  # Keep position and size, and do not activate as a side effect.
    if not user.SetWindowPos(hwnd, wt.HWND(-1), 0, 0, 0, 0, flags):
        return False
    try:
        point = wt.POINT(rect.left + 110, rect.top + 105)
        if user.WindowFromPoint(point) != hwnd:
            return False
        user.SetCursorPos(point.x, point.y)
        user.mouse_event(2, 0, 0, 0, None)
        user.mouse_event(4, 0, 0, 0, None)

        def foreground():
            message = wt.MSG()
            while user.PeekMessageW(c.byref(message), hwnd, 0, 0, 1):
                user.DispatchMessageW(c.byref(message))
            return user.GetForegroundWindow() == hwnd

        return bool(until(foreground))
    finally:
        user.SetCursorPos(cursor.x, cursor.y)
        user.SetWindowPos(hwnd, wt.HWND(-2), 0, 0, 0, 0, flags)


def launch(runtime):
    backend = runtime.backend
    user = backend.desktop.user
    started = []
    real_popen = subprocess.Popen

    def track(*args, **kwargs):
        process = real_popen(*args, **kwargs)
        started.append(process)
        return process

    if "character_map" not in backend._apps():
        return {"status": "not_available", "app": "character_map"}
    with patch("nucleo.platform_tools.windows.subprocess.Popen", track):
        report = run(runtime, "apps.open", app_id="character_map")
    if not started:
        return {"status": report.status, "app": "character_map", "visible_owned_window": False}
    process = started[0]

    def owned():
        windows = []

        @backend.desktop.callback
        def collect(hwnd, _):
            pid = wt.DWORD()
            user.GetWindowThreadProcessId(hwnd, c.byref(pid))
            if pid.value == process.pid and user.IsWindowVisible(hwnd):
                windows.append(hwnd)
            return True

        user.EnumWindows(collect, 0)
        return windows

    visible = until(owned, 8) or []
    try:
        return {"status": report.status, "app": "character_map", "visible_owned_window": bool(visible),
                "one_dispatched_process": len(started) == 1}
    finally:
        for hwnd in visible:
            user.PostMessageW(hwnd, 0x10, 0, 0)
        setattr(runtime, "_fixture_closed", bool(until(lambda: process.poll() is not None, 6)))


def windows(runtime):
    user = runtime.backend.desktop.user
    process = c.WinDLL("kernel32")
    process.GetModuleHandleW.argtypes = [wt.LPCWSTR]
    process.GetModuleHandleW.restype = wt.HMODULE
    handles = []
    try:
        for pos in (140, 540):
            hwnd = user.CreateWindowExW(
                0, "STATIC", "MI_JARVIS · ventana de prueba",
                0x10CF0100, pos, 180, 360, 220, None, None, process.GetModuleHandleW(None), None,
            )
            if hwnd:
                handles.append(hwnd)
        listed = run(runtime, "windows.list", limit=50)
        observed = {
            key: info[0] for key, info in runtime.backend.desktop._windows.items() if info[0] in handles
        }
        if len(observed) != 2:
            return {"status": "not_available", "fixture_windows_listed": len(observed)}
        if user.GetForegroundWindow() not in handles and not select_fixture(user, handles[0]):
            return {"status": "not_available", "fixture_windows_listed": len(observed),
                    "reason": "fixture_foreground_not_granted"}
        before = user.GetForegroundWindow()
        target = next(key for key, hwnd in observed.items() if hwnd != before)
        result = run(runtime, "windows.focus", window_id=target)
        active = run(runtime, "windows.active")
        return {"status": result.status, "fixture_windows_listed": len(observed),
                "foreground_changed": user.GetForegroundWindow() == observed[target] != before,
                "active_id_matches": active.data.get("window_id") == target}
    finally:
        for hwnd in handles:
            user.DestroyWindow(hwnd)


def audio(runtime):
    output = runtime.backend.audio
    with output.endpoint() as endpoint:
        scalar, muted = c.c_float(), wt.BOOL()
        _check(_call(endpoint, 9, _HRESULT, (c.POINTER(c.c_float),), c.byref(scalar)), "fixture_read_volume")
        _check(_call(endpoint, 15, _HRESULT, (c.POINTER(wt.BOOL),), c.byref(muted)), "fixture_read_mute")
        first = run(runtime, "audio.get")
        percentage = first.data["volume_percent"]
        desired = percentage - 1 if percentage >= 50 else percentage + 1
        results = {"get_status": first.status}
        try:
            volume = run(runtime, "audio.set_volume", volume_percent=desired)
            mute = run(runtime, "audio.set_mute", muted=not bool(muted.value))
            results.update(volume_status=volume.status, mute_status=mute.status,
                           volume_readback_matches=abs(volume.data.get("volume_percent", -999) - desired) <= 1,
                           mute_readback_matches=mute.data.get("muted") == (not bool(muted.value)))
        finally:
            _check(_call(endpoint, 7, _HRESULT, (c.c_float, _PTR), scalar.value, None), "fixture_restore_volume")
            _check(_call(endpoint, 14, _HRESULT, (wt.BOOL, _PTR), muted.value, None), "fixture_restore_mute")
            restored = output._read(endpoint)
            native = c.c_float()
            _check(_call(endpoint, 9, _HRESULT, (c.POINTER(c.c_float),), c.byref(native)), "fixture_read_restore")
            results["volume_restored"] = abs(native.value - scalar.value) < 0.0001
            results["mute_restored"] = restored["muted"] is bool(muted.value)
        return results


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--evidence", required=True, type=Path)
    parser.add_argument("--test-output-audio", action="store_true", help="Change one output point, toggle mute and restore.")
    args = parser.parse_args()
    if os.name != "nt":
        parser.error("El escenario requiere Windows nativo.")
    runtime = ToolRuntime(ToolSession("operator_fixture"), WindowsBackend())
    configure(runtime.backend.desktop.user)
    app = launch(runtime)
    app["closed_by_fixture"] = getattr(runtime, "_fixture_closed", False)
    window = windows(runtime)
    result = {"applications": app, "windows": window}
    if args.test_output_audio:
        result["audio"] = audio(runtime)
    probe = run(runtime, "power.probe")
    result["power_probe"] = {"status": probe.status, **probe.data, "physical_operation_executed": False}
    args.evidence.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
