100% vibe coded project. I do not care. Just needed a simple tool. (Fable 5.2)

# VR Leak Logger

Records what Windows, SteamVR and VRChat are using over a long session, shows it in an
interactive dashboard, and points at whatever keeps growing.

It exists to answer one question: **"my PC slowly runs out of memory in VR — which program is
doing it, and with which resource?"**

![The overview: headline verdict, key totals, and a ranked list of what is growing](docs/dashboard.png)

*Screenshots show the built-in demo session (made-up data), not a real PC.*

## At a glance

- **One exe, no install.** Double-click it before starting VR; it records until you stop it.
- **Samples every 5 seconds**: memory, GPU memory, CPU, disk, handles and threads per program,
  plus whole-PC totals.
- **Marks what happened when**: world joins, player count, SteamVR errors, programs starting and
  exiting, all drawn on every chart.
- **Ranks what is growing** and says in plain words whether it looks like a leak or just loading.
- **Live dashboard** in your browser while you play, and a **single-file HTML report** you can
  send to someone else afterwards.
- **Survives crashes**: the recording is saved every sample, so running out of memory or a hard
  reboot doesn't lose it.

## Using it

1. Download `VRLeakLogger.exe` from the
   [latest release](https://github.com/duckskill/SteamVR-Logging-Tool/releases/latest).
2. Double-click it **before** starting SteamVR / VRChat. A console window opens and the dashboard
   appears in your browser at `http://127.0.0.1:8777/`.
3. Play as usual. Leave the console window open. The longer the session, the clearer the answer;
   verdicts begin after 5 minutes and are marked as early signals for the first 30.
4. Press `Ctrl+C` in the console (or close it). A single-file `report-….html` is written to
   `Documents\VR Leak Logger\`. Send that file to whoever is helping you — it opens in any
   browser and contains the whole session.

Windows may show a SmartScreen warning because the exe is unsigned ("More info" → "Run anyway").
Running as administrator is not required, but lets the logger read a few more system processes.

![Hovering a chart shows every program's value at that moment, plus nearby events](docs/memory.png)

### Reading the dashboard

- **Headline** at the top: the single most likely leak, if there is one.
- **What is growing**: every measurement that climbed, ranked. "Likely leak" means it rose
  steadily, its low point kept rising, and it was still climbing at the end. "Grew" means it went
  up but levelled off or moved in jumps, which is usually just content loading. Click a row to see
  everything recorded for that program.
- **Tabs** (Memory, GPU, CPU, Disk, Handles & threads, Network): one chart per measurement, one
  line per program. Drag to zoom, double-click to reset, click a legend entry to hide a line.
- **Dashed vertical lines** are world joins; red triangles along the bottom are errors from the
  SteamVR or VRChat logs.
- **Session & events** lists every event and shows what the logger could not read on this PC.

### Tips for a useful recording

- Start the logger **before** SteamVR and VRChat, so it sees them from a clean start.
- Record for **an hour or more** and change worlds a few times. Short sessions are dominated by
  loading and can look like leaks.
- To find what triggers a leak, change **one thing per session** (close an overlay, turn off a
  SteamVR setting, stay in one world) and compare the reports.
- Don't only look at VRChat and SteamVR. The culprit can be a system process or a background app
  that reacts to them, which is why the logger tracks the biggest other programs too.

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

## Questions

**Will this get a VRChat account banned?** It does not modify, inject into, or read the memory of
VRChat. It asks Windows for the same per-program statistics Task Manager shows, and reads
VRChat's own log file, as other community tools do. VRChat's 2022 security update said separate
programs that don't alter the client are not treated as modifications. That is not an official
approval of this tool, and neither VRChat nor Easy Anti-Cheat publishes a list of allowed
monitoring tools, so use your own judgment. `--no-logs` stops it reading the log file.

**Why does Windows warn about the exe?** It is unsigned, so SmartScreen doesn't recognise it.
Choose "More info", then "Run anyway". The exe is built from this source by the workflow in
`.github/workflows/build.yml`; you can also run it from source (see Development).

**Does it slow VR down?** It takes one sample every 5 seconds. On a 16-thread test PC it averaged
about 1% of total CPU and 25–40 MB of memory. It lists itself in every report so you can check
on your own machine; `--interval 10` halves the cost.

**Does it send anything anywhere?** No. The dashboard is served only to your own PC
(`127.0.0.1`), and nothing is uploaded. The report is a local file you choose whether to share.

**Does it need administrator rights?** No. Without them a handful of system processes can't be
read; they're listed under "Reads refused" in the report.

**Where are my files?** `Documents\VR Leak Logger\`: a `session-….db` recording, a
`report-….html`, and a `diagnostics-….txt` for each session.

## Limits

- It tells you **which program and which resource** is growing, not why. Finding the cause inside
  a program needs a targeted tool (VMMap or a heap trace for an app, `poolmon` for a driver).
- Headset and tracking drivers load inside `vrserver.exe`, so a leaking driver shows up as
  `vrserver.exe` growing.
- Kernel pool growth is shown, but not which driver owns it.
- Programs with the same exe name are added together (all `steamwebhelper.exe` copies are one
  line).
- Verdicts are statistical. Anything under 30 minutes is marked as an early signal.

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
