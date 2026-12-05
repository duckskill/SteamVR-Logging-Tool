"""Synthetic session with known problems planted in it. Used by the tests and for working on the
dashboard without a VR rig. Everything here is made up; the report labels it as demo data."""

import math
import random

from .collector.processes import OTHER

MB = 1024 * 1024
GB = 1024 * MB


def generate(store, hours=3.0, interval=5.0, end=None, seed=7):
    import time
    rnd = random.Random(seed)
    n = int(hours * 3600 / interval)
    t0 = (end or time.time()) - n * interval
    store.set_meta("info", {
        "demo": True, "host": "DEMO-PC", "os": "Windows 11 (simulated)",
        "cpu": "8-core CPU (simulated)", "ram_total": 32 * GB, "interval": interval,
        "gpus": [["Simulated GPU 12GB", 12 * GB]], "vram_total": 12 * GB, "started": t0,
        "version": "demo",
    })
    worlds = ["The Black Cat", "Midnight Rooftop", "Movie & Chill", "Udon Bird Sanctuary",
              "Japan Shrine", "Just B Club"]
    world_every = n // len(worlds)
    world_base = [900, 2600, 1500, 3200, 1100, 2200]      # MB of world + avatar content
    players = 0
    for i in range(n):
        t = t0 + i * interval
        h = i * interval / 3600.0
        w = min(i // world_every, len(worlds) - 1)
        since_join = (i - w * world_every) * interval
        if i % world_every == 0 and i // world_every < len(worlds):
            store.add_event(t, "world", worlds[w], rnd.choice(["public", "friends+", "group public"]))
            players = rnd.randint(4, 12)
        if i == 2:
            for name in ("vrserver.exe", "vrcompositor.exe", "VRChat.exe"):
                store.add_event(t, "proc", "%s started" % name, "")
        if i == int(n * 0.62):
            store.add_event(t, "error", "SteamVR: headset link stalled", "vrserver.txt")
        if rnd.random() < 0.01:
            players = max(1, players + rnd.choice([-2, -1, 1, 2, 3]))
        load = 1 - math.exp(-since_join / 90.0)           # content streams in after joining
        noise = lambda s: rnd.gauss(0, s)

        procs = {}

        def add(name, grp, **m):
            procs[name] = (grp, m)

        # VRChat: private memory follows the world (returns to baseline: NOT a leak),
        # but its GPU memory climbs ~450 MB/h no matter the world (a leak, like the long-session
        # VRAM reports on VRChat's feedback board).
        vrc_priv = (3200 + world_base[w] * load + players * 45 + noise(40)) * MB
        vrc_gpu = (2100 + world_base[w] * 0.25 * load + 450 * h + noise(25)) * MB
        add("VRChat.exe", "VRChat", n=1, cpu=14 + noise(2), private=vrc_priv,
            wset=vrc_priv * 0.82, handles=2400 + noise(30), threads=148 + rnd.randint(-3, 3),
            gdi=42, user=18, io_read=max(0, 2e6 * (1 - load) + noise(1e5)), io_write=4e4,
            gpu_ded=vrc_gpu, gpu_shared=310 * MB, gpu_util=62 + noise(6),
            paged_pool=1.2 * MB, nonpaged_pool=0.4 * MB)
        # vrcompositor: classic steady private-bytes leak, 380 MB/h.
        add("vrcompositor.exe", "SteamVR", n=1, cpu=5 + noise(0.6),
            private=(410 + 380 * h + noise(6)) * MB, wset=(300 + 350 * h + noise(8)) * MB,
            handles=1150 + noise(8), threads=61, gdi=12, user=6,
            gpu_ded=(640 + noise(5)) * MB, gpu_shared=90 * MB, gpu_util=11 + noise(2))
        add("vrserver.exe", "SteamVR", n=1, cpu=3 + noise(0.4), private=(205 + noise(3)) * MB,
            wset=(160 + noise(3)) * MB, handles=1900 + noise(10), threads=88, gdi=4, user=2)
        add("vrwebhelper.exe", "SteamVR", n=4, cpu=1.5 + noise(0.3),
            private=(520 + 30 * math.sin(h * 5) + noise(8)) * MB,
            wset=(430 + noise(8)) * MB, handles=2100 + noise(20), threads=96,
            gpu_ded=(180 + noise(4)) * MB)
        add("vrmonitor.exe", "SteamVR", n=1, cpu=0.3, private=(95 + noise(1)) * MB,
            wset=(80 + noise(1)) * MB, handles=640, threads=31)
        # An overlay leaking handles (and a little memory with them).
        add("XSOverlay.exe", "Overlays / tools", n=1, cpu=1.2 + noise(0.2),
            private=(260 + 22 * h + noise(3)) * MB, wset=(210 + 18 * h + noise(3)) * MB,
            handles=900 + 2600 * h + noise(15), threads=44, gdi=60, user=25,
            gpu_ded=(120 + noise(2)) * MB)
        add("steamwebhelper.exe", "Steam", n=7, cpu=0.8 + noise(0.2),
            private=(880 + 60 * math.sin(h * 3) + noise(10)) * MB, wset=(700 + noise(10)) * MB,
            handles=5200 + noise(40), threads=210, gpu_ded=(150 + noise(3)) * MB)
        add("steam.exe", "Steam", n=1, cpu=0.4, private=(140 + noise(2)) * MB,
            wset=(120 + noise(2)) * MB, handles=1300, threads=52)
        # A browser that loads something once at the 1 hour mark: growth, but not a leak.
        chrome = 1400 + (700 if h > 1.0 else 0) + noise(25)
        add("chrome.exe", "Other apps", n=14, cpu=1.1 + noise(0.3), private=chrome * MB,
            wset=chrome * 0.7 * MB, handles=7800 + noise(60), threads=260,
            gpu_ded=(260 + noise(6)) * MB)
        add("vrleaklogger.exe", "This logger", n=1, cpu=0.3, private=(48 + noise(0.5)) * MB,
            wset=(40 + noise(0.5)) * MB, handles=310, threads=9)
        add(OTHER, "Other apps", n=180, cpu=3 + noise(0.5), private=(5200 + noise(40)) * MB,
            wset=(4300 + noise(40)) * MB, handles=68000 + noise(200), threads=2400,
            gpu_ded=(420 + noise(8)) * MB)

        priv = sum(m.get("private", 0) for _, m in procs.values())
        gpu = sum(m.get("gpu_ded", 0) for _, m in procs.values())
        store.add_tick(t, {
            "cpu": sum(m.get("cpu", 0) for _, m in procs.values()),
            "ram_used": priv * 0.85 + 2 * GB, "ram_avail": 32 * GB - priv * 0.85 - 2 * GB,
            "commit": priv + 3 * GB, "commit_limit": 37 * GB,
            "pool_paged": (610 + noise(4)) * MB, "pool_nonpaged": (420 + noise(3)) * MB,
            "sys_cache": 6 * GB, "handles": sum(m.get("handles", 0) for _, m in procs.values()),
            "threads": 4200, "processes": 214, "pagefile_pct": 6 + h * 1.5,
            "disk_read": max(0, 3e6 * (1 - load) + noise(2e5)), "disk_write": max(0, 4e5 + noise(1e5)),
            "disk_free": 212 * GB - h * 0.4 * GB,
            "net_sent": max(0, 9e4 + noise(1e4)), "net_recv": max(0, 1.4e6 * (1.2 - load) + noise(1e5)),
            "gpu_ded": gpu, "gpu_shared": 520 * MB, "gpu_util": min(100, 78 + noise(5)),
            "vrc_players": players,
        }, procs, commit=False)
    store.commit()
