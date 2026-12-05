import json
import re
import sys
import threading
import urllib.request

import pytest

from vrleaklogger import demo, report, server
from vrleaklogger.collector import pdh
from vrleaklogger.collector.processes import ProcessSampler
from vrleaklogger.collector.system import SystemSampler
from vrleaklogger.store import Store


def test_store_round_trip_bucketing_and_since(tmp_path):
    store = Store(tmp_path / "s.db")
    for i in range(100):
        procs = {"a.exe": ("VRChat", {"n": 1, "private": 1000 + i, "cpu": 1.234})}
        if i >= 50:
            procs["late.exe"] = ("Other apps", {"n": 2, "handles": i})
        store.add_tick(1000.0 + i, {"cpu": 10.0, "commit": 5000 + i}, procs)
    store.add_event(1010.0, "world", "W</script>", "public")
    full = store.export()
    assert len(full["t"]) == 100
    assert full["procs"]["a.exe"]["m"]["private"][-1] == 1099
    assert full["procs"]["late.exe"]["m"]["handles"][:50] == [None] * 50
    assert "gpu_ded" not in full["procs"]["a.exe"]["m"]          # all-null metrics are dropped
    small = store.export(max_points=10)
    assert len(small["t"]) == 10
    assert small["sys"]["commit"][0] == round(5000 + 4.5)
    tail = store.export(since=1097.0)
    assert tail["t"] == [1098.0, 1099.0] and tail["events"] == []
    # another thread can read while this one writes
    seen = []
    t = threading.Thread(target=lambda: seen.append(store.tick_count()))
    t.start(); t.join()
    assert seen == [100]


def test_report_is_self_contained(tmp_path):
    store = Store(tmp_path / "s.db")
    demo.generate(store, hours=0.5)
    store.add_event(store.export()["t"][3], "world", "Evil </script><script>alert(1)</script>", "")
    html = report.build(store)
    assert "/*__" not in html
    assert not re.search(r'(src|href)="https?://', html)
    assert "</script><script>alert(1)" not in html
    embedded = re.search(r"window\.__EMBED__ = (.*?);</script>", html, re.S).group(1)
    data = json.loads(embedded.replace("<\\/", "</"))
    assert data["analysis"]["findings"] is not None and len(data["data"]["t"]) > 100


def test_server_endpoints(tmp_path):
    store = Store(tmp_path / "s.db")
    demo.generate(store, hours=0.5)
    httpd, url = server.serve(store, port=8950, live=False)
    try:
        assert b"VR Leak Logger" in urllib.request.urlopen(url).read()
        data = json.load(urllib.request.urlopen(url + "api/data"))
        assert data["live"] is False and data["procs"]["VRChat.exe"]
        assert "findings" in json.load(urllib.request.urlopen(url + "api/analysis"))
        req = urllib.request.Request(url, headers={"Host": "attacker.example"})
        with pytest.raises(urllib.error.HTTPError):
            urllib.request.urlopen(req)
    finally:
        httpd.shutdown()


def test_real_collectors_produce_a_usable_sample():
    sampler = ProcessSampler(top_n=5)
    sampler.sample(0.0)
    rows, _ = sampler.sample(1.0)
    assert rows
    assert any((m.get("private") or 0) > 0 for _, m in rows.values())
    sys_row = SystemSampler().sample(1.0)
    assert sys_row["ram_used"] > 0


@pytest.mark.skipif(sys.platform != "win32", reason="Windows APIs")
def test_windows_specific_readings():
    import os
    import psutil
    sampler = ProcessSampler(top_n=5)
    rows, _ = sampler.sample(0.0)
    assert "private" in sampler.memory_fields
    me = rows[psutil.Process(os.getpid()).name()][1]
    assert me["private"] > 0 and me["handles"] > 0 and me["gdi"] is not None
    sys_row = SystemSampler().sample(1.0)
    assert sys_row["commit_limit"] >= sys_row["commit"] > 0
    assert sys_row["pool_nonpaged"] > 0 and sys_row["handles"] > 0
    # The PDH wrapper is what reads GPU counters; CI machines have no GPU, so prove the
    # wildcard path with a counter every Windows box has.
    q = pdh.Query()
    assert q.add(r"\Process(*)\Private Bytes")
    assert not q.add(r"\No Such Object(*)\Nothing")
    assert q.collect()
    values = q.read(r"\Process(*)\Private Bytes")
    assert len(values) > 5 and values.get("_Total", 0) > 0
    q.close()


def test_tracked_set_stays_small():
    sampler = ProcessSampler(top_n=3)
    for _ in range(4):
        sampler.sample(1.0)
    assert len(sampler.sticky) <= 3 + 4 + 3
