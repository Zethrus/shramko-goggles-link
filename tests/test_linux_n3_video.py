"""Offline codec and link checks. Only the opt-in synthetic NVENC tests need a GPU."""
import http.server
import io
import json
import os
import re
import select
import shutil
import socket
import statistics
import struct
import subprocess
import sys
import time
import zlib
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, nullcontext
from types import SimpleNamespace

import n3_hevc as hevc
import pytest
import test_flvdemux as flv
from n3_loopback import run_recovery
from test_linux_n3_network import nm as nm
from test_n3_video0 import _Recorder

from linux import n3_linux as n3
from linux import n3_network as net


def test_codec_trials_share_input_and_profile_without_opening_a_socket(monkeypatch):
    trials, decoded = [], []

    def encode(cmd, **kwargs):
        trials.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, stdout=b'encoded')

    monkeypatch.setattr(subprocess, 'run', encode)
    monkeypatch.setattr(n3, 'decode', lambda data, count, codec: decoded.append((count, codec)))
    monkeypatch.setattr(n3, 'check_h264_restart', lambda data: None)
    monkeypatch.setattr(socket, 'socket', lambda *args: pytest.fail('unexpected socket'))
    assert n3.main(['--compare-codecs']) == 0
    assert [cmd[-2] for cmd in trials] == ['h264', 'hevc', 'hevc', 'h264', 'h264', 'hevc']
    for cmd, (count, codec) in zip(trials, decoded, strict=True):
        assert count == 360 and cmd[-2] == codec
        assert cmd[cmd.index('-c:v') + 1] == codec + '_nvenc'
        assert n3.synthetic_input()[-1] in cmd and '-re' not in cmd and '12M' in cmd
    assert 'h264_nvenc' in n3.command()
    with pytest.raises(SystemExit):
        n3.main(['--compare-codecs', '--desktop'])


def test_decoder_checks_each_idr_without_borrowing_other_groups(monkeypatch):
    key = n3.video.AUD + b'\xf0\x00\x00\x01\x65\x80'
    delta = key.replace(b'\x65', b'\x41')
    calls = []
    monkeypatch.setattr(n3, 'FRAMES', 6)
    monkeypatch.setattr(n3, 'decode', lambda data, count: calls.append((data, count)))
    n3.check_h264_restart(key + delta * 2 + key + delta + key)
    assert calls == [(key + delta * 2, 3), (key + delta, 2), (key, 1)]
    with pytest.raises(ValueError, match='keyframe'):
        n3.check_h264_restart(key + delta * 5)


@pytest.fixture
def feedback_pair():
    if sys.platform != 'linux':
        pytest.skip('Linux process and socket handling')
    with socket.socket() as listener:
        listener.bind(('127.0.0.1', 0))
        listener.listen(1)
        with socket.create_connection(listener.getsockname(), timeout=2) as sender:
            peer, address = listener.accept()
            with peer:
                assert address == sender.getsockname()
                yield sender, peer


@pytest.mark.parametrize('fault', ['bad_version', 'bad_reason', 'delta', 'interrupt', 'exit', 'stall'])
def test_recovery_failures_close_socket_and_reap_encoder(feedback_pair, monkeypatch, fault):
    sender, peer = feedback_pair
    children = []
    popen = subprocess.Popen

    def track(*args, **kwargs):
        child = popen(*args, **kwargs)
        children.append(child)
        return child

    def interrupt(*_args):
        raise KeyboardInterrupt

    script = 'import time; time.sleep(30)'
    if fault == 'exit':
        script = 'raise SystemExit(8)'
    elif fault == 'delta':
        frame = flv.flv_header() + flv.avc_config() + flv.avc_picture(False, flv.PSLICE)
        script = f'import sys; sys.stdout.buffer.write({frame!r})'
    elif fault == 'interrupt':
        monkeypatch.setattr(n3.select, 'select', interrupt)
    elif fault == 'stall':
        monkeypatch.setattr(n3.select, 'select', lambda *_args: ([], [], []))
    monkeypatch.setattr(n3, 'command', lambda *a, **kw: [sys.executable, '-c', script])
    monkeypatch.setattr(n3.subprocess, 'Popen', track)
    peer.sendall(b'N3H\x02' if fault == 'bad_version' else b'N3H\x01')
    if fault == 'bad_reason':
        peer.sendall(b'N3I\xff')
    with pytest.raises(KeyboardInterrupt if fault == 'interrupt' else ValueError):
        n3.send_recovering(lambda timeout: sender, 5)
    assert sender.fileno() == -1
    assert len(children) == {'bad_version': 0, 'exit': 4, 'stall': 4}.get(fault, 1)
    assert all(child.returncode is not None and child.stdout.closed for child in children)


@pytest.mark.parametrize('bad', [
    (flv.IDR,), (flv.SPS, flv.IDR), (flv.PPS, flv.IDR),
    (flv.PPS, flv.SPS, flv.IDR), (flv.SPS, flv.IDR, flv.PPS),
    (flv.SPS, flv.PPS, flv.IDR, flv.PSLICE), (flv.SPS, flv.PPS),
])
@pytest.mark.parametrize('first', [True, False], ids=['initial', 'scheduled'])
def test_recovery_withholds_incomplete_keyframes(feedback_pair, monkeypatch, bad, first):
    sender, peer = feedback_pair
    peer.sendall(b'N3H\x01')
    good = (flv.SPS, flv.PPS, flv.IDR, flv.IDR)
    data = flv.flv_header()
    if not first:
        data += flv.avc_picture(True, *good)
    data += flv.avc_picture(True, *bad)
    monkeypatch.setattr(n3, 'command', lambda *a, **kw: [
        sys.executable, '-c', f'import sys; sys.stdout.buffer.write({data!r})'])
    with pytest.raises(ValueError, match='H.264'):
        n3.send_recovering(lambda timeout: sender, 1 if first else 2)
    peer.settimeout(2)
    with peer.makefile('rb') as stream:
        if not first:
            assert n3.read_frame(stream) == flv.AUD + b''.join(flv.START + nal for nal in good)
        assert n3.read_frame(stream) is None


@pytest.mark.parametrize('requests', [b'N3I\x03', b'N3I\x03N3I\x04N3I\x02N3I\x03'])
def test_recovery_sends_before_next_tag_or_eof(feedback_pair, monkeypatch, requests):
    sender, peer = feedback_pair
    data = flv.flv_header() + flv.avc_config() + flv.avc_picture(True, flv.IDR)
    expected = flv.AUD + flv.START + flv.SPS + flv.START + flv.PPS + flv.START + flv.IDR
    starts = []

    def encoder(portal, frames, *, recovery):
        assert recovery
        starts.append(frames)
        script = f'import sys, time; sys.stdout.buffer.write({data!r}); sys.stdout.flush()'
        if frames == 2:
            script += '; time.sleep(10)'  # No next tag or EOF until the receiver asks for a restart.
        return [sys.executable, '-c', script]

    monkeypatch.setattr(n3, 'command', encoder)
    peer.settimeout(2)
    peer.sendall(b'N3H\x01')
    with ThreadPoolExecutor(1) as pool, peer.makefile('rb') as stream:
        sent = pool.submit(n3.send_recovering, lambda timeout: sender, 2)
        assert n3.read_frame(stream) == expected
        peer.sendall(requests)
        assert sent.result(timeout=3) == 2
        assert n3.read_frame(stream) == expected
        assert starts == [2, 1]


@pytest.mark.parametrize('cut', [True, False])
def test_recovery_rejects_truncated_tag_or_failed_final_exit(feedback_pair, monkeypatch, cut):
    sender, peer = feedback_pair
    peer.sendall(b'N3H\x01')
    data = flv.flv_header() + flv.avc_config() + flv.avc_picture(True, flv.IDR)
    script = f'import sys; sys.stdout.buffer.write({data[:-1] if cut else data!r}); sys.exit({0 if cut else 7})'
    monkeypatch.setattr(n3, 'command', lambda *a, **kw: [sys.executable, '-c', script])
    with pytest.raises(ValueError, match='encoder ended early' if cut else 'failed after the final frame'):
        n3.send_recovering(lambda timeout: sender, 1)
    if cut:
        assert peer.recv(1) == b''


def test_recovery_refuses_remote_before_launch(monkeypatch):
    class Remote:
        closed = False

        def getpeername(self):
            return '192.0.2.1', 10000

        def close(self):
            self.closed = True

    remote = Remote()
    monkeypatch.setattr(n3, 'command', lambda *a, **kw: pytest.fail('unexpected encoder'))
    with pytest.raises(ValueError, match='localhost'):
        n3.send_recovering(lambda timeout: remote, 5)
    assert remote.closed


def test_recovery_gives_up_after_four_failed_connections(monkeypatch):
    calls = []

    def refused(timeout):
        calls.append(1)
        raise ConnectionRefusedError('receiver unavailable')

    monkeypatch.setattr(n3.time, 'sleep', lambda _seconds: None)
    with pytest.raises(ValueError, match='Recovery limit'):
        n3.send_recovering(refused, 10)
    assert len(calls) == 4


@pytest.mark.parametrize('parts', [[b'N3', b'H\x01'], [b'N3H\x01']])
def test_late_receiver_greeting_cannot_extend_deadline(monkeypatch, parts):
    clock = iter([1.0, 3.0])
    monkeypatch.setattr(n3, 'time', SimpleNamespace(monotonic=lambda: next(clock)))
    timeouts = []
    sock = SimpleNamespace(settimeout=timeouts.append, recv=lambda size: parts.pop(0))
    with pytest.raises(ValueError, match='reconnect deadline'):
        n3.feedback(sock, deadline=3.0)
    assert timeouts == [2.0]


@pytest.mark.parametrize('last, arrival, error', [(b'N3I\x08', 2, 'Invalid N3'), (b'N3I\x01', 3, 'deadline expired')])
def test_pending_idr_checks_every_request_on_one_deadline(feedback_pair, monkeypatch, last, arrival, error):
    sender, peer = feedback_pair
    peer.sendall(b'N3H\x01N3I\x02' + last)
    now = 0
    waits = []

    def ready(read, write, errors, timeout):
        nonlocal now
        waits.append(timeout)
        now = 1 if len(waits) == 1 else arrival
        return [sender], [], []

    monkeypatch.setattr(n3, 'time', SimpleNamespace(monotonic=lambda: now))
    monkeypatch.setattr(n3, 'select', SimpleNamespace(select=ready))
    monkeypatch.setattr(n3, 'command', lambda *a, **kw: [sys.executable, '-c', 'import time; time.sleep(10)'])
    with pytest.raises(ValueError, match=error):
        n3.send_recovering(lambda timeout: sender, 1)
    assert waits == [3, 2] and sender.fileno() == -1


def test_partial_flv_cannot_extend_picture_deadline(feedback_pair, monkeypatch):
    sender, peer = feedback_pair
    peer.sendall(b'N3H\x01')
    chunks = iter([flv.flv_header(), flv.avc_config(), flv.avc_picture(True, flv.IDR)])
    waits = []
    rd, wr = os.pipe()
    with os.fdopen(rd, 'rb') as source, os.fdopen(wr, 'wb', buffering=0) as writer:
        def ready(read, write, errors, timeout):
            waits.append(timeout)
            writer.write(next(chunks))
            return [source], [], []

        monkeypatch.setattr(n3, 'time', SimpleNamespace(monotonic=lambda: len(waits)))
        monkeypatch.setattr(n3, 'select', SimpleNamespace(select=ready))
        monkeypatch.setattr(n3, 'recovery_encoder', lambda *_: nullcontext(SimpleNamespace(stdout=source)))
        with pytest.raises(ValueError, match='Endurance interrupted after 0 frames .*encoder stalled'):
            n3.send_recovering(lambda timeout: sender, 1, endurance=True)
    assert waits == [3, 2, 1] and peer.recv(1) == b''


def test_endurance_never_reconnects():
    attempts = []

    def disconnect(timeout):
        attempts.append(1)
        raise ConnectionRefusedError('test disconnect')

    with pytest.raises(ValueError, match='Endurance interrupted'):
        n3.send_recovering(disconnect, 18000, endurance=True)
    assert len(attempts) == 1


@pytest.mark.skipif(sys.platform != 'linux', reason='uses nonblocking pipes')
@pytest.mark.parametrize('fault', ['none', 'wrong_count', 'error', 'stall', 'truncated'])
def test_live_decoder_streams_and_reaps_on_failure(monkeypatch, fault):
    frame = (flv.AUD + flv.START + flv.IDR).ljust(256 * 1024, b'X')
    wire = n3.video.frame_au(frame) * 3
    if fault == 'truncated':
        wire = wire[:-1]
    stream = io.BytesIO(wire)
    arrivals, children = [], []
    output = json.dumps({'streams': [dict(codec_name='h264', width=1920, height=1080, has_b_frames=0,
                                         nb_read_frames='2' if fault == 'wrong_count' else '3')]})
    script = (f'import sys; assert len(sys.stdin.buffer.read()) == {len(frame) * 3}; print({output!r})')
    if fault == 'error':
        script += '; print("decode error", file=sys.stderr)'
    if fault == 'stall':
        script = 'import time; time.sleep(30)'
        monkeypatch.setattr(n3.select, 'select', lambda *a: ([], [], []))
    popen = subprocess.Popen

    def probe(cmd, **kwargs):
        assert cmd[0] == 'ffprobe' and '-count_frames' in cmd
        children.append(popen([sys.executable, '-c', script], **kwargs))
        return children[-1]

    monkeypatch.setattr(n3.subprocess, 'Popen', probe)
    if fault == 'none':
        n3.verify_live(stream, 3, arrivals)
        assert len(arrivals) == 3
    else:
        with pytest.raises(ValueError):
            n3.verify_live(stream, 3, arrivals)
    assert len(children) == 1 and children[0].poll() is not None and children[0].stdin.closed


@pytest.mark.skipif(os.getenv('N3_TEST_NVENC') != '1', reason='requires NVIDIA encoder')
def test_recovery_cli(monkeypatch, capsys):
    monkeypatch.setattr(n3.capture, 'PortalCapture', lambda *_a, **_kw: pytest.fail('desktop capture'))
    assert n3.main(['--recovery-test']) == 0
    output = capsys.readouterr().out
    assert 'keyframe request 3' in output and 'PASS  Early IDR and reconnect' in output


def check_frame_numbers(data, count):
    # This sender emits reference pictures in decode order. Multiple slices share one number.
    trace = subprocess.run(['ffmpeg', '-nostdin', '-v', 'info', '-f', 'h264', '-i', 'pipe:0',
                            '-c:v', 'copy', '-bsf:v', 'trace_headers', '-f', 'null', '-'],
                           input=data, stderr=subprocess.PIPE, timeout=15, check=True).stderr
    assert set(re.findall(rb'log2_max_frame_num_minus4\s+\d+ = (\d+)', trace)) == {b'4'}
    assert set(re.findall(rb'gaps_in_frame_num_(?:value_)?allowed_flag\s+\d+ = (\d+)', trace)) == {b'0'}
    packets = trace.split(b'Packet:')[1:]
    units = n3.video.split_aus(bytearray(data), flush=True)
    assert len(packets) == len(units) == count
    keys = []
    for i, (packet, au) in enumerate(zip(packets, units)):
        if n3.video.analyze_au(au)[1]:
            keys.append(i)
        assert keys and keys[0] == 0
        numbers = {int(v) for v in re.findall(rb'\bframe_num\s+\d+ = (\d+)', packet)}
        assert numbers == {(i - keys[-1]) % 256}, f'frame_num discontinuity at picture {i}'
    print(f'{count} pictures, 8-bit frame_num, no gaps allowed, IDRs at {keys}')


@pytest.mark.parametrize('pipewire', [
    pytest.param(False, id='generated', marks=pytest.mark.skipif(
        os.getenv('N3_TEST_NVENC') != '1', reason='requires NVIDIA encoder')),
    pytest.param(True, id='resets', marks=pytest.mark.skipif(
        os.getenv('N3_TEST_PIPEWIRE') != '1', reason='requires private PipeWire and NVENC')),
])
def test_recovery_frame_numbers(monkeypatch, pipewire):
    if pipewire:
        from test_linux_n3_pipewire import generated_monitor

        frames = 30 * n3.FPS
        with generated_monitor(monkeypatch, 'resets', *n3.SIZE) as portal:
            portal.cmd.extend(['--rate-sample', str(frames)])
            try:
                assert portal.start() == n3.SIZE
                sent, sessions, _ = n3.recovery_stream(portal, frames)
            finally:
                portal.stop()
        assert portal.rate_counts[1] == frames and any(stage == 'source' for stage, *_ in portal.capture_gaps)
    else:
        sent, sessions, _ = n3.recovery_stream(None, n3.FRAMES)
    n3.check_recovery(sent, sessions)
    for data, count in sessions:
        check_frame_numbers(data, count)
    units = n3.video.split_aus(bytearray(sessions[-1][0]), flush=True)
    del units[1]
    with pytest.raises(AssertionError, match='frame_num discontinuity at picture 1'):
        check_frame_numbers(b''.join(units), len(units))


@pytest.mark.skipif(sys.platform != 'linux', reason='Linux pipe splicing')
@pytest.mark.parametrize('cut', [1, 257, 767, 768])
def test_desktop_restart_preserves_nv12_boundaries(cut):
    first = bytes([75]) * 768
    second = bytes(range(256)) * 3
    rd, wr = os.pipe()
    sender, receiver = socket.socketpair()
    with os.fdopen(rd, 'rb', buffering=0) as source, os.fdopen(wr, 'wb', buffering=0) as writer, sender, receiver:
        feed = n3.DesktopFeed(SimpleNamespace(size=(32, 16), stdout=source))
        for data, expected in [(first[:cut], first[:cut]), (first[cut:] + second, second)]:
            writer.write(data)
            feed.start(1)
            echo = f'import sys; sys.stdout.buffer.write(sys.stdin.buffer.read({len(expected)}))'
            with subprocess.Popen([sys.executable, '-c', echo], stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc:
                try:
                    assert proc.stdout in feed.wait(sender, proc, time.monotonic() + 3)
                    assert proc.stdout.read() == expected
                finally:
                    proc.stdin.close()
        assert feed.offset == 0


@pytest.mark.skipif(sys.platform != 'linux', reason='Linux pipe splicing')
def test_revoked_share_ends_recovery_without_reopening(feedback_pair, monkeypatch):
    sender, peer = feedback_pair
    peer.sendall(b'N3H\x01')
    script = ("import sys; sys.stdout.buffer.write(b'SGL-PIPEWIRE 32x16\\npartial'); "
              "sys.stderr.write('portal_capture: share revoked\\n'); sys.exit(6)")
    portal = n3.capture.PortalCapture(60, 'unused', command=[sys.executable, '-c', script])
    commands = []

    def encoder(source, frames, *, recovery):
        commands.append((source, frames))
        return [sys.executable, '-c', 'import sys; sys.stdin.buffer.read()']

    monkeypatch.setattr(n3, 'command', encoder)
    try:
        portal.start()
        with pytest.raises(n3.capture.PortalError, match='share revoked'):
            n3.send_recovering(lambda timeout: sender, 1800, portal)
    finally:
        portal.stop()
    assert commands == [(portal, 1800)]
    assert sender.fileno() == -1 and portal.proc.returncode == 6


def test_frame_limit_matches_receiver():
    frame = n3.video.AUD + b'\xf0\x00\x00\x01\x65\x80'
    largest = frame.ljust(1024 * 1024, b'\x80')
    assert n3.receive(io.BytesIO(n3.video.frame_au(largest)), 1) == largest
    for size in (0, len(largest) + 1):
        with pytest.raises(ValueError, match='length'):
            n3.video.frame_au(bytes(size))
        with pytest.raises(ValueError, match='length'):
            n3.receive(io.BytesIO(struct.pack('<I', size)), 1)


@pytest.mark.skipif(sys.platform != 'linux', reason='Linux socket and subprocess cleanup')
@pytest.mark.parametrize('fault', ['disconnect', 'stall', 'missing_encoder'])
def test_failed_session_closes_sender_and_allows_fresh_session(fault, tmp_path):
    frame = n3.video.AUD + b'\xf0\x00\x00\x01\x65\x80'
    cmd = [sys.executable, '-c', f'import sys; sys.stdout.buffer.write({frame!r} * 4)']
    sender, receiver = socket.socketpair()
    with sender, receiver, ThreadPoolExecutor(1) as pool:
        sender.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 4096)
        sender.settimeout(2)
        sender_cmd = [sys.executable, '-c', f'import sys; sys.stdout.buffer.write(({frame!r} + bytes(65536)) * 4)']
        if fault == 'disconnect':
            receiver.settimeout(2)
            sending = pool.submit(n3.video.send_video, sender_cmd, sender)
            with receiver.makefile('rb') as stream:
                packet = n3.video.frame_au(frame + bytes(65536))
                assert stream.read(len(packet)) == packet
            receiver.close()
            with pytest.raises((BrokenPipeError, ConnectionResetError)):
                sending.result(timeout=5)
        elif fault == 'stall':
            sender.settimeout(.2)
            with pytest.raises(TimeoutError):
                n3.video.send_video(sender_cmd, sender)
        else:
            with pytest.raises(FileNotFoundError):
                n3.video.send_video([str(tmp_path / 'absent')], sender)
        assert sender.fileno() == -1

    sender, receiver = socket.socketpair()
    with sender, receiver, receiver.makefile('rb') as stream:
        assert n3.video.send_video(cmd, sender) == 4
        assert n3.receive(stream, 4) == frame * 4


def test_receiver_loss_and_reconnect(tmp_path):
    cc = shutil.which('cc')
    if not cc or sys.platform == 'win32':
        pytest.skip('needs a POSIX C compiler')
    source = n3.ROOT / 'goggles-mods/dist-n3-video0/src'
    exe = tmp_path / 'receiver-gate'
    subprocess.run([cc, '-std=c11', '-Wall', '-I', source, n3.ROOT / 'tests/n3_receiver_gate.c',
                    '-o', exe], check=True, timeout=20)
    subprocess.run([exe], check=True, timeout=5)


def probe_hevc(data, frames):
    """Get independent picture boundaries and keyframe flags from FFprobe."""
    n3.decode(data, frames, 'hevc')
    result = subprocess.check_output(['ffprobe', '-v', 'error', '-f', 'hevc', '-show_entries',
                                      'packet=pos,size,flags', '-of', 'json', 'pipe:0'], input=data, timeout=20)
    packets = json.loads(result)['packets']
    assert len(packets) == frames and 'K' in packets[0]['flags']
    units = [data[int(p['pos']):int(p['pos']) + int(p['size'])] for p in packets]
    assert b''.join(units) == data
    keys = [i for i, p in enumerate(packets) if 'K' in p['flags']]
    assert len(keys) > 1
    return units, keys


def hevc_trial_packets():
    """Use FFprobe boundaries to isolate the receiver from the H.264-only sender."""
    data = subprocess.check_output(n3.codec_trial_command('hevc'), timeout=30)
    assert not n3.video.split_aus(bytearray(data), flush=True)
    units, keys = probe_hevc(data, n3.FRAMES)
    for index in keys[1:]:
        n3.decode(b''.join(units[index:]), len(units) - index, 'hevc')
    print(f'HEVC restart OK at zero-based frames {keys[1:]}. Largest frame {max(map(len, units))} bytes.')
    return units


def build_receiver_test(tmp_path, name, flags=()):
    if sys.platform != 'linux' or not shutil.which('cc'):
        pytest.skip('requires Linux and cc')
    source = n3.ROOT / 'goggles-mods/dist-n3-video0/src'
    exe = tmp_path / name
    subprocess.run(['cc', '-std=gnu11', '-O2', '-Wall', '-I', source, n3.ROOT / 'tests' / f'{name}.c',
                    '-pthread', '-ldl', *flags, '-o', exe], check=True, timeout=30)
    return exe


def test_receiver_frame_ownership(tmp_path):
    exe = build_receiver_test(tmp_path, 'n3_receiver_ownership')
    subprocess.run([exe], check=True, timeout=5)


def test_omx_copy_survives_decoder_reuse(tmp_path):
    exe = build_receiver_test(tmp_path, 'n3_omx_copy')
    frame = bytes(range(256)) * (1920 * 1620 // 256)
    assert subprocess.check_output([exe], input=frame + frame[::-1], timeout=5) == b'2\n'
    assert subprocess.run([exe], input=frame[:-1], timeout=5).returncode == 2
    for fault in ('--hold-return', '--hold-reader'):
        blocked = subprocess.run([exe, fault], input=frame * 4, capture_output=True, timeout=5)
        assert blocked.returncode == 3 and blocked.stderr == b'blocked before picture 4\n'
        assert subprocess.run([exe, fault], input=frame * 3, timeout=5).returncode == 4


def liftoff_clip():
    clip = n3.ROOT / 'work/n3-desktop-clip/DCIM/100MEDIA/DJI_0002.MP4'
    assert clip.is_file() and clip.resolve() == clip
    fields = 'codec_name,width,height,has_b_frames,nb_read_frames,avg_frame_rate,pix_fmt'
    probe = subprocess.check_output(['ffprobe', '-v', 'error', '-protocol_whitelist', 'file', '-f', 'mov',
                                     '-count_frames', '-show_entries', 'stream=' + fields, '-of', 'json', clip], timeout=20)
    n3.check_decode(probe, n3.FRAMES, 'h264', avg_frame_rate=f'{n3.FPS}/1', pix_fmt='yuv420p')
    return clip


def h264_replay():
    if not shutil.which('ffmpeg') or not shutil.which('timeout'):
        pytest.skip('requires FFmpeg and timeout')
    if os.getenv('N3_TEST_LIFTOFF') == '1':
        command = ['timeout', '20', *FF, '-re', '-protocol_whitelist', 'file', '-f', 'mov', '-i', liftoff_clip(),
                   '-map', '0:v:0', '-c:v', 'copy', '-bsf:v', 'h264_mp4toannexb', '-f', 'h264', 'pipe:1']
        return command, n3.FRAMES
    if b'libx264' not in subprocess.check_output([*FF, '-encoders'], timeout=5):
        pytest.skip('requires libx264')
    return x264_command(12), 12


def test_omx_copy_stream(tmp_path, feedback_pair):
    """Linux sender -> local N3 framing -> FFmpeg -> three independent display slots."""
    command, frames = h264_replay()
    exe = build_receiver_test(tmp_path, 'n3_omx_copy')
    sender, peer = feedback_pair
    peer.settimeout(10)
    decode = ['timeout', '25', *FF, '-f', 'h264', '-i', 'pipe:0', '-pix_fmt', 'nv12',
              '-fps_mode', 'passthrough', '-f', 'rawvideo', 'pipe:1']
    with peer.makefile('rb') as stream, ThreadPoolExecutor(1) as pool, \
            subprocess.Popen(decode, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as decoder, \
            subprocess.Popen([exe], stdin=decoder.stdout, stdout=subprocess.PIPE) as display:
        decoder.stdout.close()
        sent = pool.submit(n3.video.send_video, command, sender)
        n3.receive(stream, frames, sink=decoder.stdin.write)
        decoder.stdin.close()
        assert sent.result(timeout=5) == frames
        assert decoder.wait(timeout=10) == 0
        assert display.communicate(timeout=5)[0] == f'{frames}\n'.encode()
        assert display.returncode == 0


def test_bundled_receiver_session(tmp_path):
    exe = build_receiver_test(tmp_path, 'n3_receiver_session')
    subprocess.run([exe], check=True, timeout=5)
    for failure, code in [('loader', 2), ('pipeline', 3)]:
        result = subprocess.run([exe, failure], timeout=5)
        assert result.returncode == code, failure


@pytest.fixture
def receiver_server(tmp_path):
    exe = build_receiver_test(tmp_path, 'n3_receiver_input')
    with socket.socket() as listener:
        listener.bind(('127.0.0.1', 0))
        address = listener.getsockname()
        with subprocess.Popen([exe, 'server'], stdin=listener, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, bufsize=0) as proc:
            listener.close()
            try:
                assert select.select([proc.stderr], [], [], 3)[0]
                assert proc.stderr.readline().startswith(b'listening on ')
                yield proc, address
            finally:
                if proc.poll() is None:
                    proc.kill()


def finish_server(proc, address, *, restore, timeout):
    frames, log = proc.communicate(timeout=timeout)
    assert proc.returncode == 0, log
    assert log.endswith(b'restore requested=%d\n' % restore), log
    with pytest.raises(ConnectionRefusedError):
        socket.create_connection(address, timeout=1).close()
    return frames, log


def test_receiver_server_interrupted_startup(receiver_server, monkeypatch, nm):
    proc, address = receiver_server

    def cancel(*args, **kwargs):
        proc.terminate()
        raise KeyboardInterrupt

    monkeypatch.setattr(n3.video, 'wait_listen', cancel)
    with pytest.raises(KeyboardInterrupt):
        offline_session(nm, monkeypatch, lambda _: pytest.fail('unexpected stream'))
    frames, _ = finish_server(proc, address, restore=False, timeout=2)
    assert not frames and not nm.active
    assert nm.events == ['checkpoint', 'activate', 'stop display', 'launch', 'restore', 'check display', 'rollback']


@pytest.mark.parametrize('stage', ['partial', 'grace'])
def test_receiver_server_interrupt(receiver_server, stage):
    proc, address = receiver_server
    with socket.create_connection(address, timeout=2) as client:
        assert n3.feedback(client) == b'N3H\x01'
        if stage == 'partial':
            client.sendall(struct.pack('<I', 100) + b'cut')
        else:
            client.shutdown(socket.SHUT_WR)
            assert client.recv(1) == b''
        proc.terminate()
    frames, _ = finish_server(proc, address, restore=False, timeout=2)
    assert not frames


@pytest.mark.skipif(os.getenv('N3_TEST_DEADLINES') != '1', reason='real receiver timers up to 60 seconds')
@pytest.mark.parametrize('case', ['no-client', 'delayed', 'silent'])
def test_receiver_server_timeout(receiver_server, case):
    proc, address = receiver_server
    began = time.monotonic()
    if case == 'no-client':
        frames, log = finish_server(proc, address, restore=True, timeout=65)
        assert b'no client within 60000 ms' in log
        assert 59.5 <= time.monotonic() - began < 65
    else:
        if case == 'delayed':
            time.sleep(58)
        with socket.create_connection(address, timeout=2) as client:
            assert n3.feedback(client) == b'N3H\x01'
            start = time.monotonic()
            if case == 'silent':
                client.settimeout(13)
                assert client.recv(1) == b''
                print(f'Idle client closed after {time.monotonic() - start:.3f} s')
                assert 9.9 <= time.monotonic() - start < 13
                start = time.monotonic()
        frames, log = finish_server(proc, address, restore=True, timeout=5)
        assert b'no client within the 3000 ms' in log
        assert 2.9 <= time.monotonic() - start < 5
    print(f'{case} restoration requested after {time.monotonic() - began:.3f} s')
    assert not frames


@pytest.mark.skipif(os.getenv('N3_TEST_DEADLINES') != '1', reason='real three-second reconnect grace')
@pytest.mark.parametrize('delay, missing_pps', [(2.5, False), (3.5, False), (0, True)])
def test_receiver_server_reconnect(receiver_server, monkeypatch, nm, delay, missing_pps):
    proc, address = receiver_server
    data = flv.flv_header() + flv.avc_config() + flv.avc_picture(True, flv.IDR)
    key = flv.AUD + flv.START + flv.SPS + flv.START + flv.PPS + flv.START + flv.IDR
    sockets = []
    frame_checks = []
    disconnected = None

    def encoder(portal, frames, *, recovery):
        stream = data + (flv.avc_picture(False, flv.PSLICE) if frames == 2 else b'')
        if missing_pps and frames == 1:
            stream = flv.flv_header() + flv.avc_picture(True, flv.SPS, flv.IDR)
        return [sys.executable, '-c', f'import sys; sys.stdout.buffer.write({stream!r})']

    def connect(timeout):
        assert nm.active
        if disconnected is not None:
            remaining = max(0, delay - (time.monotonic() - disconnected))
            time.sleep(min(remaining, timeout))
            if remaining >= timeout:
                raise TimeoutError('link unavailable')
        sock = socket.create_connection(address, timeout=timeout)
        sockets.append(sock)
        return sock

    def send(maintain):
        def cut_second_frame():
            nonlocal disconnected
            maintain()
            if len(frame_checks) == 1:
                sockets[0].shutdown(socket.SHUT_WR)
                disconnected = time.monotonic()
            frame_checks.append(time.monotonic())

        return n3.send_recovering(connect, 2, check_session=cut_second_frame)

    monkeypatch.setattr(n3, 'command', encoder)
    result = offline_session(nm, monkeypatch, send)
    assert nm.events[-3:] == ['restore', 'check display', 'rollback'] and not nm.active
    if missing_pps:
        assert result == 1 and len(sockets) == 2
        assert any('H.264 SPS and PPS' in message for message in nm.messages)
    elif delay < 3:
        assert result == 0 and len(sockets) == 2
        print(f'Reconnected and ready to send new keyframe after {frame_checks[-1] - disconnected:.3f} s')
    else:
        assert result == 1 and len(sockets) == 1
        assert any('reconnect deadline expired' in message for message in nm.messages)
    frames, log = finish_server(proc, address, restore=True, timeout=5)
    assert all(sock.fileno() == -1 for sock in sockets)
    assert frames == key * (1 if missing_pps else len(sockets))
    assert b'no client within the 3000 ms' in log


def test_pinned_receiver_length_boundaries(tmp_path):
    """v0.4.2 closes on both lengths that v0.5.0 can skip."""
    exe = build_receiver_test(tmp_path, 'n3_receiver_input')
    key = n3.video.AUD + b'\xf0\x00\x00\x01\x65\x80'
    largest = key.ljust(n3.video.MAX_AU_BYTES, b'\x80')
    for length in (0, len(largest) + 1):
        sender, receiver = socket.socketpair()
        with ThreadPoolExecutor(1) as pool, sender, receiver:
            sender.settimeout(5)
            result = pool.submit(subprocess.run, [exe], stdin=receiver, capture_output=True, check=True, timeout=8)
            assert sender.recv(4, socket.MSG_WAITALL) == b'N3H\x01'
            sender.sendall(n3.video.frame_au(largest) + struct.pack('<I', length))
            closed = result.result()
            assert closed.stdout == largest
            assert f'bad AU length {length}\n'.encode() in closed.stderr


@pytest.mark.skipif(sys.maxsize <= 2**32, reason='requires 64-bit decoder structures')
def test_bundled_receiver_pipeline(tmp_path):
    exe = build_receiver_test(tmp_path, 'n3_receiver_pipeline')
    subprocess.run([exe], check=True, timeout=10)

    # Each run enters the pinned main() and exits the process, including failures after display setup.
    for step in range(1, 67):
        result = subprocess.run([exe, str(step)], capture_output=True, timeout=5)
        assert result.returncode == 3, (step, result.stderr)
        assert b'test:' not in result.stderr, (step, result.stderr)
        assert (b'VIDEO0 enabled' in result.stderr) == (step > 7)

    for mode in ('--smoke-test', '0', '--no-restore-ui'):
        log = subprocess.run([exe, mode], capture_output=True, check=True, timeout=5).stderr
        assert b'VIDEO0 enabled' in log and b'primed 8 frames' in log
        assert (b'SMOKE_TEST_OK' in log) == (mode == '--smoke-test')
        assert log.count(b'test: socket failed') == int(mode != '--smoke-test')
        # Even a failed attempt to start the helper returns zero.
        assert log.count(b'test: restore fork failed') == int(mode == '0')


@pytest.fixture
def stream_receiver(tmp_path, encoder):
    if sys.platform != 'linux' or sys.maxsize <= 2**32:
        pytest.skip('requires 64-bit Linux')
    if encoder.endswith('nvenc') and os.getenv('N3_TEST_NVENC') != '1':
        pytest.skip('set N3_TEST_NVENC=1 to exercise the NVIDIA encoder')
    libs = ['libavcodec', 'libavutil', 'libswscale']
    if not shutil.which('ffmpeg') or not shutil.which('pkg-config') or subprocess.run(
            ['pkg-config', '--exists', *libs]).returncode:
        pytest.skip('requires FFmpeg with development libraries and pkg-config')
    flags = subprocess.check_output(['pkg-config', '--cflags', '--libs', *libs], text=True).split()
    if encoder in ('libx265', 'hevc_nvenc'):
        flags.append('-DN3_TEST_HEVC')
    return build_receiver_test(tmp_path, 'n3_receiver_pipeline', ['-DN3_TEST_STREAM', *flags])


def simulated_receiver(nm, monkeypatch, send, *, fault=None):
    monkeypatch.setattr(net, 'print', lambda text, **kw: nm.messages.append(text), raising=False)
    device = _Recorder(verify_sha=n3.video.RECEIVER_SHA256, dji='stopped' if fault == 'stopped' else 'running')

    def shot(cmd):
        if not nm.active:
            raise ConnectionResetError
        reply = device(cmd)
        if 'setprop dji.glasses_service 0' in cmd:
            nm.events.append('stop display')
        elif 'n3_video0_rx --port' in cmd:
            nm.events.append('launch')
            if fault == 'startup':
                raise ConnectionResetError
        elif 'setprop dji.glasses_service 1' in cmd:
            nm.events.append('restore')
            if fault in ('restore', 'unplug'):
                raise ConnectionResetError
        elif cmd.startswith('sleep 1; getprop'):
            nm.events.append('check display')
        return reply

    def stream(*args, **kwargs):
        nm.events.append('stream')
        return send()

    monkeypatch.setattr(n3.video, 'stream', stream)
    return n3.video.run(one_shot=shot, ffmpeg='ffmpeg', log=nm.messages.append,
                        connector=lambda *a, **kw: pytest.fail('unexpected device connection'))


def offline_session(nm, monkeypatch, send, *, fault=None):
    with net.temporary_address(nm) as (nic, configured, maintain):
        assert nic == 'usb0' and configured()

        def stream():
            assert configured()
            return send(maintain)

        return simulated_receiver(nm, monkeypatch, stream, fault=fault)


@pytest.mark.skipif(sys.platform != 'linux', reason='Linux capture pipe')
@pytest.mark.parametrize('fault', [None, 'cancel', 'partial', 'stall', 'no link', 'startup', 'revoked', 'disconnect',
                                   'interrupt', 'restore', 'stopped', 'rollback'])
def test_offline_session_controller(monkeypatch, nm, fault):
    data = b'SGL-PIPEWIRE 32x16\n' + b'a' * 768 + b'b' * 768
    if fault == 'cancel':
        data = b''
    elif fault in ('partial', 'stall'):
        data = data[:-769]
    script = f'import sys,time; sys.stdout.buffer.write({data!r}); sys.stdout.flush()'
    if fault not in ('cancel', 'partial'):
        script += '; time.sleep(20)'
    portal = n3.capture.PortalCapture(60, 'unused', command=[sys.executable, '-c', script])
    stop = portal.stop

    def stop_capture():
        stop()
        nm.events.append('capture stopped')

    def send(connect, frames, source, *, check_session):
        assert fault != 'revoked'
        assert source is portal and frames == 1 and nm.active
        assert source.stdout.read(768) == b'b' * 768
        check_session()
        if fault == 'disconnect':
            raise ValueError('Receiver reconnect deadline expired')
        if fault == 'interrupt':
            raise KeyboardInterrupt
        return frames

    def receiver(stream):
        def start_stream():
            if fault == 'revoked':
                stop()
            return stream()

        return simulated_receiver(nm, monkeypatch, start_stream, fault=fault)

    def run():
        return n3.run_offline_session(
            portal, 1, lambda timeout: pytest.fail('unexpected socket'),
            network=lambda: nullcontext() if fault == 'no link' else net.temporary_address(nm),
            receiver=receiver)

    monkeypatch.setattr(n3, 'send_recovering', send)
    monkeypatch.setattr(portal, 'stop', stop_capture)
    if fault in ('cancel', 'partial', 'stall'):
        with pytest.raises(n3.capture.PortalError):
            run()
        assert portal.proc.poll() is not None and set(nm.events) == {'capture stopped'}
        return
    if fault == 'no link':
        with pytest.raises(ValueError, match='No simulated network'):
            run()
        assert portal.proc.poll() is not None and nm.events == ['capture stopped']
        return
    if fault == 'rollback':
        nm.rollback = 1
        with pytest.raises(RuntimeError, match='Restoration unconfirmed'):
            run()
    elif fault == 'interrupt':
        with pytest.raises(KeyboardInterrupt):
            run()
    else:
        assert run() == int(fault is not None)
    assert portal.proc.poll() is not None and not nm.active
    assert ('stream' in nm.events) == (fault != 'startup')
    assert nm.events[-2:] == ['capture stopped', 'rollback']
    assert nm.events[nm.events.index('restore'):-2] == (
        ['restore'] if fault == 'restore' else ['restore', 'check display'])


@pytest.mark.parametrize('fault', ['startup', 'disconnect', 'interrupt', 'restore', 'rollback', 'unplug'])
def test_offline_session_failure(nm, monkeypatch, fault):
    def send(maintain):
        if fault == 'interrupt':
            raise KeyboardInterrupt
        if fault == 'unplug':
            nm.GetDeviceByIpIface = lambda name: None
        if fault in ('disconnect', 'unplug'):
            raise ConnectionResetError
        return 60

    expected = nullcontext()
    if fault == 'rollback':
        nm.rollback = 1
        expected = pytest.raises(RuntimeError, match='Restoration unconfirmed.*rollback failure')
    elif fault == 'unplug':
        expected = pytest.raises(RuntimeError, match='Restoration unconfirmed.*could not be verified')
    elif fault == 'interrupt':
        expected = pytest.raises(KeyboardInterrupt)
    with expected:
        assert offline_session(nm, monkeypatch, send, fault=fault) == 1
    events = ['checkpoint', 'activate', 'stop display', 'launch']
    if fault != 'startup':
        events.append('stream')
    events.append('restore')
    lost_display = fault in ('restore', 'unplug')
    if not lost_display:
        events.append('check display')
    assert nm.events == events + ['rollback']
    assert any('off and on' in line for line in nm.messages) == lost_display
    assert ('Original connection and routes verified.' in nm.messages) == (fault not in ('rollback', 'unplug'))


def test_offline_session_rejects_route_conflict_before_startup(nm, monkeypatch):
    nm.routes.append({'dev': 'eth0', 'dst': '192.168.60.0/24'})
    with pytest.raises(ValueError, match='overlaps'):
        offline_session(nm, monkeypatch, lambda maintain: pytest.fail('unexpected video'))
    assert not nm.events and not nm.messages


@pytest.mark.parametrize('expired', [False, True])
def test_offline_session_checkpoint_loss_stops_before_send(nm, monkeypatch, feedback_pair, expired):
    sender, peer = feedback_pair
    peer.settimeout(2)
    peer.sendall(b'N3H\x01')
    data = flv.flv_header() + flv.avc_config() + flv.avc_picture(True, flv.IDR)
    monkeypatch.setattr(n3, 'command', lambda *a, **kw: [
        sys.executable, '-c', f'import sys; sys.stdout.buffer.write({data!r})'])

    def timeout(*args, **kwargs):
        raise TimeoutError('renewal timed out')

    def send(maintain):
        nm.seconds = 90 if expired else 30
        clients = iter([sender])  # No attempt to reconnect after a network check fails.
        return n3.send_recovering(lambda timeout: next(clients), 1, check_session=maintain)

    if expired:
        with pytest.raises(RuntimeError, match='Original connection and routes verified.*Missing checkpoint'):
            offline_session(nm, monkeypatch, send)
        assert nm.events[-2:] == ['expired', 'rollback']
        assert any('off and on' in m for m in nm.messages)
    else:
        nm.CheckpointAdjustRollbackTimeout = timeout
        assert offline_session(nm, monkeypatch, send) == 1
        assert nm.events[-3:] == ['restore', 'check display', 'rollback']
        assert nm.messages[-1] == 'Original connection and routes verified.'
    assert any('Could not renew' in m for m in nm.messages)
    assert not nm.renewals and not nm.active
    assert sender.fileno() == -1 and peer.recv(1) == b''


@pytest.mark.parametrize('encoder', [
    'x264', 'nvenc',
    pytest.param('liftoff_nvenc', marks=pytest.mark.skipif(
        os.getenv('N3_TEST_LIFTOFF') != '1', reason='requires the saved six-second Liftoff clip')),
    pytest.param('pipewire', marks=pytest.mark.skipif(
        os.getenv('N3_TEST_PIPEWIRE') != '1', reason='set N3_TEST_PIPEWIRE=1 for the offline capture session')),
])
def test_automatic_recovery(stream_receiver, monkeypatch, encoder, capsys, nm):
    started = time.clock_gettime(time.CLOCK_BOOTTIME)
    nm.now = lambda: time.clock_gettime(time.CLOCK_BOOTTIME) - started
    long_run = encoder in ('nvenc', 'pipewire') and os.getenv('N3_TEST_ENDURANCE') == '1'
    frames = (120 if long_run else 60) * n3.FPS if encoder != 'x264' else 60
    if encoder == 'liftoff_nvenc':
        # Replay the saved flight as raw capture. Leave one second for discarded encoder input.
        header = "import os,sys; print('SGL-PIPEWIRE 1920x1080', flush=True); os.execvp(sys.argv[1], sys.argv[1:])"
        source = [sys.executable, '-c', header, *FF, '-protocol_whitelist', 'file', '-f', 'mov',
                  '-re', '-readrate_initial_burst', '0.001', '-i', liftoff_clip(), '-map', '0:v:0',
                  '-pix_fmt', 'nv12', '-f', 'rawvideo', 'pipe:1']
        portal = n3.capture.PortalCapture(n3.FPS, 'unused', command=source)
        recovering_video(stream_receiver, monkeypatch, encoder, capsys, nm, n3.FRAMES - n3.FPS, portal)
        assert portal.proc.poll() is not None and portal.stdout.closed
    elif encoder == 'pipewire':
        from test_linux_n3_pipewire import generated_monitor

        with generated_monitor(monkeypatch, 'resets', *n3.SIZE) as portal:
            portal.cmd.extend(['--rate-sample', str(frames + 1)])
            recovering_video(stream_receiver, monkeypatch, encoder, capsys, nm, frames, portal)
        assert portal.proc.poll() is not None and portal.rate_counts[1] == frames + 1
    else:
        recovering_video(stream_receiver, monkeypatch, encoder, capsys, nm, frames)
    assert nm.events == ['checkpoint', 'activate', 'stop display', 'launch', 'stream', 'connect',
                         'connect', 'restore', 'check display', 'rollback']
    assert not nm.active and any('service is running' in line for line in nm.messages)
    assert nm.messages[-1] == 'Original connection and routes verified.'
    if long_run:
        assert len(nm.renewals) >= 3 and nm.now() > 90
    print('Checkpoint renewals (s)', [round(t, 2) for t in nm.renewals])
    print('Simulated session:', ' -> '.join(nm.events))


def recovering_video(stream_receiver, monkeypatch, encoder, capsys, nm, frames, portal=None):
    if encoder == 'x264':
        monkeypatch.setattr(n3.video, 'nvenc_output', lambda: [
            '-c:v', 'libx264', '-preset', 'ultrafast', '-tune', 'zerolatency',
            '-x264-params', 'aud=1:keyint=120:scenecut=0'])

    def session(open_client, run_reader):
        def connect(timeout):
            assert nm.active
            nm.events.append('connect')
            return open_client(timeout)

        if portal:
            def receiver(stream):
                assert portal.size == n3.SIZE and nm.active
                return simulated_receiver(nm, monkeypatch, lambda: run_reader(stream))

            assert n3.run_offline_session(portal, frames, connect, network=lambda: net.temporary_address(nm),
                                          receiver=receiver) == 0
        else:
            def stream(maintain):
                return run_reader(lambda: n3.send_recovering(connect, frames, check_session=maintain))

            assert offline_session(nm, monkeypatch, stream) == 0

    run_recovery(stream_receiver, frames, session)
    output = capsys.readouterr().out
    assert 'code 7' in output and 'keyframe request 4' in output
    print(output.strip())


def send_pipewire_resets(monkeypatch, first, frames):
    from test_linux_n3_pipewire import generated_monitor

    with generated_monitor(monkeypatch, 'resets', *n3.SIZE) as portal:
        portal.cmd.extend(['--rate-sample', str(frames)])
        try:
            assert portal.start() == n3.SIZE
            assert n3.send_recovering(lambda timeout: first, frames, portal, endurance=True) == frames
        finally:
            portal.stop()
    assert portal.proc.poll() is not None
    _, outputs, repeats, _ = portal.rate_counts
    assert outputs == frames and repeats < frames // 2
    return portal.capture_gaps


def x264_command(frames):
    return ['timeout', '-k', '2', '15', 'ffmpeg', '-v', 'error', '-nostdin', *n3.synthetic_input(), '-c:v', 'libx264',
            '-preset', 'ultrafast', '-tune', 'zerolatency', '-x264-params', 'aud=1',
            '-frames:v', str(frames), '-f', 'h264', 'pipe:1']


def reference_nv12(encoded, codec='h264'):
    return subprocess.check_output(['ffmpeg', '-v', 'error', '-f', codec, '-i', 'pipe:0', '-pix_fmt', 'nv12',
                                    '-f', 'rawvideo', 'pipe:1'], input=encoded, timeout=15)


FF = ['ffmpeg', '-nostdin', '-v', 'error', '-xerror']


def framehash_output(pixel_format='nv12'):
    return ['-map', '0:v:0', '-pix_fmt', pixel_format, '-fps_mode', 'passthrough',
            '-flush_packets', '1', '-f', 'framehash', 'pipe:1']


def decoded_hashes(video, codec, pixel_format='nv12'):
    reference = subprocess.check_output([*FF, '-f', codec, '-i', 'pipe:0', *framehash_output(pixel_format)],
                                        input=video, timeout=25)
    return [line.split()[-1] for line in reference.splitlines() if line.startswith(b'0,')]


def test_recovery_packaging_preserves_encoded_pictures():
    """Use the same encode on both sides so rate control cannot hide a packaging error."""
    command, frames = h264_replay()
    raw = subprocess.check_output(command, timeout=25)
    wrapped = subprocess.check_output([*FF, '-r', str(n3.FPS), '-f', 'h264', '-i', 'pipe:0',
                                       '-c:v', 'copy', '-f', 'flv', '-flvflags', 'no_duration_filesize+no_sequence_end',
                                       'pipe:1'], input=raw, timeout=20)
    reader = n3.FlvDemuxer()
    wire = b''.join(n3.recovery_packet(au, first=i == 0) for i, (au, _) in enumerate(reader.feed(wrapped)))
    assert not reader.buf
    received = n3.receive(io.BytesIO(wire), frames)
    expected = decoded_hashes(raw, 'h264')
    assert len(expected) == frames and decoded_hashes(received, 'h264') == expected


@pytest.mark.parametrize('mode,relative', [
    ('--album-clip', 'n3-album/DCIM/100MEDIA/DJI_0001.MP4'),
    ('--desktop-clip', 'n3-desktop-clip/DCIM/100MEDIA/DJI_0002.MP4'),
])
def test_album_clip_preserves_pictures_and_refuses_replacement(tmp_path, monkeypatch, mode, relative):
    if not shutil.which('ffmpeg') or not shutil.which('ffprobe') or not shutil.which('timeout'):
        pytest.skip('requires FFmpeg, FFprobe and timeout')
    if b'libx264' not in subprocess.check_output([*FF, '-encoders'], timeout=5):
        pytest.skip('requires FFmpeg with libx264')
    monkeypatch.setattr(n3, 'ROOT', tmp_path)
    monkeypatch.setattr(n3, 'FRAMES', 12)
    cmd = x264_command(n3.FRAMES)
    cmd[-3:-3] = ['-g', '6']
    events = []
    portal = n3.capture.PortalCapture(60, 'unused')
    monkeypatch.setattr(n3.capture, 'PortalCapture', lambda *a, **kw: portal)
    monkeypatch.setattr(portal, 'start', lambda: events.append('start') or (1920, 1080))
    monkeypatch.setattr(portal, 'stop', lambda: events.append('stop'))

    def capture(source, frames):
        assert source is portal and frames == 12
        events.append('capture')
        return bytearray(subprocess.check_output(cmd, timeout=20))

    monkeypatch.setattr(n3, 'loopback', capture)
    monkeypatch.setattr(n3, 'codec_trial_command', lambda codec: cmd)
    assert n3.main([mode]) == 0
    clip = tmp_path / 'work' / relative
    assert (tmp_path / 'work' / relative.split('/')[0]).stat().st_mode & 0o077 == 0
    data = clip.read_bytes()
    assert data.index(b'moov') < data.index(b'mdat')
    frames = decoded_hashes(data, 'mov')
    assert len(set(frames)) == 12
    assert frames == decoded_hashes(subprocess.check_output(cmd, timeout=20), 'h264')
    assert n3.main([mode]) == 1
    assert events == (['start', 'capture', 'stop'] if mode == '--desktop-clip' else [])
    assert clip.read_bytes() == data


def check_album_restarts(clip, expected):
    # Read the actual MP4 samples. The usual Annex-B filter can supply missing
    # parameter sets from the container and conceal a broken in-band restart.
    probe = json.loads(subprocess.check_output([
        'ffprobe', '-v', 'error', '-select_streams', 'v:0', '-show_entries',
        'stream=nal_length_size:packet=flags,pos,size,pts,duration', '-of', 'json', clip], timeout=10))
    data = clip.read_bytes()
    width = int(probe['streams'][0]['nal_length_size'])
    assert width in (1, 2, 4)
    step = probe['packets'][0]['duration']
    units, keys = [], []
    for index, packet in enumerate(probe['packets']):
        assert step > 0 and packet['duration'] == step and packet['pts'] == index * step
        pos = int(packet['pos'])
        end = pos + int(packet['size'])
        assert 0 <= pos < end <= len(data)
        unit, types = bytearray(), []
        while pos < end:
            size = int.from_bytes(data[pos:pos + width], 'big')
            pos += width
            assert 0 < size <= end - pos
            types.append(data[pos] & 31)
            unit.extend(flv.START)
            unit.extend(data[pos:pos + size])
            pos += size
        assert (5 in types) == ('K' in packet['flags'])
        if 5 in types:
            # Each IDR must carry its own SPS and PPS before the first slice.
            assert 7 in types and 8 in types and types.index(7) < types.index(8) < types.index(5), index
            keys.append(index)
        units.append(unit)
    assert len(units) == len(expected) and len(keys) >= 3 and keys[0] == 0
    # Stop at the next keyframe so FFmpeg cannot borrow its parameter sets.
    for start, end in zip(keys, keys[1:] + [len(units)], strict=True):
        assert decoded_hashes(b''.join(units[start:end]), 'h264') == expected[start:end], start


@pytest.mark.parametrize('encoder', ['x264', 'nvenc'])
def test_recovery_clip_preserves_both_local_sessions(tmp_path, monkeypatch, encoder):
    if not all(shutil.which(cmd) for cmd in ('ffmpeg', 'ffprobe', 'timeout')):
        pytest.skip('requires FFmpeg, FFprobe and timeout')
    if encoder == 'x264':
        if b'libx264' not in subprocess.check_output([*FF, '-encoders'], timeout=5):
            pytest.skip('requires libx264')
        monkeypatch.setattr(n3, 'FRAMES', 60)
        monkeypatch.setattr(n3.video, 'nvenc_output', lambda: [
            '-c:v', 'libx264', '-preset', 'ultrafast', '-tune', 'zerolatency',
            '-x264-params', 'aud=1:keyint=120:scenecut=0'])
    elif os.getenv('N3_TEST_NVENC') != '1':
        pytest.skip('set N3_TEST_NVENC=1 to exercise the NVIDIA encoder')
    monkeypatch.setattr(n3, 'ROOT', tmp_path)
    expected = []
    recover = n3.recovery_stream

    def capture(portal, count, **kwargs):
        assert portal is None and kwargs['interruptions'] == ((15, 30) if encoder == 'x264' else (90, 180))
        result = recover(portal, count, **kwargs)
        for data, _ in result[1]:
            expected.extend(decoded_hashes(data, 'h264'))
        return result

    monkeypatch.setattr(n3, 'recovery_stream', capture)
    assert n3.main(['--recovery-clip']) == 0
    clip = tmp_path / 'work/n3-recovery-clip/DCIM/100MEDIA/DJI_0003.MP4'
    assert len(expected) == n3.FRAMES and decoded_hashes(clip.read_bytes(), 'mov') == expected
    check_album_restarts(clip, expected)
    assert n3.main(['--recovery-clip']) == 1 and len(expected) == n3.FRAMES


def test_recovery_clip_refuses_missing_session(tmp_path, monkeypatch):
    monkeypatch.setattr(n3, 'ROOT', tmp_path)
    monkeypatch.setattr(n3, 'recovery_stream', lambda *a, **kw: (0, [], None))
    assert n3.main(['--recovery-clip']) == 1
    assert not (tmp_path / 'work').exists()


def test_album_clip_discards_failed_validation(tmp_path, monkeypatch):
    monkeypatch.setattr(n3, 'ROOT', tmp_path)
    monkeypatch.setattr(n3, 'check_h264_restart', lambda data: None)

    def run(cmd, **kwargs):
        if cmd[0] == 'ffprobe':
            return subprocess.CompletedProcess(cmd, 0, stdout=b'{"streams":[]}', stderr=b'')
        if cmd[-1] != 'pipe:1':
            n3.Path(cmd[-1]).write_bytes(b'incomplete')
        return subprocess.CompletedProcess(cmd, 0, stdout=b'h264')

    monkeypatch.setattr(subprocess, 'run', run)
    assert n3.main(['--album-clip']) == 1
    assert not list((tmp_path / 'work').iterdir())
    with pytest.raises(SystemExit):
        n3.main(['--album-clip', '--desktop'])


def hevc_command(encoder, frames, gop=None):
    if not shutil.which('ffmpeg') or not shutil.which('ffprobe'):
        pytest.skip('requires FFmpeg and FFprobe')
    if encoder == 'hevc_nvenc':
        if os.getenv('N3_TEST_NVENC') != '1':
            pytest.skip('set N3_TEST_NVENC=1 to exercise the NVIDIA encoder')
        cmd = n3.codec_trial_command('hevc')
        cmd[cmd.index('-frames:v') + 1] = str(frames)
        return cmd
    if b'libx265' not in subprocess.check_output([*FF, '-encoders'], timeout=5):
        pytest.skip('requires FFmpeg with libx265')
    params = 'pools=2:log-level=error'
    if gop:
        params += f':aud=1:open-gop=0:repeat-headers=1:keyint={gop}:scenecut=0'
    return [*FF, *n3.synthetic_input(), '-c:v', encoder, '-preset', 'ultrafast', '-tune', 'zerolatency',
            '-x265-params', params, '-pix_fmt', 'yuv420p', '-bf', '0',
            '-b:v', n3.video.DEFAULT_BITRATE, '-frames:v', str(frames), '-f', 'hevc', 'pipe:1']


def test_hevc_split_and_reconnect():
    key = bytes.fromhex('00000001 460110 000001 400180 000001 420180 000001 440180 000001 280180')
    delta = bytes.fromhex('000001 460130 000001 020180 000001 020140')
    data = key + delta + key
    for cut in range(1, len(data)):
        chunks = iter([data[:cut], data[cut:], b''])
        stream = SimpleNamespace(read=lambda size: next(chunks))
        assert list(hevc.split_aus(stream)) == [key, delta, key]

    def interrupted():
        yield key + delta[:-1]
        raise ConnectionError

    chunks = interrupted()
    pictures = hevc.split_aus(SimpleNamespace(read=lambda size: next(chunks)))
    assert next(pictures) == key
    with pytest.raises(ConnectionError):
        next(pictures)

    packet = n3.video.frame_au(key)
    dependent = n3.video.frame_au(delta)
    for cut in range(1, len(packet)):
        session = hevc.receive(io.BytesIO(packet + packet[:cut]))
        assert next(session) == key
        with pytest.raises(ValueError, match='Truncated'):
            next(session)
    assert list(hevc.receive(io.BytesIO(dependent + packet + dependent))) == [key, delta]
    assert not list(hevc.receive(io.BytesIO(dependent)))


def test_hevc_rejects_bad_frames_even_after_idr():
    aud = bytes.fromhex('00000001 460110')
    vps, sps, pps, idr, delta = [bytes.fromhex('000001 ' + h + '0180') for h in ('40', '42', '44', '26', '02')]
    headers = aud + vps + sps + pps
    key = headers + idr
    invalid = [n3.video.AUD + delta, headers, aud + sps + pps + idr, aud + vps + pps + idr,
               aud + vps + sps + idr, aud + idr, headers + delta, key + idr, key + pps,
               aud + delta[:-1], aud + delta[:-1] + b'\x40', key + aud + delta,
               aud[:-1] + b'\xff' + delta]
    # CRA, forbidden bit, extra layer, invalid or unsupported temporal ID, short and empty NAL.
    for h in ('2a0180', 'a60180', '270180', '260080', '260980', '2601', ''):
        invalid.append(headers + bytes.fromhex('000001 ' + h))
    for bad in invalid:
        stream = io.BytesIO(n3.video.frame_au(key) + n3.video.frame_au(bad))
        session = hevc.receive(stream)
        assert next(session) == key
        with pytest.raises(ValueError):
            next(session)


def test_hevc_frame_limits():
    largest = bytes.fromhex('000001 460130 000001 020180').ljust(n3.video.MAX_AU_BYTES, b'\x80')
    assert list(hevc.split_aus(io.BytesIO(largest * 2))) == [largest, largest]
    assert not list(hevc.receive(io.BytesIO(n3.video.frame_au(largest))))
    for invalid in (largest + b'x', largest + b'x' + largest, b'x' + largest, bytes(len(largest) + 6)):
        with pytest.raises(ValueError):
            list(hevc.split_aus(io.BytesIO(invalid)))
    for size in (0, len(largest) + 1, 0xffffffff):
        with pytest.raises(ValueError, match='length'):
            list(hevc.receive(io.BytesIO(struct.pack('<I', size))))


@pytest.mark.parametrize('encoder,gop', [('libx265', 12), ('hevc_nvenc', n3.video.DEFAULT_GOP)])
def test_hevc_recovery(encoder, gop):
    frames = gop * 3
    cmd = hevc_command(encoder, frames, gop)
    data = subprocess.check_output(cmd, timeout=30)
    expected, keys = probe_hevc(data, frames)
    units = list(hevc.split_aus(io.BytesIO(data)))
    assert units == expected
    assert [i for i, au in enumerate(units) if hevc.is_idr(au)] == keys == [0, gop, 2 * gop]
    packets = [n3.video.frame_au(au) for au in units]
    wire = io.BytesIO(b''.join(packets))
    reference = decoded_hashes(data, 'hevc')
    assert len(reference) == frames
    session = hevc.receive(wire)
    assert next(session) == units[0]
    assert next(session) == units[1]  # Simulate a decoder refusing this reference.
    session.close()
    for start, source in [(gop, wire), (2 * gop, io.BytesIO(b''.join(packets[gop + 1:])))]:
        recovered = list(hevc.receive(source))
        assert recovered == units[start:]
        assert decoded_hashes(b''.join(recovered), 'hevc') == reference[start:]
    print(f'{encoder} matched {frames} frame boundaries and recovered at frames {keys[1:]}')


@pytest.mark.parametrize('encoder,respond', [
    ('libx264', True), ('libx265', True), ('h264_nvenc', True), ('hevc_nvenc', True),
    ('h264_nvenc', False), ('hevc_nvenc', False),
])
def test_requested_idr(tmp_path, stream_receiver, encoder, respond):
    """Keep one encoder through a TCP reconnect and a real receiver request on localhost."""
    gpu = encoder.endswith('nvenc')
    sustained = gpu and respond and os.getenv('N3_TEST_ENDURANCE') == '1'
    frames = 12 + 60 * n3.FPS if sustained else (150 if gpu else 60)
    run_idr_trial(tmp_path, stream_receiver, encoder, respond, frames)


def read_nv12_picture(stream, picture):
    # PortalCapture gives us an unbuffered pipe. A partial picture cannot start an encode.
    remaining = memoryview(picture)
    deadline = time.monotonic() + 3
    while remaining:
        timeout = deadline - time.monotonic()
        if timeout <= 0 or not select.select([stream], [], [], timeout)[0]:
            raise ValueError('PipeWire picture stalled')
        size = stream.readinto(remaining)
        if not size:
            raise ValueError('Incomplete PipeWire picture')
        remaining = remaining[size:]


@pytest.mark.skipif(sys.platform != 'linux', reason='Linux capture pipe')
def test_idr_capture_requires_complete_picture(monkeypatch):
    reader, writer = os.pipe()
    with os.fdopen(reader, 'rb', buffering=0) as stream, os.fdopen(writer, 'wb', buffering=0) as source:
        picture = bytearray(6)
        source.write(b'abcdefghi')
        read_nv12_picture(stream, picture)
        assert picture == b'abcdef'
        source.close()
        with pytest.raises(ValueError, match='Incomplete'):
            read_nv12_picture(stream, picture)
        monkeypatch.setattr(select, 'select', lambda *_: ([], [], []))
        with pytest.raises(ValueError, match='stalled'):
            read_nv12_picture(stream, picture)


def run_idr_trial(tmp_path, stream_receiver, encoder, respond, frames, *, portal=None, watch=None):
    if not shutil.which('ffprobe') or encoder.encode() not in subprocess.check_output([*FF, '-encoders'], timeout=5):
        pytest.skip(f'requires FFprobe and FFmpeg with {encoder}')
    flags = subprocess.check_output(['pkg-config', '--cflags', '--libs', 'libavcodec', 'libavutil'], text=True)
    exe = build_receiver_test(tmp_path, 'n3_idr_encoder', flags.split())
    codec = 'hevc' if encoder in ('libx265', 'hevc_nvenc') else 'h264'
    warmup = 12
    interval = 5 * n3.FPS if encoder.endswith('nvenc') else 20
    raw_size = 1920 * 1080 * 3 // 2
    units = []
    requests = []
    with ExitStack() as stack:
        def launch(cmd, stdin, env=None):
            proc = stack.enter_context(subprocess.Popen(['timeout', '-k', '2', str(frames // n3.FPS + 15), *cmd],
                                                        stdin=stdin, stdout=subprocess.PIPE, env=env))
            stack.callback(proc.terminate)
            return proc

        listener, first, second = [stack.enter_context(socket.socket()) for _ in range(3)]
        listener.bind(('127.0.0.1', 0))
        listener.listen(1)
        for sock in (first, second):
            sock.bind(('127.0.0.1', 0))
            sock.settimeout(3)
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        env = dict(os.environ, N3_FIRST=str(first.getsockname()[1]), N3_SECOND=str(second.getsockname()[1]),
                   N3_AUTO_RECOVERY='1', N3_REFUSAL_INTERVAL=str(interval))
        if portal:
            # Monitor selection must finish before starting the watchdog or encoder timeout.
            portal.cmd.extend(['--rate-sample', str(frames)])
            stack.callback(portal.stop)
            assert portal.start() == n3.SIZE
            raw = bytearray(raw_size)
            print('Capture ready at 1920x1080', flush=True)
        if watch:
            report = stack.enter_context(watch(listener, env))
        else:
            receiver = launch([stream_receiver], listener, env)
        worker = launch([exe, encoder, 'nv12'] if portal else [exe, encoder], subprocess.PIPE)
        packets = hevc.packets(worker.stdout)
        if not portal:
            source = [*FF, *n3.synthetic_input(), '-frames:v', str(frames),
                      '-pix_fmt', 'yuv420p', '-f', 'rawvideo', 'pipe:1']
            generator = launch(source, subprocess.DEVNULL)
        for client, count in ((first, warmup), (second, frames - warmup)):
            client.connect(listener.getsockname())
            assert n3.feedback(client) == b'N3H\x01'
            # Restart the pacing clock on reconnect, after encoder warmup.
            start = time.monotonic()
            for index in range(count):
                if portal:
                    read_nv12_picture(portal.stdout, raw)
                else:
                    raw = generator.stdout.read(raw_size)
                    assert len(raw) == raw_size
                    time.sleep(max(0, start + index / n3.FPS - time.monotonic()))
                force = index == 0
                if select.select([client], [], [], 0)[0]:
                    assert n3.feedback(client) == b'N3I\x04'
                    requests.append(len(units))
                    force = respond
                worker.stdin.write(bytes([force]))
                worker.stdin.write(raw)
                worker.stdin.flush()
                au = next(packets)
                key = hevc.is_idr(au) if codec == 'hevc' else n3.video.analyze_au(au)[1]
                if force or index < n3.video.DEFAULT_GOP:
                    assert key == force
                client.sendall(n3.video.frame_au(au))
                units.append(au)
            client.shutdown(socket.SHUT_WR)
            assert client.recv(1) == b''
        elapsed = time.monotonic() - start
        worker.stdin.close()
        assert worker.wait(timeout=3) == 0
        assert not worker.stdout.read(1)
        if not portal:
            assert generator.wait(timeout=3) == 0
        if not watch:
            assert receiver.wait(timeout=3) == 0
            report = receiver.stdout.read().splitlines()
    *timings, stats = report
    if portal:
        print('Capture stopped. Checking recovered pictures.', flush=True)
    clean, decoded, gated = map(int, stats.split())
    losses = list(range(warmup + 1, frames, interval))
    assert requests and clean == warmup and decoded == frames - gated - len(losses)
    assert len(timings) == len(losses)
    recovered, delays = [], []
    for timing, loss, end in zip(timings, losses, losses[1:] + [frames], strict=True):
        index, refused, displayed, checksum = map(int, timing.split())
        resumed = clean + index
        assert loss < resumed < end and displayed > refused
        assert zlib.adler32(reference_nv12(units[resumed], codec)) == checksum
        n3.decode(b''.join(units[resumed:end]), end - resumed, codec)
        recovered.append(resumed)
        delays.append((displayed - refused) / 1000)
    assert gated == sum(index - loss - 1 for index, loss in zip(recovered, losses, strict=True))
    if respond:
        assert requests == recovered
        assert max(delays) < (n3.video.DEFAULT_GOP - 1) * 1000 / n3.FPS
    else:
        assert recovered == [clean + n3.video.DEFAULT_GOP]
    print(f'{encoder} {"requested" if respond else "periodic"} recovery (ms) {len(delays)} events, '
          f'median {statistics.median(delays):.2f} max {max(delays):.2f}, '
          f'{frames - clean} pictures in {elapsed:.2f} s after reconnect, '
          f'{gated} dependent pictures withheld, {decoded}/{frames} displayed')
    return decoded


def stock_mux(frames):
    # The 0600 network component signals a missing audio stream. Add silence without capturing audio.
    return ['-f', 'lavfi', '-i', f'anullsrc=r=48000:cl=stereo:d={frames / n3.FPS}',
            '-map', '0:v:0', '-map', '1:a:0', '-c:v', 'copy', '-c:a', 'aac',
            '-muxdelay', '0', '-flush_packets', '1', '-f', 'mpegts', 'pipe:1']


def stock_transport(video, codec, frames):
    ts = subprocess.check_output([*FF, '-r', str(n3.FPS), '-f', codec, '-i', 'pipe:0', *stock_mux(frames)],
                                 input=video, timeout=15)
    assert len(ts) > 188 and len(ts) % 188 == 0
    return ts


@pytest.mark.parametrize('encoder', ['x264', 'nvenc', 'libx265', 'hevc_nvenc'])
def test_stock_player_http_candidate(encoder):
    """Host FFmpeg only. Require decoded video while the HTTP response is still open."""
    if sys.platform != 'linux' or not shutil.which('ffmpeg'):
        pytest.skip('requires Linux and FFmpeg')
    if encoder.endswith('nvenc') and os.getenv('N3_TEST_NVENC') != '1':
        pytest.skip('set N3_TEST_NVENC=1 to exercise the NVIDIA encoder')
    frames = 24
    if encoder in ('libx265', 'hevc_nvenc'):
        # HEVC stays in this PC test. The bundled VIDEO0 receiver expects AVC.
        codec = 'hevc'
        cmd = hevc_command(encoder, frames)
    else:
        codec = 'h264'
        cmd = x264_command(frames) if encoder == 'x264' else n3.command(frames=frames)
    video = subprocess.check_output(cmd, timeout=25)
    if codec == 'hevc':
        n3.decode(video, frames, codec)
    ts = stock_transport(video, codec, frames)
    expected = decoded_hashes(video, codec)
    assert len(expected) == frames
    received = []

    class Stream(http.server.BaseHTTPRequestHandler):
        timeout = 10
        protocol_version = 'HTTP/1.1'

        def chunk(self, block):
            self.wfile.write(b'%x\r\n' % len(block) + block + b'\r\n')

        def do_GET(self):
            self.send_response(200)
            self.send_header('Content-Type', 'video/mp2t')
            self.send_header('Transfer-Encoding', 'chunked')
            self.send_header('Connection', 'close')
            self.end_headers()
            self.chunk(ts[:-188])
            # Require a decoded picture before sending the last transport packet.
            received.append(next(line.split()[-1] for line in client.stdout if line.startswith(b'0,')))
            self.chunk(ts[-188:])
            self.chunk(b'')

    with http.server.HTTPServer(('127.0.0.1', 0), Stream) as server:
        server.timeout = 10
        cmd = ['timeout', '-k', '2', '15', *FF, '-threads', '2', '-probesize', '32768', '-analyzeduration', '100000',
               '-seekable', '0', '-i', f'http://127.0.0.1:{server.server_port}/video', *framehash_output(),
               '-map', '0:a:0', '-f', 'null', '-']
        with subprocess.Popen(cmd, stdout=subprocess.PIPE, env={**os.environ, 'no_proxy': '127.0.0.1'}) as client:
            server.handle_request()
            assert received == expected[:1]
            received.extend(line.split()[-1] for line in client.stdout if line.startswith(b'0,'))
            assert client.wait() == 0
    assert received == expected


@pytest.mark.parametrize('encoder', ['x264', 'nvenc'])
@pytest.mark.parametrize('mode, packets, returns, failure', [
    ('single', 1, b'A', None), ('single-missing', 1, b'', 'frame 0 still held'), ('single', 2, b'A', None),
    ('single-close-unverified', 2, b'A', 'driver close unconfirmed'),
    ('single-close-ignored-join', 1, b'A', 'pop reader still active'),
    ('single-copy', 1, b'A', None), ('single-copy', 2, b'A', None),
    ('single-copy-alloc', 1, b'', 'last frame allocation failed'),
    ('single-copy-push', 1, b'', 'last frame push failed'),
    ('single-copy-no-source', 1, b'', 'frame 0 still held'),
    ('single-copy-missing', 1, b'A', 'last frame still held'),
    ('single-copy-error', 1, b'A', 'last frame release failed'),
    ('single-copy-delayed', 1, b'A', None), ('single-copy-reader', 1, b'A', None),
    ('single-copy-blocked', 1, b'A', 'pop reader still active'),
])
def test_single_picture_release(stream_receiver, encoder, mode, packets, returns, failure):
    cmd = x264_command(1) if encoder == 'x264' else n3.command(frames=1)
    encoded = subprocess.check_output(cmd, timeout=20)
    picture, = n3.video.split_aus(bytearray(encoded), flush=True)
    assert n3.video.analyze_au(picture)[1] == 1
    raw = reference_nv12(picture)
    assert len(raw) == 1920 * 1080 * 3 // 2
    with socket.socket() as listener, socket.socket() as client:
        listener.bind(('127.0.0.1', 0))
        listener.listen(1)
        client.bind(('127.0.0.1', 0))
        client.settimeout(4)
        env = dict(os.environ, N3_FIRST=str(client.getsockname()[1]), N3_WATCHDOG_PROGRESS=mode)
        with subprocess.Popen([stream_receiver], stdin=listener, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, env=env) as receiver:
            try:
                client.connect(listener.getsockname())
                assert n3.feedback(client) == b'N3H\x01'
                client.sendall(n3.video.frame_au(picture) * packets)
                # The receiver must submit once even with a second IDR already queued.
                assert select.select([receiver.stdout], [], [], 4)[0]
                assert os.read(receiver.stdout.fileno(), 1) == b'0'
                if packets == 1:
                    client.shutdown(socket.SHUT_WR)
                progress, log = receiver.communicate(timeout=4)
            finally:
                if receiver.poll() is None:
                    receiver.kill()
    assert f'single NV12 checksum {zlib.adler32(raw)}\n'.encode() in log
    assert progress == returns
    assert receiver.returncode == (4 if failure else 0)
    if failure:
        assert f'release unconfirmed: {failure}\n'.encode() in log
    closed = b'mock plane 4 released\nmock close status 0, instance cleared, driver 1\n'
    assert log.count(closed) == int(not failure or mode == 'single-close-ignored-join')
    if mode == 'single':
        assert closed + f'retained NV12 checksum after close {zlib.adler32(raw)}\n'.encode() in log
    else:
        assert b'retained NV12 checksum after close' not in log
    if mode.startswith('single-copy') and returns:
        assert f'independent NV12 checksum {zlib.adler32(raw)}\n'.encode() in log
    else:
        assert b'independent NV12 checksum' not in log
    if mode in ('single-copy-delayed', 'single-copy-reader'):
        assert f'overlapping NV12 checksum {zlib.adler32(raw)}\n'.encode() in log
    else:
        assert b'overlapping NV12 checksum' not in log


@pytest.mark.parametrize('encoder', [
    'x264', 'libx265', 'nvenc', 'hevc_nvenc',
    pytest.param('pipewire', marks=pytest.mark.skipif(
        os.getenv('N3_TEST_PIPEWIRE') != '1', reason='set N3_TEST_PIPEWIRE=1 for isolated PipeWire and NVENC')),
])
def test_n3_stream_loopback(tmp_path, monkeypatch, encoder, stream_receiver):
    exe = stream_receiver
    is_hevc = encoder in ('libx265', 'hevc_nvenc')
    paced = encoder in ('nvenc', 'hevc_nvenc')
    key_interval = n3.video.DEFAULT_GOP if paced else 12
    frames = 30 if encoder in ('x264', 'libx265') else n3.FPS * 30
    if paced:
        cmd = n3.command(frames=frames)
        if is_hevc:
            cmd[cmd.index('-c:v') + 1] = 'hevc_nvenc'
            assert cmd[-3:] == ['-f', 'h264', 'pipe:1']
            cmd[-2] = 'hevc'
    elif encoder == 'x264':
        cmd = x264_command(frames)
    elif encoder == 'libx265':
        cmd = hevc_command(encoder, frames, gop=key_interval)
    if is_hevc:
        monkeypatch.setattr(n3.video, 'split_aus', hevc.split_buffer)

    sent, sample = [], []
    frame_au = n3.video.frame_au
    # Short cases supply a replacement IDR immediately after one gated delta.
    replay = key_interval if paced else 3

    def record(au):
        if paced or is_hevc:
            key = hevc.is_idr(au) if is_hevc else n3.video.analyze_au(au)[1]
            assert key == (len(sent) % key_interval == 0)
        packet = frame_au(au)
        if len(sample) < max(5, replay):
            sample.append(packet)
        sent.append(time.monotonic_ns() // 1000)
        return packet

    monkeypatch.setattr(n3.video, 'frame_au', record)
    with socket.socket() as listener, socket.socket() as first, socket.socket() as second:
        for sock in (listener, first, second):
            sock.bind(('127.0.0.1', 0))
        listener.listen(1)
        env = dict(os.environ, N3_FIRST=str(first.getsockname()[1]), N3_SECOND=str(second.getsockname()[1]))
        if paced:
            env['N3_REPLAY_GOP'] = str(replay)
        trace = tmp_path / 'display.txt'
        with trace.open('w') as output, subprocess.Popen([exe], stdin=listener, stdout=output, env=env) as reader:
            try:
                first.settimeout(8)
                first.connect(listener.getsockname())
                if encoder == 'pipewire':
                    gaps = send_pipewire_resets(monkeypatch, first, frames)
                else:
                    assert first.recv(4, socket.MSG_WAITALL) == b'N3H\x01'
                    assert n3.video.send_video(cmd, first) == frames
                # Reconnect mid-GOP. Reject one submission, recover at an IDR, then cut a packet short.
                second.settimeout(8)
                second.connect(listener.getsockname())
                assert second.recv(4, socket.MSG_WAITALL) == b'N3H\x01'
                second.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                second.sendall(sample[1])
                start = time.monotonic()
                for i in range(replay + 1):
                    if paced:
                        time.sleep(max(0, start + i / n3.FPS - time.monotonic()))
                    second.sendall(sample[i % replay])
                    if i == 1:
                        assert n3.feedback(second) == b'N3I\x04'
                second.sendall(b''.join(sample[1:5]) + sample[1][:9])
                second.shutdown(socket.SHUT_WR)
                assert reader.wait(timeout=8) == 0
            finally:
                if reader.poll() is None:
                    reader.kill()

    rows = [tuple(map(int, line.split())) for line in trace.read_text().splitlines()]
    assert len(rows) == frames + int(paced) and len(sent) == frames
    if paced:
        refused, recovered = rows.pop()
        assert rows[-1][0] < refused < recovered
        fps = (frames - 1) * 1e6 / (rows[-1][0] - rows[0][0])
        intervals = [(b - a) / 1000 for (a, _), (b, _) in zip(rows, rows[1:])]
        worst = intervals.index(max(intervals)) + 1
        print(f'{encoder} displayed {fps:.2f} fps, gaps over 50 ms {sum(g > 50 for g in intervals)}, '
              f'max gap {max(intervals):.2f} ms before frame {worst} '
              f'(sender {(sent[worst] - sent[worst-1]) / 1000:.2f} ms), '
              f'refusal to next IDR display {(recovered - refused) / 1000:.2f} ms')
    if encoder == 'pipewire':
        display = [end / 1e6 for end, _ in rows]
        pauses = [(a, b) for a, b in zip(display, display[1:]) if b - a > .050]
        print('Simulated display gaps over 50 ms', [round((b - a) * 1000) for a, b in pauses])
        # Match by monotonic time, independent of encoder startup and repeated frames.
        source = [end for stage, _, end in gaps if stage == 'source']
        matched = [b for a, b in pauses if any(a < end <= b for end in source)]
        assert len(matched) >= 9, matched
    delays = [(end - start) / 1000 for start, (end, _) in zip(sent, rows, strict=True)]
    assert min(delays) >= 0
    print(f'{encoder} {frames} frames, send to simulated display (ms) median {statistics.median(delays):.2f} '
          f'p95 {statistics.quantiles(delays, n=100, method="inclusive")[94]:.2f} max {max(delays):.2f}')
    raw = reference_nv12(b''.join(p[4:] for p in sample[:5]), 'hevc' if is_hevc else 'h264')
    size = 1920 * 1080 * 3 // 2
    assert len(raw) == 5 * size
    for i, (_, checksum) in enumerate(rows[:5]):
        assert zlib.adler32(raw[i * size:(i + 1) * size]) == checksum


@pytest.mark.parametrize('case', ['keyframe', 'h264', 'hevc'])
def test_bundled_receiver_input(tmp_path, case):
    if case != 'keyframe' and os.getenv('N3_TEST_NVENC') != '1':
        pytest.skip('set N3_TEST_NVENC=1 to exercise the NVIDIA encoder')
    exe = build_receiver_test(tmp_path, 'n3_receiver_input')
    if case == 'hevc':
        units = hevc_trial_packets()
    elif case == 'h264':
        cmd = n3.command()
    else:
        key = n3.video.AUD + b'\xf0\x00\x00\x01\x65\x80'
        delta = key.replace(b'\x65', b'\x41')
        cmd = [sys.executable, '-c', f'import sys; sys.stdout.buffer.write({delta + key + delta!r})']

    sender, receiver = socket.socketpair()
    with ThreadPoolExecutor(1) as pool, sender, receiver:
        sender.settimeout(8)
        reader = pool.submit(subprocess.run, [exe], stdin=receiver, capture_output=True, check=True, timeout=30)
        assert sender.recv(4, socket.MSG_WAITALL) == b'N3H\x01'
        if case == 'hevc':
            for unit in units:
                sender.sendall(n3.video.frame_au(unit))
            sender.shutdown(socket.SHUT_WR)
        else:
            assert n3.video.send_video(cmd, sender) == (n3.FRAMES if case == 'h264' else 3)
        result = reader.result()
    print(result.stderr.decode(), end='')
    data = result.stdout
    if case == 'hevc':
        assert not data and f'gated={n3.FRAMES} '.encode() in result.stderr
    elif case == 'h264':
        n3.decode(data)
        n3.check_h264_restart(data)
    else:
        assert data == key + delta  # The receiver discards the leading delta before the first IDR.
