"""System-wide totals: CPU, RAM, commit charge, kernel pools, disk, network."""

import ctypes
import os
import sys

import psutil


class _PerformanceInformation(ctypes.Structure):
    _fields_ = [
        ("cb", ctypes.c_uint32),
        ("CommitTotal", ctypes.c_size_t), ("CommitLimit", ctypes.c_size_t),
        ("CommitPeak", ctypes.c_size_t), ("PhysicalTotal", ctypes.c_size_t),
        ("PhysicalAvailable", ctypes.c_size_t), ("SystemCache", ctypes.c_size_t),
        ("KernelTotal", ctypes.c_size_t), ("KernelPaged", ctypes.c_size_t),
        ("KernelNonpaged", ctypes.c_size_t), ("PageSize", ctypes.c_size_t),
        ("HandleCount", ctypes.c_uint32), ("ProcessCount", ctypes.c_uint32),
        ("ThreadCount", ctypes.c_uint32),
    ]


def performance_info():
    """Commit charge, kernel pools and totals via GetPerformanceInfo. {} off Windows."""
    if sys.platform != "win32":
        return {}
    info = _PerformanceInformation()
    info.cb = ctypes.sizeof(info)
    if not ctypes.WinDLL("psapi").GetPerformanceInfo(ctypes.byref(info), info.cb):
        return {}
    page = info.PageSize
    return {
        "commit": info.CommitTotal * page,
        "commit_limit": info.CommitLimit * page,
        "pool_paged": info.KernelPaged * page,
        "pool_nonpaged": info.KernelNonpaged * page,
        "sys_cache": info.SystemCache * page,
        "handles": info.HandleCount,
        "threads": info.ThreadCount,
        "processes": info.ProcessCount,
    }


class SystemSampler:
    def __init__(self):
        self._disk = None
        self._net = None
        self._drive = os.environ.get("SystemDrive", "C:") + "\\" if sys.platform == "win32" else "/"
        psutil.cpu_percent(None)

    def sample(self, dt):
        out = {"cpu": psutil.cpu_percent(None)}
        vm = psutil.virtual_memory()
        out["ram_used"] = vm.total - vm.available
        out["ram_avail"] = vm.available
        out.update(performance_info())
        try:
            out["pagefile_pct"] = psutil.swap_memory().percent
        except Exception:
            pass
        try:
            out["disk_free"] = psutil.disk_usage(self._drive).free
        except Exception:
            pass
        try:
            disk = psutil.disk_io_counters()
            if disk and self._disk and dt > 0:
                out["disk_read"] = max(0, disk.read_bytes - self._disk.read_bytes) / dt
                out["disk_write"] = max(0, disk.write_bytes - self._disk.write_bytes) / dt
            self._disk = disk
        except Exception:
            pass
        try:
            net = psutil.net_io_counters()
            if net and self._net and dt > 0:
                out["net_sent"] = max(0, net.bytes_sent - self._net.bytes_sent) / dt
                out["net_recv"] = max(0, net.bytes_recv - self._net.bytes_recv) / dt
            self._net = net
        except Exception:
            pass
        return out
