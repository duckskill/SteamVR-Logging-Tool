import time

from vrleaklogger.collector import gpu
from vrleaklogger.logs import steamvr, vrchat
from vrleaklogger.logs.tail import Tail

VRC = """2025.01.31 21:03:40 Log        -  [Behaviour] Destination fetching: wrld_4432ea9b-729c-46e3-8eaf-846aa0a37fdd
2025.01.31 21:03:42 Log        -  [Behaviour] Joining wrld_4432ea9b-729c-46e3-8eaf-846aa0a37fdd:12345~hidden(usr_aaaa)~region(eu)
2025.01.31 21:03:44 Log        -  [Behaviour] Entering Room: The Black Cat
2025.01.31 21:03:45 Log        -  [Behaviour] Joining or Creating Room: The Black Cat
2025.01.31 21:03:50 Log        -  [Behaviour] OnPlayerJoined SecretFriend (usr_bbbb)
2025.01.31 21:03:51 Log        -  [Behaviour] OnPlayerJoined OtherPerson (usr_cccc)
2025.01.31 21:04:10 Log        -  [Behaviour] OnPlayerLeft OtherPerson (usr_cccc)
2025.01.31 21:05:00 Error      -  D3D11: Failed to create texture: out of memory
    at some.stack.Trace ()
2025.01.31 21:06:00 Log        -  [Video Playback] Attempting to resolve URL 'https://example.com/private-video'
"""


def test_vrchat_log_events_and_privacy(tmp_path):
    (tmp_path / "output_log_2025-01-31_21-00-00.txt").write_text(VRC, encoding="utf-8")
    log = vrchat.VRChatLog(str(tmp_path))
    events = log.poll(0)
    kinds = [e[1] for e in events]
    assert kinds == ["world", "error", "video"]
    assert events[0][2] == "The Black Cat" and events[0][3] == "friends+"
    assert log.players == 1 and log.world == "The Black Cat"
    assert events[0][0] == time.mktime((2025, 1, 31, 21, 3, 44, 0, 0, -1))
    blob = repr(events)
    for secret in ("SecretFriend", "OtherPerson", "usr_", "wrld_", "example.com"):
        assert secret not in blob


def test_vrchat_log_only_reports_events_after_session_start_but_keeps_state(tmp_path):
    path = tmp_path / "output_log_2025-01-31_21-00-00.txt"
    path.write_text(VRC, encoding="utf-8")
    log = vrchat.VRChatLog(str(tmp_path))
    assert log.poll(time.time()) == []
    assert log.world == "The Black Cat"
    stamp = time.strftime("%Y.%m.%d %H:%M:%S", time.localtime(time.time() + 5))
    with open(path, "a", encoding="utf-8") as f:
        f.write("%s Log        -  [Behaviour] OnLeftRoom\n" % stamp)
        f.write("%s Log        -  [Behaviour] Entering Room: Next World\n" % stamp)
    events = log.poll(time.time() - 60)
    assert [e[2] for e in events] == ["Left The Black Cat", "Next World"]
    assert log.players == 0


def test_instance_types():
    assert vrchat.instance_type("wrld_x:1~private(usr_a)~canRequestInvite") == "invite+"
    assert vrchat.instance_type("wrld_x:1~group(grp_a)~groupAccessType(plus)") == "group plus"
    assert vrchat.instance_type("wrld_x:1~region(us)") == "public"


def test_steamvr_lines():
    p = steamvr.parse
    assert p("22:28:26.229227 [Warning] - SharedResourceManager: detected possible leak with type: 3") == (
        "error", "SteamVR: possible resource leak reported")
    assert p("Wed Jun 28 2017 10:53:11.622295 - Loaded server driver lighthouse (IServerTrackedDeviceProvider_004)") == (
        "steamvr", "SteamVR: driver lighthouse loaded")
    assert p("10:53:11.6 - Unable to load driver oculus because of error VRInitError_Init_FileNotFound(103). Skipping.")[0] == "error"
    assert p("10:53:11.6 [Error] - something broke")[0] == "error"
    assert p("10:53:11.6 [Info] - nothing interesting") is None
    assert p("not a log line") is None


def test_steamvr_tail_starts_at_end_and_dedupes(tmp_path):
    f = tmp_path / "vrserver.txt"
    f.write_text("10:00:00.1 [Error] - old error\n")
    logs = steamvr.SteamVRLogs(str(tmp_path))
    assert logs.poll(100.0) == []
    with open(f, "a") as fh:
        fh.write("10:00:01.1 [Error] - new error\n10:00:01.2 [Error] - new error\n")
    events = logs.poll(101.0)
    assert [e[2] for e in events] == ["SteamVR error: new error"]


def test_tail_handles_partial_lines_and_truncation(tmp_path):
    f = tmp_path / "x.txt"
    f.write_bytes(b"one\ntw")
    tail = Tail(str(f), from_start=True)
    assert list(tail.lines()) == ["one"]
    with open(f, "ab") as fh:
        fh.write(b"o\r\n")
    assert list(tail.lines()) == ["two"]
    f.write_bytes(b"new\n")
    assert list(tail.lines()) == ["new"]


def test_gpu_instance_names():
    mem = gpu.parse_process_memory({
        "pid_1234_luid_0x00000000_0x0000C3A1_phys_0": 100.0,
        "pid_1234_luid_0x00000000_0x0000D111_phys_0": 50.0,
        "pid_77_luid_0x00000000_0x0000C3A1_phys_0": 7.0,
    })
    assert mem == {1234: 150.0, 77: 7.0}
    per_pid, total = gpu.parse_engine_util({
        "pid_1234_luid_0x00000000_0x0000C3A1_phys_0_eng_0_engtype_3D": 40.0,
        "pid_1234_luid_0x00000000_0x0000C3A1_phys_0_eng_5_engtype_VideoDecode": 10.0,
        "pid_77_luid_0x00000000_0x0000C3A1_phys_0_eng_0_engtype_3D": 30.0,
    })
    assert per_pid == {1234: 40.0, 77: 30.0}
    assert total == 70.0


def test_old_vrchat_log_is_not_mistaken_for_the_current_session(tmp_path):
    (tmp_path / "output_log_2025-01-31_21-00-00.txt").write_text(VRC, encoding="utf-8")
    log = vrchat.VRChatLog(str(tmp_path))
    log.poll(time.time(), running=False)
    assert log.world is None and log.players is None


def test_steamvr_repeated_errors_with_different_tails_collapse(tmp_path):
    f = tmp_path / "vrserver.txt"
    f.write_text("")
    logs = steamvr.SteamVRLogs(str(tmp_path))
    assert logs.poll(99.0) == []
    with open(f, "a") as fh:
        for i in range(6):
            fh.write("10:00:01.%d [Error] - [Input] LoadActionManifest failed. Could not find action manifest file at C:/some/long/path/number%d\n" % (i, i))
    assert len(logs.poll(100.0)) == 1
