import math
import random

from vrleaklogger import analysis, demo, report
from vrleaklogger.store import Store

MB = analysis.MB


def series(fn, hours=2.0, step=60.0):
    rnd = random.Random(1)
    ts = [i * step for i in range(int(hours * 3600 / step))]
    return ts, [fn(t / 3600.0, rnd) for t in ts]


def verdict(fn, **kw):
    ts, vs = series(fn, **kw)
    f = analysis.analyze_series(ts, vs, 50 * MB, 100 * MB)
    return f and f["cls"]


def test_steady_leak_is_flagged():
    ts, vs = series(lambda h, r: (500 + 300 * h + r.gauss(0, 10)) * MB)
    f = analysis.analyze_series(ts, vs, 50 * MB, 100 * MB)
    assert f["cls"] == "leak"
    assert 270 * MB < f["slope_h"] < 330 * MB


def test_leak_under_sawtooth_load_is_flagged():
    assert verdict(lambda h, r: (2000 + 400 * h + 600 * ((h * 3) % 1 > 0.5)) * MB) == "leak"


def test_flat_and_noisy_is_ignored():
    assert verdict(lambda h, r: (800 + r.gauss(0, 30)) * MB) is None


def test_sawtooth_that_returns_to_baseline_is_not_a_leak():
    assert verdict(lambda h, r: (3000 + 1500 * ((h * 2.5) % 1 > 0.4) + r.gauss(0, 20)) * MB) != "leak"


def test_one_time_step_is_not_a_leak():
    assert verdict(lambda h, r: (1400 + (700 if h > 0.8 else 0) + r.gauss(0, 20)) * MB) != "leak"


def test_growth_that_levels_off_is_not_a_leak():
    assert verdict(lambda h, r: (1000 + 900 * (1 - math.exp(-h * 4)) + r.gauss(0, 10)) * MB) != "leak"


def test_spikes_do_not_hide_or_fake_a_trend():
    assert verdict(lambda h, r: (700 + (2000 if r.random() < 0.03 else 0)) * MB) is None


def test_too_short_gives_no_verdict():
    assert verdict(lambda h, r: (500 + 3000 * h) * MB, hours=0.05, step=5.0) is None


def test_demo_session_finds_the_planted_problems(tmp_path):
    store = Store(tmp_path / "demo.db")
    demo.generate(store, hours=3.0)
    result = report.run_analysis(store)
    cls = {(f["entity"], f["metric"]): f["cls"] for f in result["findings"]}
    assert cls[("vrcompositor.exe", "private")] == "leak"
    assert cls[("XSOverlay.exe", "handles")] == "leak"
    assert cls[("VRChat.exe", "gpu_ded")] == "leak"
    # World loading and a browser's one-off jump must not be called leaks.
    assert cls.get(("VRChat.exe", "private")) != "leak"
    assert cls.get(("chrome.exe", "private")) != "leak"
    for stable in ("vrserver.exe", "steam.exe", "vrmonitor.exe"):
        assert not [k for k in cls if k[0] == stable]
    assert result["headline"]["level"] == "leak"
