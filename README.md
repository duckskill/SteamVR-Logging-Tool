# VR Leak Logger

Records what Windows, SteamVR and VRChat are using over a long session, shows it in an
interactive dashboard, and points at whatever keeps growing.

It exists to answer one question: **"my PC slowly runs out of memory in VR — which program is
doing it, and with which resource?"**

## Using it

1. Download `VRLeakLogger.exe` (from the repository's **Actions** tab: open the latest *Build*
   run and download the `VRLeakLogger` artifact).
2. Double-click it **before** starting SteamVR / VRChat. A console window opens and the dashboard
   appears in your browser at `http://127.0.0.1:8777/`.
3. Play as usual. Leave the console window open. The longer the session, the clearer the answer;
   verdicts begin after 5 minutes and are marked as early signals for the first 30.
4. Press `Ctrl+C` in the console (or close it). A single-file `report-….html` is written to
   `Documents\VR Leak Logger\`. Send that file to whoever is helping you — it opens in any
   browser and contains the whole session.

Windows may show a SmartScreen warning because the exe is unsigned ("More info" → "Run anyway").
Running as administrator is not required, but lets the logger read a few more system processes.

### Other commands

```
VRLeakLogger.exe demo                 a made-up session with planted leaks, to see what it looks like
VRLeakLogger.exe view  session.db     open a past recording in the dashboard (or drag the .db onto the exe)
VRLeakLogger.exe report session.db    rebuild the HTML report from a recording
VRLeakLogger.exe --interval 2         sample every 2 s instead of 5
VRLeakLogger.exe --no-logs            don't read SteamVR / VRChat log files
```

Recordings are saved every sample, so a crash or hard reboot (common when memory runs out) does
not lose the session: run `report` on the `.db` afterwards.

## What it records

| | Per process | Whole system |
|---|---|---|
| **Memory** | private bytes (commit), working set, paged / non-paged pool | RAM in use, commit charge vs limit, kernel pools, page file |
| **GPU** | dedicated and shared GPU memory, GPU utilisation | adapter memory in use vs capacity, utilisation |
| **CPU** | % of the machine | total |
| **Disk** | read / write activity | throughput, free space |
| **Handles** | handles, threads, GDI objects, USER objects | total handles |
| **Network** | – | sent / received |

SteamVR, VRChat, Steam, headset streamers and common overlays are always tracked by name. The
biggest other processes are tracked too, and the remainder is summed as "Everything else", so a
leak in something unexpected still shows up.

It also follows VRChat's and SteamVR's own log files to mark **world joins**, the **player count**,
errors and process starts/exits on every chart, so you can see whether memory jumps line up with
changing worlds.

**Privacy:** player names, user ids, instance ids and video URLs are never stored. The report
contains world names, the instance type (public / friends / …), a player count, the PC's name and
hardware, and the names of running programs.

## How the leak detection works

For every process and every measurement the logger asks:

1. **Is there an upward trend that survives spikes?** Theil–Sen slope and Kendall's tau, which
   ignore short bursts.
2. **Does the low point keep rising?** The session is cut into six slices and the minimum of each
   compared. Loading a world goes up and comes back down, so its floor stays put. A leak's floor
   ratchets upward.
3. **Is it still going?** Growth that happened once and then stopped is reported as "grew", not
   as a leak.

For VRChat it also compares the floor between world visits ("memory did not come back down after
4 of 5 world changes").

These are statistical hints. Confirm a suspect in Task Manager → Details → *Commit size* column.
Windows' per-process GPU memory counters are known to over-report on some systems, so GPU
verdicts are worth checking against Task Manager's GPU page.

## Development

```
pip install -r requirements.txt pytest
python -m pytest
python run.py demo
```

Collection is Windows-specific (psutil, `GetPerformanceInfo`, `GetGuiResources`, and the
`GPU Process Memory` / `GPU Engine` / `GPU Adapter Memory` performance counters through PDH). On
other systems the logger still runs with the Windows-only columns empty, which is enough to work
on the dashboard. The exe is built by `.github/workflows/build.yml` on a Windows runner, which
also runs the tests and a short smoke recording.

Charts use [uPlot](https://github.com/leeoniya/uPlot) (MIT), vendored in `vrleaklogger/web/vendor`.
