"""Core Audio output controls using the existing Windows COM API."""

from __future__ import annotations

import ctypes as c
from contextlib import contextmanager
from ctypes import wintypes
from uuid import UUID

from .registry import ToolError

_GUID = c.c_ubyte * 16
_PTR = c.c_void_p
_HRESULT = c.c_long


def _guid(value: str):
    return _GUID.from_buffer_copy(UUID(value).bytes_le)


def _call(obj, index, result, types, *args):
    table = c.cast(obj, c.POINTER(c.POINTER(_PTR))).contents
    return c.WINFUNCTYPE(result, _PTR, *types)(table[index])(obj, *args)


def _check(result, code, status="failed"):
    if result < 0:
        raise ToolError(code, status)


def _release(obj):
    if obj:
        _call(obj, 2, wintypes.ULONG, ())


class OutputAudio:
    @contextmanager
    def endpoint(self):
        ole = c.WinDLL("ole32")
        ole.CoInitializeEx.argtypes = [_PTR, wintypes.DWORD]
        ole.CoInitializeEx.restype = _HRESULT
        ole.CoCreateInstance.argtypes = [c.POINTER(_GUID), _PTR, wintypes.DWORD, c.POINTER(_GUID), c.POINTER(_PTR)]
        ole.CoCreateInstance.restype = _HRESULT
        init = ole.CoInitializeEx(None, 0)
        if init != -2147417850:  # Thread already initialized with a different COM apartment.
            _check(init, "core_audio_com_failed", "not_available")
        enumerator, device, volume = _PTR(), _PTR(), _PTR()
        try:
            clsid = _guid("BCDE0395-E52F-467C-8E3D-C4579291692E")
            iid = _guid("A95664D2-9614-4F35-A746-DE8DB63617E6")
            _check(ole.CoCreateInstance(c.byref(clsid), None, 1, c.byref(iid), c.byref(enumerator)),
                   "core_audio_unavailable", "not_available")
            _check(_call(enumerator, 4, _HRESULT, (c.c_int, c.c_int, c.POINTER(_PTR)), 0, 1, c.byref(device)),
                   "output_endpoint_unavailable", "not_available")
            iid = _guid("5CDF2C82-841E-4546-9722-0CF74078229A")
            _check(_call(device, 3, _HRESULT, (c.POINTER(_GUID), wintypes.DWORD, _PTR, c.POINTER(_PTR)),
                         c.byref(iid), 1, None, c.byref(volume)), "output_volume_unavailable", "not_available")
            yield volume
        finally:
            for obj in (volume, device, enumerator):
                _release(obj)
            if init >= 0:
                ole.CoUninitialize()

    @staticmethod
    def _read(volume):
        scalar, muted = c.c_float(), wintypes.BOOL()
        _check(_call(volume, 9, _HRESULT, (c.POINTER(c.c_float),), c.byref(scalar)), "volume_read_failed")
        _check(_call(volume, 15, _HRESULT, (c.POINTER(wintypes.BOOL),), c.byref(muted)), "mute_read_failed")
        return {"output_device_id": "default_output", "volume_percent": round(scalar.value * 100), "muted": bool(muted.value)}

    def perform(self, tool, args):
        with self.endpoint() as volume:
            if tool == "audio.set_volume":
                scalar = args["volume_percent"] / 100
                _check(_call(volume, 7, _HRESULT, (c.c_float, _PTR), scalar, None), "volume_write_failed")
            elif tool == "audio.set_mute":
                _check(_call(volume, 14, _HRESULT, (wintypes.BOOL, _PTR), args["muted"], None), "mute_write_failed")
            result = self._read(volume)
        if tool == "audio.set_volume" and abs(result["volume_percent"] - args["volume_percent"]) > 1:
            return "failed", "volume_not_observed", result
        if tool == "audio.set_mute" and result["muted"] != args["muted"]:
            return "failed", "mute_not_observed", result
        return "succeeded", "output_readback_verified", result
