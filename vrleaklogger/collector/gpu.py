"""Per-process and adapter GPU usage from the Windows "GPU *" performance counters.

These are the same numbers Task Manager shows and work for NVIDIA, AMD and Intel. (NVML cannot
report per-process memory on Windows, so it is not used.)

Instance names look like:
  GPU Process Memory : pid_1234_luid_0x00000000_0x0000C3A1_phys_0
  GPU Engine         : pid_1234_luid_0x00000000_0x0000C3A1_phys_0_eng_0_engtype_3D
  GPU Adapter Memory : luid_0x00000000_0x0000C3A1_phys_0
"""

import re
import sys

from . import pdh

P_DED = r"\GPU Process Memory(*)\Dedicated Usage"
P_SHARED = r"\GPU Process Memory(*)\Shared Usage"
P_UTIL = r"\GPU Engine(*)\Utilization Percentage"
A_DED = r"\GPU Adapter Memory(*)\Dedicated Usage"
A_SHARED = r"\GPU Adapter Memory(*)\Shared Usage"

_PID = re.compile(r"pid_(\d+)_")
_ENGINE = re.compile(r"pid_(\d+)_(luid_\w+?_phys_\d+_eng_\d+)_engtype_(\w+)")


def parse_process_memory(values):
    """{instance: bytes} -> {pid: bytes}, summed over adapters."""
    out = {}
    for name, v in values.items():
        m = _PID.search(name)
        if m:
            pid = int(m.group(1))
            out[pid] = out.get(pid, 0.0) + v
    return out


def parse_engine_util(values):
    """{instance: percent} -> ({pid: percent}, system_percent).

    Like Task Manager: a process' figure is its busiest engine type; the system figure is the
    busiest single engine summed over all processes."""
    per_pid_type, per_engine = {}, {}
    for name, v in values.items():
        m = _ENGINE.search(name)
        if not m:
            continue
        pid, engine, engtype = int(m.group(1)), m.group(2), m.group(3)
        per_pid_type[(pid, engtype)] = per_pid_type.get((pid, engtype), 0.0) + v
        per_engine[engine] = per_engine.get(engine, 0.0) + v
    per_pid = {}
    for (pid, _), v in per_pid_type.items():
        per_pid[pid] = max(per_pid.get(pid, 0.0), v)
    return per_pid, (min(100.0, max(per_engine.values())) if per_engine else None)


class GpuCounters:
    def __init__(self):
        self.query = None
        self.status = "not available on this OS"
        self.found = {}
        if not pdh.available:
            return
        try:
            self.query = pdh.Query()
            for path in (P_DED, P_SHARED, P_UTIL, A_DED, A_SHARED):
                self.found[path] = self.query.add(path)
            if not any(self.found.values()):
                self.status = "no GPU performance counters on this system: %s" % self.query.errors
                self.query.close()
                self.query = None
            else:
                self.query.collect()
                self.status = "ok"
        except Exception as e:  # never let GPU probing stop the logger
            self.status = "failed: %r" % e
            self.query = None

    def sample(self):
        """Returns ({pid: {gpu_ded, gpu_shared, gpu_util}}, {gpu_ded, gpu_shared, gpu_util})."""
        per_pid, system = {}, {}
        q = self.query
        if q is None:
            return per_pid, system
        try:
            if not q.collect():
                return per_pid, system
            for key, path in (("gpu_ded", P_DED), ("gpu_shared", P_SHARED)):
                for pid, v in parse_process_memory(q.read(path)).items():
                    per_pid.setdefault(pid, {})[key] = v
            util, sys_util = parse_engine_util(q.read(P_UTIL))
            for pid, v in util.items():
                per_pid.setdefault(pid, {})["gpu_util"] = v
            if sys_util is not None:
                system["gpu_util"] = sys_util
            for key, path in (("gpu_ded", A_DED), ("gpu_shared", A_SHARED)):
                values = q.read(path)
                if values:
                    system[key] = sum(values.values())
        except Exception as e:
            self.status = "read failed: %r" % e
        return per_pid, system


def adapters():
    """[(name, vram_bytes)] from the display-adapter registry keys (Windows only)."""
    if sys.platform != "win32":
        return []
    import winreg
    out = []
    base = r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}"
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, base) as root:
            for i in range(32):
                try:
                    sub = winreg.EnumKey(root, i)
                except OSError:
                    break
                try:
                    with winreg.OpenKey(root, sub) as key:
                        name = winreg.QueryValueEx(key, "DriverDesc")[0]
                        try:
                            vram = int(winreg.QueryValueEx(key, "HardwareInformation.qwMemorySize")[0])
                        except (OSError, ValueError, TypeError):
                            vram = None
                        out.append((name, vram))
                except OSError:
                    continue
    except OSError:
        pass
    return out
