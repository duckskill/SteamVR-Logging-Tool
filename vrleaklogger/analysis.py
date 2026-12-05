"""Find what is growing.

For every (process or system) x metric series the detector asks three questions:

1. Is there an upward trend that survives spikes?   Theil-Sen slope + Kendall's tau.
2. Does the *floor* keep rising?                     Minimum of six successive time windows. Normal
   load (loading a world, opening a menu) goes up and comes back down, so its floor stays put; a
   leak's floor ratchets upward window after window.
3. Is it still going?                                Slope of the second half vs the whole.

A series is called a leak only when all three agree and the growth is big enough to matter.
Pure Python on purpose (no numpy) so the packaged exe stays small.
"""

MB = 1024 * 1024

# metric -> (label, unit, minimum total growth worth reporting, scale used for ranking)
PROC_RULES = {
    "private": ("private memory", "bytes", 50 * MB, 100 * MB),
    "wset": ("working set", "bytes", 100 * MB, 200 * MB),
    "gpu_ded": ("dedicated GPU memory", "bytes", 50 * MB, 100 * MB),
    "gpu_shared": ("shared GPU memory", "bytes", 50 * MB, 150 * MB),
    "paged_pool": ("paged pool", "bytes", 10 * MB, 30 * MB),
    "nonpaged_pool": ("non-paged pool", "bytes", 5 * MB, 15 * MB),
    "handles": ("handles", "count", 500, 1500),
    "threads": ("threads", "count", 30, 80),
    "gdi": ("GDI objects", "count", 200, 600),
    "user": ("USER objects", "count", 200, 600),
}
SYS_RULES = {
    "commit": ("commit charge", "bytes", 200 * MB, 200 * MB),
    "ram_used": ("RAM in use", "bytes", 300 * MB, 300 * MB),
    "pool_paged": ("kernel paged pool", "bytes", 50 * MB, 60 * MB),
    "pool_nonpaged": ("kernel non-paged pool", "bytes", 30 * MB, 40 * MB),
    "handles": ("handles", "count", 5000, 10000),
    "gpu_ded": ("dedicated GPU memory", "bytes", 100 * MB, 150 * MB),
}
HINTS = {
    "pool_paged": "Kernel pool growth usually points at a driver, not an app.",
    "pool_nonpaged": "Kernel pool growth usually points at a driver, not an app.",
    "gpu_ded": "Windows' GPU memory counters can over-report; compare with Task Manager.",
    "gpu_shared": "Windows' GPU memory counters can over-report; compare with Task Manager.",
    "wset": "Working set also grows when Windows simply has RAM to spare; private memory is the "
            "stronger signal.",
}

MIN_POINTS = 12
MIN_SPAN = 300.0          # seconds of data before any verdict
MAX_POINTS = 120
WINDOWS = 6


def theil_sen(ts, vs):
    """(median pairwise slope, Kendall's tau)."""
    n = len(ts)
    slopes, s = [], 0
    for i in range(n - 1):
        ti, vi = ts[i], vs[i]
        for j in range(i + 1, n):
            dv = vs[j] - vi
            s += (dv > 0) - (dv < 0)
            dt = ts[j] - ti
            if dt > 0:
                slopes.append(dv / dt)
    if not slopes:
        return 0.0, 0.0
    slopes.sort()
    mid = len(slopes) // 2
    slope = slopes[mid] if len(slopes) % 2 else (slopes[mid - 1] + slopes[mid]) / 2
    return slope, s / (n * (n - 1) / 2)


def _thin(ts, vs, limit):
    if len(ts) <= limit:
        return ts, vs
    step = len(ts) / limit
    out_t, out_v = [], []
    for k in range(limit):
        lo, hi = int(k * step), max(int((k + 1) * step), int(k * step) + 1)
        chunk = sorted(vs[lo:hi])
        out_v.append(chunk[len(chunk) // 2])
        out_t.append(ts[(lo + hi - 1) // 2])
    return out_t, out_v


def floors(ts, vs, windows=WINDOWS):
    """Minimum of each of `windows` equal time slices (empty slices are skipped)."""
    t0, span = ts[0], ts[-1] - ts[0]
    out = [None] * windows
    for t, v in zip(ts, vs):
        k = min(windows - 1, int((t - t0) / span * windows)) if span > 0 else 0
        if out[k] is None or v < out[k]:
            out[k] = v
    return [f for f in out if f is not None]


def analyze_series(ts, vs, min_growth, scale):
    """ts seconds, vs values (no None). Returns a finding dict, or None if nothing to say."""
    if len(ts) < MIN_POINTS or ts[-1] - ts[0] < MIN_SPAN:
        return None
    # Skip the start-up ramp: every program grows while it loads.
    warm = ts[0] + min(180.0, 0.1 * (ts[-1] - ts[0]))
    start = next(i for i, t in enumerate(ts) if t >= warm)
    ts, vs = ts[start:], vs[start:]
    if len(ts) < MIN_POINTS:
        return None
    if max(vs) - min(vs) < min_growth:
        return None                       # cheap exit for the vast majority of flat series
    ts, vs = _thin(ts, vs, MAX_POINTS)
    span = ts[-1] - ts[0]
    slope, tau = theil_sen(ts, vs)
    growth = slope * span
    if slope <= 0 or growth < min_growth:
        return None
    fl = floors(ts, vs)
    floor_rise = fl[-1] - fl[0]
    eps = 0.01 * (max(vs) - min(vs))
    steps = len(fl) - 1
    rises = sum(1 for a, b in zip(fl, fl[1:]) if b > a + eps)
    floor_frac = rises / steps if steps else 0.0
    half = len(ts) // 2
    recent_slope, _ = theil_sen(ts[half:], vs[half:])
    base = max(fl[0], 1.0)
    rel = growth / base
    if rel < 0.03 and growth < 4 * min_growth:
        return None

    if (tau >= 0.5 and floor_frac >= 0.6 and floor_rise >= 0.5 * min_growth
            and recent_slope >= 0.25 * slope):
        cls, shape = "leak", "steady"
    elif tau >= 0.3 or floor_rise >= min_growth:
        cls = "growth"
        shape = "levelled" if recent_slope < 0.25 * slope else "uneven"
    else:
        return None
    spark_t, spark_v = _thin(ts, vs, 60)
    return {
        "cls": cls, "shape": shape,
        "slope_h": slope * 3600.0, "growth": growth, "rel": rel,
        "tau": round(tau, 2), "rises": rises, "steps": steps,
        "floor_rise": floor_rise, "recent_slope_h": recent_slope * 3600.0,
        "start": vs[0], "last": vs[-1], "span": span,
        "score": (slope * 3600.0 / scale) * max(tau, 0.0) * (0.5 + 0.5 * floor_frac),
        "spark": [round(v) for v in spark_v],
    }


def world_ratchet(ts, vs, world_times):
    """Compare the floor of each world visit. Returns (rises, transitions) or None."""
    bounds = [t for t in world_times if ts[0] < t < ts[-1]]
    if len(bounds) < 2:
        return None
    edges = [ts[0]] + bounds + [ts[-1] + 1]
    mins = []
    for a, b in zip(edges, edges[1:]):
        seg = [v for t, v in zip(ts, vs) if a + 60 <= t < b]   # skip the load itself
        if len(seg) >= 3:
            mins.append(min(seg))
    if len(mins) < 3:
        return None
    eps = 0.01 * (max(mins) - min(mins))
    return sum(1 for a, b in zip(mins, mins[1:]) if b > a + eps), len(mins) - 1


def fmt_amount(v, unit):
    if unit == "bytes":
        a = abs(v)
        if a >= 1024 ** 3:
            return "%.2f GB" % (v / 1024 ** 3)
        return "%.0f MB" % (v / MB)
    return "{:,.0f}".format(v)


def fmt_span(seconds):
    m = int(round(seconds / 60))
    return "%d h %02d min" % (m // 60, m % 60) if m >= 60 else "%d min" % m


def _describe(f):
    rate = fmt_amount(f["slope_h"], f["unit"])
    grew = fmt_amount(f["growth"], f["unit"])
    span = fmt_span(f["span"])
    if f["cls"] == "leak":
        text = ("Rising about %s per hour (+%s over %s). The low point rose in %d of %d "
                "intervals and it is still climbing." % (rate, grew, span, f["rises"], f["steps"]))
    elif f["shape"] == "levelled":
        text = ("Grew by %s over %s but has levelled off. Looks like one-time loading rather "
                "than a leak." % (grew, span))
    else:
        text = ("Up %s over %s (about %s per hour), but in jumps rather than steadily. Could be "
                "caching or content loading; keep watching." % (grew, span, rate))
    if f.get("worlds"):
        r, n = f["worlds"]
        if r >= max(2, round(0.7 * n)):
            text += " Memory did not come back down after %d of %d world changes." % (r, n)
        elif r <= n // 3:
            text += " It dropped back after most world changes, which is normal."
    if f.get("eta_h") is not None:
        text += " At this rate the system runs out of commit in about %s." % fmt_span(f["eta_h"] * 3600)
    if f["span"] < 1800:
        text += " Early signal: under 30 minutes of data."
    return text


def analyze(data):
    """data: Store.export() dict (ideally bucketed to a few hundred points).
    Returns {findings: [...], headline: {...}, span}."""
    t = data.get("t") or []
    findings = []
    if len(t) < 2:
        return {"findings": [], "span": 0,
                "headline": {"level": "none", "text": "Collecting data…"}}
    world_times = [e["t"] for e in data.get("events", []) if e["kind"] == "world"]
    sys_data = data.get("sys", {})

    def series(arr):
        ts, vs = [], []
        for ti, v in zip(t, arr):
            if v is not None:
                ts.append(ti)
                vs.append(v)
        return ts, vs

    def run(entity, group, metric, arr, rules):
        label, unit, min_growth, scale = rules[metric]
        ts, vs = series(arr)
        f = analyze_series(ts, vs, min_growth, scale)
        if not f:
            return
        f.update(entity=entity, group=group, metric=metric, label=label, unit=unit,
                 hint=HINTS.get(metric, ""))
        if group == "VRChat" and unit == "bytes" and world_times:
            f["worlds"] = world_ratchet(ts, vs, world_times)
        if entity == "System" and metric == "commit" and f["cls"] == "leak":
            limit = [v for v in sys_data.get("commit_limit", []) if v is not None]
            if limit and limit[-1] > f["last"]:
                f["eta_h"] = (limit[-1] - f["last"]) / f["slope_h"]
        f["text"] = _describe(f)
        findings.append(f)

    for metric in SYS_RULES:
        if metric in sys_data:
            run("System", "System", metric, sys_data[metric], SYS_RULES)
    for name, proc in data.get("procs", {}).items():
        for metric in PROC_RULES:
            if metric in proc["m"]:
                run(name, proc["grp"], metric, proc["m"][metric], PROC_RULES)

    findings.sort(key=lambda f: (f["cls"] != "leak", -f["score"]))
    span = t[-1] - t[0]
    leaks = [f for f in findings if f["cls"] == "leak" and f["entity"] != "System"] or \
            [f for f in findings if f["cls"] == "leak"]
    if span < MIN_SPAN:
        headline = {"level": "none",
                    "text": "Collecting data — verdicts start after 5 minutes."}
    elif leaks:
        f = leaks[0]
        headline = {"level": "leak", "text": "Likely leak: %s %s, about +%s per hour." % (
            f["entity"], f["label"], fmt_amount(f["slope_h"], f["unit"]))}
    elif findings:
        f = findings[0]
        headline = {"level": "growth", "text": "No steady leak yet. Largest growth: %s %s (+%s)." % (
            f["entity"], f["label"], fmt_amount(f["growth"], f["unit"]))}
    else:
        headline = {"level": "ok", "text": "Nothing is growing steadily so far."}
    return {"findings": findings, "headline": headline, "span": span}
