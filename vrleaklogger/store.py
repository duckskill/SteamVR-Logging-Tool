"""SQLite session store. One file per logging session; committed every tick so a crash loses nothing."""

import json
import math
import sqlite3
import threading

# Per-process-name metrics (summed over all instances of that exe name).
PROC_METRICS = [
    "n",              # number of instances
    "cpu",            # % of whole machine
    "private",        # private bytes / commit (primary leak metric)
    "wset",           # working set
    "paged_pool", "nonpaged_pool",
    "handles", "threads", "gdi", "user",
    "io_read", "io_write",          # bytes/s (all I/O, not only disk)
    "gpu_ded", "gpu_shared",        # bytes
    "gpu_util",                     # %
]

SYS_METRICS = [
    "cpu", "ram_used", "ram_avail", "commit", "commit_limit",
    "pool_paged", "pool_nonpaged", "sys_cache",
    "handles", "threads", "processes", "pagefile_pct",
    "disk_read", "disk_write", "disk_free",
    "net_sent", "net_recv",
    "gpu_ded", "gpu_shared", "gpu_util",
    "vrc_players",
]

_FLOAT_METRICS = {"cpu", "gpu_util", "pagefile_pct"}


class Store:
    def __init__(self, path):
        self.path = str(path)
        self._local = threading.local()
        self._name_ids = {}
        con = self._con()
        con.executescript(
            "PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL;"
            "CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT);"
            "CREATE TABLE IF NOT EXISTS names(id INTEGER PRIMARY KEY, name TEXT UNIQUE, grp TEXT);"
            "CREATE TABLE IF NOT EXISTS events(t REAL, kind TEXT, label TEXT, detail TEXT);"
            "CREATE TABLE IF NOT EXISTS sys_samples(t REAL PRIMARY KEY, %s);"
            "CREATE TABLE IF NOT EXISTS proc_samples(t REAL, name_id INTEGER, %s);"
            "CREATE INDEX IF NOT EXISTS proc_t ON proc_samples(t);"
            % (", ".join('"%s"' % m for m in SYS_METRICS),
               ", ".join('"%s"' % m for m in PROC_METRICS))
        )
        con.commit()
        for i, name in con.execute("SELECT id, name FROM names"):
            self._name_ids[name] = i

    def _con(self):
        con = getattr(self._local, "con", None)
        if con is None:
            con = sqlite3.connect(self.path, timeout=30)
            self._local.con = con
        return con

    # ---- writing -------------------------------------------------------------------------

    def set_meta(self, key, value):
        con = self._con()
        con.execute("INSERT OR REPLACE INTO meta VALUES(?, ?)", (key, json.dumps(value)))
        con.commit()

    def get_meta(self):
        return {k: json.loads(v) for k, v in self._con().execute("SELECT key, value FROM meta")}

    def add_event(self, t, kind, label, detail=""):
        con = self._con()
        con.execute("INSERT INTO events VALUES(?,?,?,?)", (t, kind, label, detail))
        con.commit()

    def add_tick(self, t, sys_metrics, procs, commit=True):
        """procs: {name: (group, {metric: value})}."""
        con = self._con()
        con.execute(
            "INSERT OR REPLACE INTO sys_samples VALUES(?%s)" % (",?" * len(SYS_METRICS)),
            [t] + [sys_metrics.get(m) for m in SYS_METRICS],
        )
        rows = []
        for name, (grp, metrics) in procs.items():
            nid = self._name_ids.get(name)
            if nid is None:
                nid = con.execute("INSERT INTO names(name, grp) VALUES(?,?)", (name, grp)).lastrowid
                self._name_ids[name] = nid
            rows.append([t, nid] + [metrics.get(m) for m in PROC_METRICS])
        con.executemany(
            "INSERT INTO proc_samples VALUES(?,?%s)" % (",?" * len(PROC_METRICS)), rows
        )
        if commit:
            con.commit()

    def commit(self):
        self._con().commit()

    # ---- reading -------------------------------------------------------------------------

    def tick_count(self):
        return self._con().execute("SELECT COUNT(*) FROM sys_samples").fetchone()[0]

    def export(self, since=None, max_points=None):
        """Columnar dump aligned to one time axis:
        {meta, t:[...], sys:{metric:[...]}, procs:{name:{grp, m:{metric:[...]}}}, events:[...]}.
        `since` returns only ticks after that time (raw). `max_points` averages ticks into
        buckets so long sessions stay a manageable size."""
        con = self._con()
        where, args = ("WHERE t > ?", (since,)) if since is not None else ("", ())
        sys_rows = con.execute("SELECT * FROM sys_samples %s ORDER BY t" % where, args).fetchall()
        n = len(sys_rows)
        bucket = 1
        if max_points and n > max_points:
            bucket = math.ceil(n / max_points)
        nb = math.ceil(n / bucket) if n else 0
        index = {row[0]: i // bucket for i, row in enumerate(sys_rows)}

        def new_acc():
            return [0.0] * nb, [0] * nb

        def add(acc, b, v):
            if v is not None:
                acc[0][b] += v
                acc[1][b] += 1

        def finish(acc, metric):
            out, any_value = [], False
            for s, c in zip(*acc):
                if c:
                    v = s / c
                    out.append(round(v, 2) if metric in _FLOAT_METRICS else int(round(v)))
                    any_value = True
                else:
                    out.append(None)
            return out if any_value else None

        t_acc = new_acc()
        sys_acc = {m: new_acc() for m in SYS_METRICS}
        for i, row in enumerate(sys_rows):
            b = i // bucket
            add(t_acc, b, row[0])
            for m, v in zip(SYS_METRICS, row[1:]):
                add(sys_acc[m], b, v)

        names = {i: (name, grp) for i, name, grp in con.execute("SELECT id, name, grp FROM names")}
        proc_acc = {}
        for row in con.execute("SELECT * FROM proc_samples %s ORDER BY t" % where, args):
            b = index.get(row[0])
            if b is None:
                continue
            acc = proc_acc.get(row[1])
            if acc is None:
                acc = proc_acc[row[1]] = {m: new_acc() for m in PROC_METRICS}
            for m, v in zip(PROC_METRICS, row[2:]):
                add(acc[m], b, v)

        procs = {}
        for nid, acc in proc_acc.items():
            name, grp = names[nid]
            metrics = {}
            for m in PROC_METRICS:
                arr = finish(acc[m], m)
                if arr is not None:
                    metrics[m] = arr
            procs[name] = {"grp": grp, "m": metrics}

        sys_out = {}
        for m in SYS_METRICS:
            arr = finish(sys_acc[m], m)
            if arr is not None:
                sys_out[m] = arr

        events = [
            {"t": round(t, 1), "kind": kind, "label": label, "detail": detail}
            for t, kind, label, detail in con.execute(
                "SELECT t, kind, label, detail FROM events %s ORDER BY t" % where, args
            )
        ]
        return {
            "meta": self.get_meta(),
            "t": [round(s / c, 1) for s, c in zip(*t_acc)],
            "sys": sys_out,
            "procs": procs,
            "events": events,
        }
