"""Follow SteamVR's vrserver / vrcompositor / vrmonitor logs for errors and lifecycle events.

Lines look like one of:
    Wed Jun 28 2017 10:53:11.622295 - message
    22:28:26.229227 [Warning] - message
Events are stamped with the time they were read (logs are polled every tick), which avoids
guessing the date and time zone.
"""

import json
import os
import re
import sys

from .tail import Tail

FILES = ["vrserver.txt", "vrcompositor.txt", "vrmonitor.txt"]

_LINE = re.compile(r"^(?:\w{3} \w{3} \d\d \d{4} )?\d\d:\d\d:\d\d\.\d+\s+(?:\[(\w+)\]\s+)?-\s+(.*)$")

# (pattern, kind, label template). First match wins.
_PATTERNS = [
    (re.compile(r"detected possible leak"), "error", "SteamVR: possible resource leak reported"),
    (re.compile(r"out of (video )?memory|OutOfVideoMemory|E_OUTOFMEMORY|DXGI_ERROR", re.I),
     "error", "SteamVR: {msg}"),
    (re.compile(r"Unable to load driver (\S+)"), "error", "SteamVR: driver {1} failed to load"),
    (re.compile(r"Loaded server driver (\S+)"), "steamvr", "SteamVR: driver {1} loaded"),
    (re.compile(r"\[Status Alert\] (.*)"), "error", "SteamVR alert: {1}"),
    (re.compile(r"Refusing connect from"), "error", "SteamVR refused an app connection"),
    (re.compile(r"Connection inactive for"), "error", "SteamVR: headset link stalled"),
    (re.compile(r"Process (\S+) \(\d+\) disconnected"), "steamvr", "SteamVR: {1} disconnected"),
]


def log_dirs():
    """Candidate SteamVR log folders: openvrpaths.vrpath first, then the Steam install."""
    dirs = []
    local = os.environ.get("LOCALAPPDATA")
    if local:
        try:
            with open(os.path.join(local, "openvr", "openvrpaths.vrpath"), encoding="utf-8") as f:
                dirs += json.load(f).get("log", [])
        except (OSError, ValueError):
            pass
    if sys.platform == "win32":
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as key:
                dirs.append(os.path.join(winreg.QueryValueEx(key, "SteamPath")[0], "logs"))
        except OSError:
            pass
        dirs.append(r"C:\Program Files (x86)\Steam\logs")
    return [os.path.normpath(d) for d in dirs if d and os.path.isdir(d)]


def parse(line):
    """Returns (kind, label) for an interesting line, else None."""
    m = _LINE.match(line)
    if not m:
        return None
    level, msg = m.group(1), m.group(2)
    for pattern, kind, template in _PATTERNS:
        hit = pattern.search(msg)
        if hit:
            label = template.replace("{msg}", msg[:80])
            if "{1}" in label:
                label = label.replace("{1}", os.path.basename(hit.group(1).replace("\\", "/"))[:60])
            return kind, label
    if level == "Error":
        return "error", "SteamVR error: " + msg[:80]
    return None


class SteamVRLogs:
    def __init__(self, directory=None):
        dirs = [directory] if directory else log_dirs()
        self.directory = dirs[0] if dirs else None
        self.tails = {}
        self._recent = {}

    def poll(self, now):
        events = []
        if not self.directory:
            return events
        for name in FILES:
            path = os.path.join(self.directory, name)
            if name not in self.tails:
                if not os.path.exists(path):
                    continue
                self.tails[name] = Tail(path)
            for line in self.tails[name].lines():
                hit = parse(line)
                if not hit:
                    continue
                kind, label = hit
                # The same message can repeat every frame (often differing only in a path
                # at the end); keep one per five minutes.
                key = label[:48]
                if now - self._recent.get(key, -1e9) < 300:
                    continue
                self._recent[key] = now
                events.append((now, kind, label, name))
        return events[:20]
