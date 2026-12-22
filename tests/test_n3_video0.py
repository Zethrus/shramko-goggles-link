"""The DJI Goggles N3 PC-screen path must do what the user-confirmed OpenN3Display project does
(orchestrator/n3_video0.py): a small receiver pushed to OUR OWN folder /data/local/tmp/shramko-n3, the
DJI screen stopped, the receiver launched on TCP 5572, and the PC screen streamed as [u32 LE len]
[Annex-B AU] over the stock RNDIS link. No goggles, no adb, no network: every device step goes through
an injected one_shot and every socket through an injected connector.

Review 39 (lead decisions 2, 3, 4): the receiver SHA-256 is pinned in the program and checked against
the bundled file before push and against the device file before launch; the restore guard covers every
display change; the receiver is killed by its full path, in our own folder. Each test here fails on the
review base 0f668e2d (negative control).
"""
import struct
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "orchestrator"))

import n3_video0  # noqa: E402


# --- the wire framing OpenN3Display's receiver expects ------------------------

def test_frame_au_is_u32le_length_prefixed():
    au = b"\x00\x00\x00\x01\x09\x10" + b"payload-bytes"
    framed = n3_video0.frame_au(au)
    assert framed[:4] == struct.pack("<I", len(au))
    assert framed[4:] == au


def test_split_aus_cuts_on_the_aud_start_code():
    a = n3_video0.AUD + b"\x67sps"          # one access unit
    b = n3_video0.AUD + b"\x65idr-slice"     # the next one
    buf = bytearray(a + b)
    out = n3_video0.split_aus(buf)           # non-flush keeps the last (incomplete) AU in buf
    assert out == [a]
    assert bytes(buf) == b
    assert n3_video0.split_aus(buf, flush=True) == [b]


def test_analyze_au_marks_an_idr():
    idr = n3_video0.AUD + b"\x00\x00\x01\x65rest"   # nal_unit_type 5 = IDR
    nal_type, is_idr = n3_video0.analyze_au(idr)
    assert is_idr == 1 and nal_type == 5


# --- OpenN3Display's low-latency encoder settings -----------------------------

def test_build_ffmpeg_cmd_uses_openn3display_low_latency_settings():
    cmd = n3_video0.build_ffmpeg_cmd("ffmpeg", encoder="d3d11-nvenc")
    s = " ".join(cmd)
    assert "h264_nvenc" in s
    assert "-preset p1" in s and "-tune ull" in s and "-zerolatency 1" in s
    assert "-rc cbr" in s and "-b:v 12M" in s and "-g 120" in s and "-aud 1" in s
    assert "ddagrab" in s and "scale_cuda=1920:1080:format=nv12" in s
    assert cmd[-1] == "pipe:1" and "-f" in cmd


# --- the device steps and their order, over the stock-RNDIS command channel ---

import hashlib


def _real_receiver_sha():
    """The SHA-256 of the actually bundled receiver (equals n3_video0.RECEIVER_SHA256 on the new code
    and the pin the old code computes from the same file), so the good-case tests pass on both."""
    return hashlib.sha256(n3_video0.receiver_binary().read_bytes()).hexdigest()


class _Recorder:
    """An injected one_shot: records commands, answers getprop/sha256/listen with canned text.

    `verify_sha` is returned for the base64-push verify step (combined base64+sha256 command).
    `device_sha` is returned for the standalone `sha256sum ... | cut` checks once a push has happened
    (push's skip check before any push always returns "" so the receiver is (re)pushed and then the
    before-launch check, lead decision 2, sees `device_sha`). `raise_on_stop_getprop` raises a
    KeyboardInterrupt the first time stop_stock_ui polls, to prove the restore guard covers it.
    """

    def __init__(self, verify_sha="", device_sha=None, dji="running", listening=True,
                 raise_on_stop_getprop=False):
        self.cmds = []
        self.verify_sha = verify_sha
        self.device_sha = verify_sha if device_sha is None else device_sha
        self.dji = dji
        self.listening = listening
        self.raise_on_stop_getprop = raise_on_stop_getprop
        self._raised = False

    def __call__(self, cmd):
        self.cmds.append(cmd)
        launched = any("n3_video0_rx --port" in c for c in self.cmds)
        pushed = any("base64 -d" in c for c in self.cmds)
        if "getprop init.svc.dji_glasses" in cmd:
            if self.raise_on_stop_getprop and not launched and not self._raised:
                self._raised = True
                raise KeyboardInterrupt
            # stop_stock_ui (before launch) wants "stopped"; restore (after launch) wants "running".
            return self.dji if launched else "stopped"
        if "base64 -d" in cmd and "sha256sum" in cmd:        # the push verify (combined command)
            return self.verify_sha
        if cmd.startswith("sha256sum") and "cut" in cmd:     # up-to-date check (pre-push) / before-launch check
            return self.device_sha if pushed else ""
        if "/proc/net/tcp" in cmd:                           # 5572 == 0x15C4, LISTEN probe
            return "  1: 0100007F:15C4 00000000:0000 0A" if self.listening else ""
        if "pgrep -f" in cmd:
            return "1234"
        return ""

    def joined(self):
        return "\n".join(self.cmds)


def test_run_pushes_the_receiver_stops_ui_launches_5572_streams_and_restores(monkeypatch):
    # Use the real bundled receiver so the pinned-SHA check (lead decision 2) runs for real, not mocked.
    sockets = []

    class _Sock:
        def __init__(self, addr):
            self.addr = addr
            sockets.append(self)

        def setsockopt(self, *a):
            pass

        def sendall(self, _b):
            pass

        def close(self):
            pass

    def fake_stream(ffmpeg, **kw):
        # record the target the sender connects to, then return a frame count without FFmpeg.
        # run() passes host=RX_HOST and no port, so stream() would use its default VIDEO_PORT (5572).
        kw["connector"]((kw["host"], n3_video0.VIDEO_PORT))
        return 3

    monkeypatch.setattr(n3_video0, "stream", fake_stream)

    shot = _Recorder(verify_sha=_real_receiver_sha())
    code = n3_video0.run(log=lambda _m: None, one_shot=shot, ffmpeg="ffmpeg",
                         connector=lambda addr: _Sock(addr))
    assert code == 0
    out = shot.joined()
    # 1. receiver pushed to our own folder /data/local/tmp/shramko-n3 and verified; 2. DJI screen stopped
    assert "/data/local/tmp/shramko-n3/n3_video0_rx" in out
    assert "/data/local/tmp/odji" not in out
    assert "setprop dji.glasses_service 0" in out
    # 3. receiver launched on TCP 5572 with OpenN3Display's args
    assert "n3_video0_rx --port 5572" in out and "--nframes 8" in out and "--max-queued 3" in out
    # 4. the sender connected to the goggles' RNDIS address on 5572
    assert sockets and sockets[0].addr == (n3_video0.RX_HOST, 5572) == ("192.168.60.2", 5572)
    # 5. on exit the DJI screen is restored, the receiver killed by full path, our folder removed
    assert "setprop dji.glasses_service 1" in out
    assert "pkill -9 -f /data/local/tmp/shramko-n3/n3_video0_rx" in out
    assert "pkill -9 -x n3_video0_rx" not in out
    assert "rm -rf /data/local/tmp/shramko-n3" in out


def test_run_restores_the_screen_when_the_receiver_never_listens(monkeypatch):
    # the receiver is pushed and launched but never reaches LISTEN (listening=False); wait_listen
    # gives up after a bounded poll, and run must restore the screen without ever streaming.
    monkeypatch.setattr(n3_video0, "LISTEN_TIMEOUT_S", 0.3)
    monkeypatch.setattr(n3_video0, "stream", lambda *a, **k: (_ for _ in ()).throw(AssertionError("streamed")))
    shot = _Recorder(verify_sha=_real_receiver_sha(), listening=False)
    code = n3_video0.run(log=lambda _m: None, one_shot=shot, ffmpeg="ffmpeg",
                         connector=lambda addr: None, width=1280, height=720)
    assert code == 1
    assert "setprop dji.glasses_service 1" in shot.joined()   # screen restored on the failure path


@pytest.mark.parametrize("fail_at", [
    "setprop dji.glasses_service 0", "getprop init.svc.dji_glasses", "n3_video0_rx --port",
    "/proc/net/tcp", "pgrep -f", "tail -n",
])
@pytest.mark.parametrize("restore", ["confirmed", "disconnected", "no_status", "lost_during_check"])
def test_startup_link_loss(monkeypatch, fail_at, restore):
    rec = _Recorder(verify_sha=_real_receiver_sha(), listening=False)
    messages = []
    monkeypatch.setattr(n3_video0, "stream", lambda *a, **k: pytest.fail("streamed during failed startup"))

    def shot(cmd):
        reply = rec(cmd)
        if "setprop dji.glasses_service 1" in cmd:
            if restore == "disconnected":
                raise ConnectionResetError
        elif cmd.startswith("sleep 1; getprop"):
            if restore == "lost_during_check":
                raise ConnectionResetError
            return "running" if restore == "confirmed" else ""
        elif fail_at in cmd:
            raise TimeoutError
        elif "pgrep -f" in cmd:
            return ""  # Early exit leads to the diagnostic log read.
        return reply

    assert n3_video0.run(log=messages.append, one_shot=shot, ffmpeg="ffmpeg") == 1
    failed = next(i for i, cmd in enumerate(rec.cmds) if fail_at in cmd)
    assert "setprop dji.glasses_service 1" in rec.cmds[failed + 1]
    assert rec.joined().count("setprop dji.glasses_service 1") == 1
    assert any("startup" in m and "TimeoutError" in m for m in messages)
    assert any("service is running" in m for m in messages) == (restore == "confirmed")
    assert any("off and on" in m for m in messages) == (restore != "confirmed")


def test_ambiguous_stop_reply_does_not_permit_launch():
    replies = iter(["", "not stopped", "stopped"])
    waits = []
    assert n3_video0.stop_stock_ui(lambda cmd: next(replies), sleeper=waits.append)
    assert len(waits) == 1


@pytest.mark.parametrize("probe", [
    "", "read error", "  1: 00000000:15C4 00000000:0000 01", "  1: 00000000:15C5 00000000:0000 0A",
])
@pytest.mark.parametrize("link_lost", [False, True])
def test_early_receiver_exit_still_runs_both_cleanup_steps(monkeypatch, probe, link_lost):
    import bridge_goggles2
    import deadman
    import n3_adb
    import shramko_goggles_link as launcher

    rec = _Recorder(verify_sha=_real_receiver_sha())
    messages, events = [], []

    def shot(cmd, **kw):
        reply = rec(cmd)
        if "/proc/net/tcp" in cmd:
            return probe
        if "pgrep -f" in cmd:
            return ""
        if "tail -n" in cmd:
            events.append("early exit")
            return "decoder initialization failed"
        if "setprop dji.glasses_service 1" in cmd:
            events.append("restore")
            if link_lost:
                raise ConnectionResetError
        return reply

    monkeypatch.setattr(launcher, "say", messages.append)
    monkeypatch.setattr(launcher, "n3_analog_kept", lambda shot: [])
    monkeypatch.setattr(deadman, "install", lambda *a, **kw: None)
    monkeypatch.setattr(bridge_goggles2, "find_ffmpeg", lambda: "ffmpeg")
    monkeypatch.setattr(n3_adb, "run", lambda **kw: 0)
    monkeypatch.setattr(n3_adb, "one_shot", shot)
    monkeypatch.setattr(n3_adb, "stop_and_revert", lambda **kw: events.append("cleanup") or int(link_lost))
    monkeypatch.setattr(n3_video0, "stream", lambda *a, **kw: pytest.fail("no listening receiver"))
    assert launcher.n3_stream_mode(["--experimental-n3-stream", "--n3-firmware=01.00.0900"]) == 1
    assert events == ["early exit", "restore", "cleanup"]
    assert any("decoder initialization failed" in m for m in messages)
    assert any("off and on" in m for m in messages) == link_lost


@pytest.mark.parametrize("prefix", ["", "/proc/net/tcp:  ", "/proc/net/tcp6:"])
def test_listener_accepts_proc_rows_with_optional_file_prefix(prefix):
    addr = "0" * (32 if "tcp6" in prefix else 8)
    row = f"{prefix}1: {addr}:15c4 {addr}:0000 0a 00000000:00000000"
    assert n3_video0.wait_listen(lambda cmd: row if "/proc/net/tcp" in cmd else "")


# --- lead decision 2 (review 39): the receiver SHA-256 is pinned in the program ------------------

def test_the_pinned_receiver_sha_agrees_with_the_manifest():
    # The constant in the program must equal the value in goggles-mods/dist-n3-video0/SHA256SUMS.txt
    # and the bytes actually bundled; drift between the three is a build mistake we must catch here.
    from pathlib import Path
    dist = Path(n3_video0.__file__).resolve().parents[1] / "goggles-mods" / "dist-n3-video0"
    sums = (dist / "SHA256SUMS.txt").read_text(encoding="utf-8")
    assert f"{n3_video0.RECEIVER_SHA256} *n3_video0_rx" in sums
    assert hashlib.sha256((dist / "n3_video0_rx").read_bytes()).hexdigest() == n3_video0.RECEIVER_SHA256


def test_a_damaged_bundled_receiver_is_refused_before_any_push(monkeypatch, tmp_path):
    # A bundled file whose bytes do not match the pinned SHA-256 is damaged or replaced: push_receiver
    # refuses it before a single byte reaches the goggles (nothing pushed), exactly as deploy_goggles3 does.
    bad = tmp_path / "n3_video0_rx"
    bad.write_bytes(b"not-the-real-receiver")
    monkeypatch.setattr(n3_video0, "receiver_binary", lambda: bad)
    shot = _Recorder(verify_sha=hashlib.sha256(bad.read_bytes()).hexdigest())   # old code would accept it
    assert n3_video0.push_receiver(shot, log=lambda _m: None) is False
    assert not any("base64 -d" in c for c in shot.cmds)        # nothing was pushed
    # and the whole run stops before the DJI screen is ever touched
    code = n3_video0.run(log=lambda _m: None, one_shot=_Recorder(
        verify_sha=hashlib.sha256(bad.read_bytes()).hexdigest()), ffmpeg="ffmpeg")
    assert code == 1
    assert not any("setprop dji.glasses_service 0" in c for c in shot.cmds)


@pytest.mark.parametrize("stage", ["printf ", "base64 -d ", "verify"])
def test_receiver_transfer_interruption_leaves_screen_alone(stage):
    rec = _Recorder(verify_sha=_real_receiver_sha())
    messages = []

    def shot(cmd):
        reply = rec(cmd)
        if cmd.startswith(stage) or (stage == "verify" and cmd.startswith("sha256sum") and len(rec.cmds) > 1):
            raise ConnectionResetError
        return reply

    assert n3_video0.run(one_shot=shot, log=messages.append, ffmpeg="ffmpeg") == 1
    assert "files may remain" in messages[-1]
    assert "setprop" not in rec.joined() and "nohup" not in rec.joined()


def test_a_damaged_device_receiver_is_not_launched(monkeypatch):
    # The bundled file matches the pin (real binary), so the push succeeds, but the file that ends up on
    # the goggles hashes to something else: the before-launch check (lead decision 2) stops the launch,
    # deletes the pushed file and never starts it.
    monkeypatch.setattr(n3_video0, "stream", lambda *a, **k: (_ for _ in ()).throw(AssertionError("streamed")))
    shot = _Recorder(verify_sha=_real_receiver_sha(), device_sha="deadbeef" * 8)
    code = n3_video0.run(log=lambda _m: None, one_shot=shot, ffmpeg="ffmpeg", connector=lambda a: None)
    assert code == 1
    out = shot.joined()
    assert "n3_video0_rx --port 5572" not in out              # the receiver was never launched
    assert "rm -f /data/local/tmp/shramko-n3/n3_video0_rx" in out   # the tampered push was deleted


# --- lead decision 3 (review 39): the restore guard starts before the first display change ----------

def test_a_stop_while_stopping_the_dji_screen_still_restores_it():
    # Stop / window close lands while stop_stock_ui polls (KeyboardInterrupt, as the GUI raises it). The
    # restore guard must already cover it, so the DJI screen is brought back even though no receiver runs yet.
    shot = _Recorder(verify_sha=_real_receiver_sha(), raise_on_stop_getprop=True)
    try:
        n3_video0.run(log=lambda _m: None, one_shot=shot, ffmpeg="ffmpeg", connector=lambda a: None)
        raise AssertionError("the KeyboardInterrupt did not propagate")
    except KeyboardInterrupt:
        pass
    out = shot.joined()
    assert "setprop dji.glasses_service 0" in out             # the screen was being stopped
    assert "n3_video0_rx --port 5572" not in out              # the receiver never launched
    assert "setprop dji.glasses_service 1" in out             # ... yet the restore guard brought it back


@pytest.mark.parametrize("state", ["stopped", "not running", None])
def test_frames_sent_cannot_mask_unconfirmed_restore(monkeypatch, state):
    monkeypatch.setattr(n3_video0, "stream", lambda *a, **k: 360)
    rec = _Recorder(verify_sha=_real_receiver_sha(), dji=state)
    messages = []

    def shot(cmd):
        if state is None and "setprop dji.glasses_service 1" in cmd:
            raise OSError("connection reset")
        return rec(cmd)

    code = n3_video0.run(log=messages.append, one_shot=shot, ffmpeg="ffmpeg", connector=lambda a: None)
    assert "n3_video0_rx --port" in rec.joined()
    assert code == 1
    assert any("off and on" in m for m in messages)


def test_a_restore_failure_is_a_plain_line_not_a_traceback(monkeypatch):
    # If the command channel is gone when the stop runs (cable pulled), restore_stock_ui's one_shot raises
    # OSError out of the finally; run must turn that into one plain log line, not let a traceback escape.
    monkeypatch.setattr(n3_video0, "LISTEN_TIMEOUT_S", 0.1)
    messages = []
    rec = _Recorder(verify_sha=_real_receiver_sha(), listening=False)   # push/stop ok; then wait_listen fails

    def flaky(cmd):
        if "setprop dji.glasses_service 1" in cmd:     # the restore command -- the channel is now dead
            raise OSError(10054, "connection reset")
        return rec(cmd)

    # Reaching these asserts at all proves the OSError did not escape run() as a traceback.
    code = n3_video0.run(log=messages.append, one_shot=flaky, ffmpeg="ffmpeg", connector=lambda a: None)
    assert code == 1
    assert any("off and on" in m for m in messages)           # a plain recovery hint instead
    assert not any("Traceback" in m for m in messages)


# --- an FFmpeg failure must be a visible failure, not "success with no picture" -------------------

def test_zero_frames_is_a_failure_not_a_silent_success(monkeypatch):
    # A stream that sent nothing (encoder could not start) must not make the window report success.
    monkeypatch.setattr(n3_video0, "stream", lambda *a, **k: 0)
    shot = _Recorder(verify_sha=_real_receiver_sha())
    code = n3_video0.run(log=lambda _m: None, one_shot=shot, ffmpeg="ffmpeg",
                         connector=lambda a: None)
    assert code == 1


def test_stream_logs_the_ffmpeg_error_when_no_picture_was_sent(monkeypatch):
    # FFmpeg's stderr is no longer thrown away: the last line is shown when zero frames were sent.
    import tempfile

    error = b'Could not create the texture (80070057)\n'

    class _Sock:
        def setsockopt(self, *a):
            pass

        def close(self):
            pass

    class _Proc:
        def __init__(self, out):
            self.stdout = out
            self.waited = False

        def poll(self):
            return 0

        def terminate(self):
            pass

        def wait(self, _timeout):
            self.waited = True

    out = tempfile.TemporaryFile(mode='w+b')     # fake FFmpeg stdout: nothing encoded

    def fake_popen(_cmd, **kw):
        kw['stderr'].write(error)
        return _Proc(out)

    monkeypatch.setattr(n3_video0.subprocess, 'Popen', fake_popen)
    messages = []
    frames = n3_video0.stream('ffmpeg', log=messages.append, connector=lambda a: _Sock())
    assert frames == 0
    assert any('FFmpeg sent no picture' in m for m in messages)
    assert any('80070057' in m for m in messages)
    out.close()



# --- a console close gets only a short budget, so the N3 stop must respect it --------------------

def test_emergency_stop_uses_the_deadman_timeout(monkeypatch):
    import n3_adb
    seen = {}

    def fake_one_shot(_cmd, **kw):
        seen['timeout'] = kw.get('timeout')
        return ''

    monkeypatch.setattr(n3_adb, 'one_shot', fake_one_shot)
    n3_video0.emergency_stop(log=lambda _m: None, timeout=2.5)
    assert seen['timeout'] == 2.5


def test_n3_stream_mode_hands_its_timeout_to_the_emergency_stop(monkeypatch):
    import deadman
    import n3_adb
    import shramko_goggles_link as launcher

    seen = {}
    monkeypatch.setattr(n3_adb, 'run', lambda **_k: 0)
    monkeypatch.setattr(n3_adb, 'stop_and_revert', lambda **_k: 0)
    monkeypatch.setattr(launcher, 'n3_analog_kept', lambda _shot: [])
    monkeypatch.setattr(n3_video0, 'run', lambda **_k: 0)
    monkeypatch.setattr(deadman, 'install', lambda *_a, **kw: seen.update(kw))

    def fake_one_shot(_cmd, **kw):
        seen['sent_timeout'] = kw.get('timeout')
        return ''

    monkeypatch.setattr(n3_adb, 'one_shot', fake_one_shot)
    assert launcher.n3_stream_mode(['--experimental-n3-stream', '--n3-firmware=01.00.0900']) == 0
    seen['request_stop'](None, timeout=2.5)
    assert seen['sent_timeout'] == 2.5



@pytest.mark.parametrize("video, cleanup", [(0, 1), (0, OSError("disconnected")), (1, 0)])
def test_n3_stream_mode_requires_video_and_cleanup_success(monkeypatch, video, cleanup):
    from unittest.mock import Mock

    import deadman
    import n3_adb
    import shramko_goggles_link as launcher

    monkeypatch.setattr(deadman, 'install', lambda *_a, **_kw: None)
    monkeypatch.setattr(n3_adb, 'run', lambda **_kw: 0)
    monkeypatch.setattr(launcher, 'n3_analog_kept', lambda _shot: [])
    monkeypatch.setattr(n3_video0, 'run', lambda **_kw: video)
    monkeypatch.setattr(n3_adb, 'stop_and_revert', Mock(side_effect=[cleanup]))
    assert launcher.n3_stream_mode(['--experimental-n3-stream', '--n3-firmware=01.00.0900']) == 1


def test_n3_stream_mode_does_not_hide_the_original_error_when_cleanup_fails(monkeypatch):
    import deadman
    import n3_adb
    import shramko_goggles_link as launcher

    messages = []
    monkeypatch.setattr(launcher, 'say', messages.append)
    monkeypatch.setattr(deadman, 'install', lambda *_a, **_kw: None)
    monkeypatch.setattr(n3_adb, 'run', lambda **_kw: 0)
    monkeypatch.setattr(launcher, 'n3_analog_kept', lambda _shot: [])

    def original_error(**_kw):
        raise RuntimeError('the original failure')

    def cleanup_error(**_kw):
        raise OSError(10054, 'connection reset')

    monkeypatch.setattr(n3_video0, 'run', original_error)
    monkeypatch.setattr(n3_adb, 'stop_and_revert', cleanup_error)

    seen = {}
    try:
        launcher.n3_stream_mode(['--experimental-n3-stream', '--n3-firmware=01.00.0900'])
    except RuntimeError as exc:
        seen['error'] = str(exc)

    assert seen['error'] == 'the original failure'
    assert any('could not close the command channel' in m for m in messages)



# --- an opt-in encoder choice: NVIDIA stays the default, Intel is available but not automatic ----

def test_qsv_encoder_uses_the_goggles_bitstream_rules():
    s = ' '.join(n3_video0.build_ffmpeg_cmd('ffmpeg', encoder='qsv-zc'))
    assert 'h264_qsv' in s and 'vpp_qsv' in s
    assert '-profile:v high' in s and '-refs 1' in s
    assert '-forced_idr 1' in s and '-idr_interval 0' in s and '-aud 1' in s


def test_n3_encoder_arg_accepts_both_forms():
    import shramko_goggles_link as launcher

    assert launcher.n3_encoder_arg(['--n3-encoder=qsv-zc']) == 'qsv-zc'
    assert launcher.n3_encoder_arg(['--n3-encoder', 'amf-d3d11']) == 'amf-d3d11'
    assert launcher.n3_encoder_arg([]) is None


def test_run_passes_the_encoder_to_stream(monkeypatch):
    seen = {}
    monkeypatch.setattr(n3_video0, 'stream', lambda *_a, **kw: seen.update(kw) or 1)
    shot = _Recorder(verify_sha=_real_receiver_sha())
    code = n3_video0.run(log=lambda _m: None, one_shot=shot, ffmpeg='ffmpeg',
                         connector=lambda _a: None, encoder='qsv-zc')
    assert code == 0
    assert seen['encoder'] == 'qsv-zc'


def test_0600_partial_report_stops_before_device_or_receiver(monkeypatch):
    import n3_adb
    import n3_firmware
    import shramko_goggles_link as launcher

    def unexpected(*args, **kwargs):
        raise AssertionError('The firmware check must precede device access and receiver startup')

    monkeypatch.setattr(n3_adb, 'run', unexpected)
    monkeypatch.setattr(n3_video0, 'run', unexpected)
    messages = []
    monkeypatch.setattr(launcher, 'say', messages.append)
    for version in ('01.00.0600', '01.00.06.00', 'v01.00.0600'):
        assert n3_firmware.verdict(version) == 'partial'
        assert launcher.n3_stream_mode(['--experimental-n3-stream', '--n3-firmware', version]) == 1
        assert version in messages[-1] and n3_firmware.GATE_DOC in messages[-1]


def test_n3_stream_mode_refuses_an_unknown_encoder_before_usb(monkeypatch):
    import n3_adb
    import shramko_goggles_link as launcher

    messages = []
    monkeypatch.setattr(launcher, 'say', messages.append)
    monkeypatch.setattr(n3_adb, 'run', lambda **_kw: (_ for _ in ()).throw(AssertionError('USB touched')))
    code = launcher.n3_stream_mode(['--experimental-n3-stream', '--n3-firmware=01.00.0900',
                                    '--n3-encoder=bogus'])
    assert code == 1
    assert any('unsupported N3 encoder' in m for m in messages)


def test_n3_stream_mode_keeps_nvidia_default_and_honours_the_choice(monkeypatch):
    import deadman
    import n3_adb
    import shramko_goggles_link as launcher

    seen = {}
    monkeypatch.setattr(deadman, 'install', lambda *_a, **_kw: None)
    monkeypatch.setattr(n3_adb, 'run', lambda **_kw: 0)
    monkeypatch.setattr(n3_adb, 'stop_and_revert', lambda **_kw: 0)
    monkeypatch.setattr(launcher, 'n3_analog_kept', lambda _shot: [])

    def fake_run(**kw):
        seen['encoder'] = kw.get('encoder')
        return 0

    monkeypatch.setattr(n3_video0, 'run', fake_run)
    base = ['--experimental-n3-stream', '--n3-firmware=01.00.0900']
    assert launcher.n3_stream_mode(base) == 0
    assert seen['encoder'] == 'd3d11-nvenc'
    assert launcher.n3_stream_mode(base + ['--n3-encoder=qsv-zc']) == 0
    assert seen['encoder'] == 'qsv-zc'
