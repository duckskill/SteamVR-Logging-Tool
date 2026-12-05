"""Incremental reader for a log file another program is writing."""

import os


class Tail:
    def __init__(self, path, from_start=False):
        self.path = path
        self._pos = 0
        self._rest = b""
        if not from_start:
            try:
                self._pos = os.path.getsize(path)
            except OSError:
                pass

    def lines(self, max_bytes=8 << 20):
        """Yield complete new lines since the last call."""
        try:
            size = os.path.getsize(self.path)
            if size < self._pos:          # file was truncated / recreated
                self._pos, self._rest = 0, b""
            if size == self._pos:
                return
            with open(self.path, "rb") as f:
                f.seek(self._pos)
                data = f.read(max_bytes)
                self._pos = f.tell()
        except OSError:
            return
        parts = (self._rest + data).split(b"\n")
        self._rest = parts.pop()
        for raw in parts:
            yield raw.decode("utf-8", "replace").rstrip("\r")

    @property
    def pending(self):
        try:
            return os.path.getsize(self.path) > self._pos
        except OSError:
            return False
