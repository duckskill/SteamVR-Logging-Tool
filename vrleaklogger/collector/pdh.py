"""Minimal ctypes wrapper around Windows PDH (performance counters).

Counters are added by their English names (PdhAddEnglishCounterW) so this works on non-English
Windows. A wildcard counter such as r"\\GPU Process Memory(*)\\Dedicated Usage" is read with
PdhGetFormattedCounterArrayW, which returns one value per live instance on every collect.
"""

import ctypes
import sys
from ctypes import wintypes

PDH_FMT_DOUBLE = 0x00000200
PDH_FMT_NOCAP100 = 0x00008000
PDH_MORE_DATA = 0x800007D2

available = sys.platform == "win32"


class _Value(ctypes.Union):
    _fields_ = [("longValue", ctypes.c_long), ("doubleValue", ctypes.c_double),
                ("largeValue", ctypes.c_longlong), ("ptr", ctypes.c_void_p)]


class _CounterValue(ctypes.Structure):
    _fields_ = [("CStatus", wintypes.DWORD), ("u", _Value)]


class _Item(ctypes.Structure):
    _fields_ = [("szName", wintypes.LPWSTR), ("FmtValue", _CounterValue)]


class Query:
    def __init__(self):
        if not available:
            raise OSError("PDH is only available on Windows")
        self._pdh = ctypes.WinDLL("pdh")
        p = self._pdh
        p.PdhOpenQueryW.argtypes = [wintypes.LPCWSTR, ctypes.c_void_p, ctypes.POINTER(wintypes.HANDLE)]
        p.PdhAddEnglishCounterW.argtypes = [wintypes.HANDLE, wintypes.LPCWSTR, ctypes.c_void_p,
                                            ctypes.POINTER(wintypes.HANDLE)]
        p.PdhCollectQueryData.argtypes = [wintypes.HANDLE]
        p.PdhGetFormattedCounterArrayW.argtypes = [
            wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD),
            ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
        p.PdhCloseQuery.argtypes = [wintypes.HANDLE]
        for fn in (p.PdhOpenQueryW, p.PdhAddEnglishCounterW, p.PdhCollectQueryData,
                   p.PdhGetFormattedCounterArrayW, p.PdhCloseQuery):
            fn.restype = wintypes.DWORD
        self._query = wintypes.HANDLE()
        status = p.PdhOpenQueryW(None, None, ctypes.byref(self._query))
        if status:
            raise OSError("PdhOpenQuery failed: 0x%08X" % status)
        self._counters = {}
        self.errors = {}

    def add(self, path):
        """Add a counter path (may contain a (*) wildcard). Returns True if it exists."""
        handle = wintypes.HANDLE()
        status = self._pdh.PdhAddEnglishCounterW(self._query, path, None, ctypes.byref(handle))
        if status:
            self.errors[path] = "0x%08X" % status
            return False
        self._counters[path] = handle
        return True

    def collect(self):
        return self._pdh.PdhCollectQueryData(self._query) == 0

    def read(self, path):
        """Return {instance_name: float} for a counter added with add(). Empty dict on error
        (rate counters legitimately fail on the first collect)."""
        handle = self._counters.get(path)
        if handle is None:
            return {}
        size, count = wintypes.DWORD(0), wintypes.DWORD(0)
        fmt = PDH_FMT_DOUBLE | PDH_FMT_NOCAP100
        status = self._pdh.PdhGetFormattedCounterArrayW(
            handle, fmt, ctypes.byref(size), ctypes.byref(count), None)
        if status != PDH_MORE_DATA or size.value == 0:
            return {}
        buf = ctypes.create_string_buffer(size.value)
        status = self._pdh.PdhGetFormattedCounterArrayW(
            handle, fmt, ctypes.byref(size), ctypes.byref(count), buf)
        if status:
            return {}
        items = ctypes.cast(buf, ctypes.POINTER(_Item))
        out = {}
        for i in range(count.value):
            item = items[i]
            if item.FmtValue.CStatus in (0, 1):  # PDH_CSTATUS_VALID_DATA / NEW_DATA
                # Several instances can share a name (e.g. two "chrome" processes); sum them.
                out[item.szName] = out.get(item.szName, 0.0) + item.FmtValue.u.doubleValue
        return out

    def close(self):
        if self._query:
            self._pdh.PdhCloseQuery(self._query)
            self._query = None
