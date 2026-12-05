"""VR Leak Logger command line.

    vrleaklogger                 start logging and open the live dashboard
    vrleaklogger view  FILE.db   open a finished session in the dashboard
    vrleaklogger report FILE.db  write the HTML report for a session
    vrleaklogger demo            show a made-up session with planted leaks
"""

import argparse
import json
import os
import platform
import sys
import threading
import time
import webbrowser
from pathlib import Path

from . import __version__, report, server
from .store import Store


def default_dir():
    home = Path(os.environ.get("USERPROFILE") or Path.home())
    docs = home / "Documents"
    return (docs if docs.is_dir() else home) / "VR Leak Logger"


def system_info(interval):
    import psutil
    from .collector import gpu
    gpus = gpu.adapters()
    cpu = platform.processor()
    if sys.platform == "win32":
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                                r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as key:
                cpu = winreg.QueryValueEx(key, "ProcessorNameString")[0].strip()
        except OSError:
            pass
    vram = max([v for _, v in gpus if v] or [0]) or None
    return {
        "host": platform.node(), "os": "%s %s (%s)" % (platform.system(), platform.release(),
                                                      platform.version()),
        "cpu": "%s (%d threads)" % (cpu, psutil.cpu_count() or 0),
        "ram_total": psutil.virtual_memory().total, "interval": interval,
        "gpus": gpus, "vram_total": vram, "started": time.time(), "version": __version__,
    }


def _on_console_close(stop, done):
    """Windows: finish cleanly when the console window is closed (we get ~5 s)."""
    if sys.platform != "win32":
        return None
    import ctypes

    @ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_uint)
    def handler(event):
        if event in (2, 5, 6):          # close, logoff, shutdown
            stop.set()
            done.wait(4.5)
            return 1
        return 0

    ctypes.windll.kernel32.SetConsoleCtrlHandler(handler, 1)
    return handler                       # keep a reference alive


def run(args):
    from .collector.gpu import GpuCounters
    from .collector.processes import ProcessSampler
    from .collector.system import SystemSampler
    from .logs.steamvr import SteamVRLogs
    from .logs.vrchat import VRChatLog

    out_dir = Path(args.out) if args.out else default_dir()
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    db_path = out_dir / ("session-%s.db" % stamp)
    store = Store(db_path)
    info = system_info(args.interval)
    store.set_meta("info", info)

    gpu = GpuCounters()
    procs = ProcessSampler(top_n=args.top)
    system = SystemSampler()
    vrchat = None if args.no_logs else VRChatLog()
    steamvr = None if args.no_logs else SteamVRLogs()

    httpd, url = server.serve(store, port=args.port, live=True)
    print("VR Leak Logger %s" % __version__)
    print("  Recording to : %s" % db_path)
    print("  Dashboard    : %s" % url)
    print("  GPU counters : %s" % gpu.status)
    if not args.no_logs:
        print("  VRChat logs  : %s" % (vrchat.directory or "not found"))
        print("  SteamVR logs : %s" % (steamvr.directory or "not found"))
    print("Leave this window open while you play. Press Ctrl+C (or close it) to stop;")
    print("a report is written next to the recording.\n")
    if not args.no_browser:
        threading.Timer(1.5, lambda: webbrowser.open(url)).start()

    stop, done = threading.Event(), threading.Event()
    keep = _on_console_close(stop, done)  # noqa: F841
    import signal
    for name in ("SIGTERM", "SIGBREAK"):
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), lambda *_: stop.set())

    def diagnostics():
        return {
            "python": sys.version.split()[0], "psutil_memory_fields": list(procs.memory_fields),
            "gpu_status": gpu.status, "gpu_counters": gpu.found,
            "gpu_errors": getattr(gpu.query, "errors", {}) if gpu.query else {},
            "access_denied": dict(sorted(procs.denied.items(), key=lambda kv: -kv[1])[:60]),
            "tracked": sorted(procs.sticky),
            "vrchat_log": getattr(vrchat, "path", None), "vrchat_log_stats": getattr(vrchat, "stats", None),
            "steamvr_log_dir": getattr(steamvr, "directory", None),
            "steamvr_logs_followed": sorted(getattr(steamvr, "tails", {})),
        }

    start = time.time()
    last = start
    tick = 0
    world_noted = False
    next_at = start
    try:
        while not stop.is_set():
            now = time.time()
            dt = now - last if tick else 0.0
            last = now
            gpu_pids, gpu_sys = gpu.sample()
            proc_rows, events = procs.sample(dt, gpu_pids)
            sys_row = system.sample(dt)
            sys_row.update(gpu_sys)
            if vrchat:
                vrc_running = any(n.lower() == "vrchat.exe" for n in proc_rows)
                for ts, kind, label, detail in vrchat.poll(start, vrc_running):
                    store.add_event(ts, kind, label, detail)
                    world_noted = world_noted or kind == "world"
                if not world_noted and vrchat.world:
                    store.add_event(start, "world", vrchat.world, "already in world")
                    world_noted = True
                if vrchat.players is not None:
                    sys_row["vrc_players"] = vrchat.players
            if steamvr:
                for ts, kind, label, detail in steamvr.poll(now):
                    store.add_event(ts, kind, label, detail)
            for kind, label, detail in events:
                store.add_event(now, kind, label, detail)
            store.add_tick(now, sys_row, proc_rows)
            tick += 1
            if tick % 12 == 1:
                store.set_meta("diagnostics", diagnostics())
                print("\r  %s recorded, %d processes tracked   " % (
                    time.strftime("%H:%M:%S", time.gmtime(now - start)), len(proc_rows)),
                    end="", flush=True)
            if args.duration and now - start >= args.duration:
                break
            next_at += args.interval
            delay = next_at - time.time()
            if delay < 0:                 # fell behind (sleep / hibernate): resynchronise
                next_at = time.time()
                delay = 0
            stop.wait(delay)
    except KeyboardInterrupt:
        pass
    finally:
        print("\nStopping…")
        diag = diagnostics()
        store.set_meta("diagnostics", diag)
        (out_dir / ("diagnostics-%s.txt" % stamp)).write_text(
            json.dumps({"info": info, "diagnostics": diag}, indent=2), encoding="utf-8")
        path = report.write(store, out_dir / ("report-%s.html" % stamp))
        print("Report written: %s" % path)
        httpd.shutdown()
        done.set()
    return 0


def _serve_forever(store, port, no_browser):
    httpd, url = server.serve(store, port=port, live=False)
    print("Dashboard: %s   (Ctrl+C to quit)" % url)
    if not no_browser:
        webbrowser.open(url)
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        httpd.shutdown()
    return 0


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    # Dragging a session .db onto the exe opens it.
    if len(argv) == 1 and argv[0].lower().endswith(".db") and os.path.isfile(argv[0]):
        argv = ["view", argv[0]]
    commands = {"run", "view", "report", "demo"}
    if not argv or argv[0] not in commands and argv[0] not in ("-h", "--help", "--version"):
        argv = ["run"] + argv

    ap = argparse.ArgumentParser(prog="vrleaklogger", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--version", action="version", version=__version__)
    sub = ap.add_subparsers(dest="cmd")
    p = sub.add_parser("run", help="record a session (default)")
    p.add_argument("--interval", type=float, default=5.0, help="seconds between samples (default 5)")
    p.add_argument("--port", type=int, default=8777)
    p.add_argument("--out", help="folder for recordings (default: Documents\\VR Leak Logger)")
    p.add_argument("--top", type=int, default=12, help="how many non-VR processes to track")
    p.add_argument("--duration", type=float, help="stop after this many seconds")
    p.add_argument("--no-browser", action="store_true")
    p.add_argument("--no-logs", action="store_true", help="do not read SteamVR / VRChat log files")
    p = sub.add_parser("view", help="open a recorded session")
    p.add_argument("db")
    p.add_argument("--port", type=int, default=8777)
    p.add_argument("--no-browser", action="store_true")
    p = sub.add_parser("report", help="write the HTML report for a recorded session")
    p.add_argument("db")
    p.add_argument("-o", "--output")
    p = sub.add_parser("demo", help="show a made-up session with planted leaks")
    p.add_argument("--hours", type=float, default=3.0)
    p.add_argument("--port", type=int, default=8777)
    p.add_argument("--no-browser", action="store_true")
    p.add_argument("-o", "--output", help="just write the demo report to this file and exit")
    args = ap.parse_args(argv)

    if args.cmd == "run":
        return run(args)
    if args.cmd == "view":
        return _serve_forever(Store(args.db), args.port, args.no_browser)
    if args.cmd == "report":
        out = args.output or str(Path(args.db).with_suffix(".html"))
        print("Report written: %s" % report.write(Store(args.db), out))
        return 0
    if args.cmd == "demo":
        import tempfile
        from . import demo
        tmp = Path(tempfile.mkdtemp(prefix="vrleak-demo-")) / "demo.db"
        store = Store(tmp)
        demo.generate(store, hours=args.hours)
        if args.output:
            print("Demo report written: %s" % report.write(store, args.output))
            return 0
        return _serve_forever(store, args.port, args.no_browser)
    ap.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
