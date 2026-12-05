"""Per-process sampling, aggregated by exe name.

Every field is read separately and failures become "no value": VRChat runs under Easy Anti-Cheat
and other processes belong to the system, so some reads are refused. The refusals are counted for
the diagnostics file rather than raised.
"""

import ctypes
import os
import sys

import psutil

from . import catalog

OTHER = "Everything else"
_ERRORS = (psutil.Error, OSError, AttributeError, NotImplementedError)
_SUMMED = ["cpu", "private", "wset", "paged_pool", "nonpaged_pool", "handles", "threads",
           "io_read", "io_write", "gpu_ded", "gpu_shared", "gpu_util"]


def _gui_resources(pid):
    """(gdi_objects, user_objects) for a pid, or (None, None)."""
    k32, u32 = ctypes.windll.kernel32, ctypes.windll.user32
    k32.OpenProcess.restype = ctypes.c_void_p
    handle = k32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return None, None
    try:
        h = ctypes.c_void_p(handle)
        return u32.GetGuiResources(h, 0), u32.GetGuiResources(h, 1)
    finally:
        k32.CloseHandle(ctypes.c_void_p(handle))


class ProcessSampler:
    def __init__(self, top_n=12, max_tracked=60):
        self.top_n = top_n
        self.max_tracked = max_tracked
        self.ncpu = psutil.cpu_count() or 1
        self.sticky = {}            # lower-case name -> group, once a process is worth tracking
        self.denied = {}            # "name.field" -> count, for diagnostics
        self._io = {}               # (pid, create_time) -> (read_bytes, write_bytes)
        self._pids = None           # catalog name -> set of pids on the previous tick
        self._self_name = psutil.Process(os.getpid()).name()
        self.memory_fields = ()

    def _deny(self, name, field):
        key = "%s.%s" % (name, field)
        self.denied[key] = self.denied.get(key, 0) + 1

    def _read(self, proc, gpu, dt):
        """Read one process. Returns (name, key, metrics) or None if it vanished."""
        try:
            name = proc.name()
            key = (proc.pid, proc.create_time())
        except _ERRORS:
            return None
        m = {}
        try:
            mi = proc.memory_info()
            self.memory_fields = mi._fields
            # Windows: `private` is private bytes (commit). Elsewhere fall back to RSS so the
            # tool can still be exercised during development.
            m["private"] = getattr(mi, "private", None) or mi.rss
            m["wset"] = getattr(mi, "wset", None) or mi.rss
            m["paged_pool"] = getattr(mi, "paged_pool", None)
            m["nonpaged_pool"] = getattr(mi, "nonpaged_pool", None)
        except _ERRORS:
            self._deny(name, "memory")
        try:
            m["cpu"] = proc.cpu_percent(None) / self.ncpu
        except _ERRORS:
            self._deny(name, "cpu")
        try:
            m["handles"] = proc.num_handles() if hasattr(proc, "num_handles") else proc.num_fds()
        except _ERRORS:
            self._deny(name, "handles")
        try:
            m["threads"] = proc.num_threads()
        except _ERRORS:
            self._deny(name, "threads")
        try:
            io = proc.io_counters()
            prev = self._io.get(key)
            if prev and dt > 0:
                m["io_read"] = max(0, io.read_bytes - prev[0]) / dt
                m["io_write"] = max(0, io.write_bytes - prev[1]) / dt
            self._io[key] = (io.read_bytes, io.write_bytes)
        except _ERRORS:
            self._deny(name, "io")
        m.update(gpu.get(proc.pid, {}))
        return name, key, m

    def sample(self, dt, gpu=None):
        """Returns ({name: (group, metrics)}, [(kind, label, detail)] process start/exit events)."""
        gpu = gpu or {}
        by_name, pids_by_name, live = {}, {}, set()
        for proc in psutil.process_iter():
            if proc.pid == 0:
                continue
            try:
                with proc.oneshot():
                    got = self._read(proc, gpu, dt)
            except _ERRORS:
                got = None
            if got is None:
                continue
            name, key, m = got
            live.add(key)
            agg = by_name.setdefault(name, {"n": 0})
            agg["n"] += 1
            for field in _SUMMED:
                v = m.get(field)
                if v is not None:
                    agg[field] = agg.get(field, 0) + v
            pids_by_name.setdefault(name, set()).add(proc.pid)
        for key in [k for k in self._io if k not in live]:
            del self._io[key]

        # Decide what gets its own row: catalog processes always, plus the biggest others.
        def rank(field, count):
            rest = [(agg.get(field) or 0, name) for name, agg in by_name.items()
                    if not catalog.group_of(name)]
            return [name for v, name in sorted(rest, reverse=True)[:count] if v > 0]

        # Once tracked a process stays tracked, so its history has no holes.
        for name in rank("private", self.top_n) + rank("gpu_ded", 4) + rank("cpu", 3):
            if name.lower() not in self.sticky and len(self.sticky) < self.max_tracked:
                self.sticky[name.lower()] = "Other apps"

        out, other = {}, {"n": 0}
        for name, agg in by_name.items():
            grp = catalog.group_of(name)
            if grp is None and name == self._self_name:
                grp = "This logger"
            if grp is None:
                grp = self.sticky.get(name.lower())
            if grp is None:
                other["n"] += agg["n"]
                for field in _SUMMED:
                    if field in agg:
                        other[field] = other.get(field, 0) + agg[field]
                continue
            if sys.platform == "win32":
                gdi = user = None
                for pid in pids_by_name[name]:
                    try:
                        g, u = _gui_resources(pid)
                    except Exception:
                        g = u = None
                    if g is not None:
                        gdi, user = (gdi or 0) + g, (user or 0) + u
                agg["gdi"], agg["user"] = gdi, user
            out[name] = (grp, agg)
        if other["n"]:
            out[OTHER] = ("Other apps", other)

        events = []
        current = {n: p for n, p in pids_by_name.items()
                   if catalog.group_of(n) and n.lower() not in catalog.NOISY}
        if self._pids is not None:
            for name, pids in current.items():
                before = self._pids.get(name)
                if not before:
                    events.append(("proc", "%s started" % name, ""))
                elif before.isdisjoint(pids):
                    events.append(("proc", "%s restarted" % name, ""))
            for name in self._pids:
                if name not in current:
                    events.append(("proc", "%s exited" % name, ""))
        self._pids = current
        return out, events
