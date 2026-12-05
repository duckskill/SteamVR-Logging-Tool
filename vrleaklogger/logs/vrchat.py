"""Follow VRChat's output_log_*.txt and turn it into timeline events.

Line layout (same assumptions as VRCX's LogWatcher):
    2025.01.31 21:03:44 Log        -  [Behaviour] Entering Room: Some World

Privacy: player names, user ids, instance ids and video URLs are never stored. Only the world
name, the instance type and a player count are kept.
"""

import glob
import os
import re
import time

from .tail import Tail

_LINE = re.compile(r"^(\d{4}\.\d\d\.\d\d \d\d:\d\d:\d\d) (\w+)\s+-\s+(.*)$")
_OOM = re.compile(r"out of memory|OutOfMemory|Could not allocate memory|device removed|"
                  r"DXGI_ERROR_DEVICE", re.I)


def default_dir():
    local = os.environ.get("LOCALAPPDATA")
    if not local:
        return None
    return os.path.join(os.path.dirname(local), "LocalLow", "VRChat", "VRChat")


def instance_type(location):
    """'wrld_x:123~private(usr_..)~region(eu)' -> 'invite'. Ids are discarded."""
    if "~private" in location:
        return "invite+" if "~canRequestInvite" in location else "invite"
    if "~friends" in location:
        return "friends"
    if "~hidden" in location:
        return "friends+"
    if "~group" in location:
        m = re.search(r"~groupAccessType\((\w+)\)", location)
        return "group " + m.group(1) if m else "group"
    return "public"


class VRChatLog:
    def __init__(self, directory=None):
        self.directory = directory or default_dir()
        self.path = None
        self.tail = None
        self.world = None
        self.players = None
        self._access = None
        self.stats = {"lines": 0, "unparsed": 0, "samples": []}
        self._last_scan = 0.0

    def _newest(self):
        if not self.directory:
            return None
        files = glob.glob(os.path.join(self.directory, "output_log_*.txt"))
        return max(files, key=os.path.getmtime) if files else None

    def _parse(self, line):
        """Returns (timestamp, kind, label, detail) or None. Updates world / player state."""
        m = _LINE.match(line)
        if not m:
            if line and not line[0].isspace():
                self.stats["unparsed"] += 1
                if len(self.stats["samples"]) < 5:
                    self.stats["samples"].append(line[:34])
            return None
        self.stats["lines"] += 1
        try:
            ts = time.mktime(time.strptime(m.group(1), "%Y.%m.%d %H:%M:%S"))
        except (ValueError, OverflowError):
            ts = time.time()
        msg = m.group(3)
        if msg.startswith("[Behaviour] Joining wrld_"):
            self._access = instance_type(msg)
            self.players = 0
        elif msg.startswith("[Behaviour] Entering Room: "):
            self.world = msg[len("[Behaviour] Entering Room: "):].strip()
            if self.players is None:
                self.players = 0
            return ts, "world", self.world, self._access or ""
        elif msg.startswith("[Behaviour] OnPlayerJoined "):
            self.players = (self.players or 0) + 1
        elif msg.startswith("[Behaviour] OnPlayerLeft ") :
            self.players = max(0, (self.players or 0) - 1)
        elif msg.startswith("[Behaviour] OnLeftRoom"):
            left, self.world, self.players = self.world, None, 0
            if left:
                return ts, "world_left", "Left " + left, ""
        elif msg.startswith("[Video Playback] Attempting to resolve URL"):
            return ts, "video", "Video player loading", ""
        elif msg.startswith("VRCApplication: OnApplicationQuit"):
            self.world, self.players = None, None
            return ts, "vrchat", "VRChat quit", ""
        elif _OOM.search(msg):
            return ts, "error", "VRChat: " + msg[:80], ""
        return None

    def poll(self, session_start=0.0, running=True):
        """Return new events. On first sight of a log file its history is replayed to learn the
        current world and player count, but only events after `session_start` are returned.
        Pass running=False while VRChat is not running: the newest log then belongs to an
        earlier session, so its world and player count are not carried over."""
        events = []
        now = time.time()
        if now - self._last_scan > 10 or self.tail is None:
            self._last_scan = now
            newest = self._newest()
            if newest and newest != self.path:
                self.path = newest
                self.tail = Tail(newest, from_start=True)
                self.world = self.players = self._access = None
        if self.tail is None:
            return events
        first = True
        while first or self.tail.pending:
            first = False
            for line in self.tail.lines():
                ev = self._parse(line)
                if ev and ev[0] >= session_start:
                    events.append(ev)
        if not running:
            self.world = self.players = None
        return events
