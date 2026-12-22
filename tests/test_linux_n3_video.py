"""Offline codec and link checks. Only the opt-in synthetic NVENC tests need a GPU."""
import io
import json
import os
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
from contextlib import nullcontext
from types import SimpleNamespace

import pytest
import test_flvdemux as flv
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


def test_decoder_restart_discards_everything_before_next_idr(monkeypatch):
    key = n3.video.AUD + b'\xf0\x00\x00\x01\x65\x80'
    delta = key.replace(b'\x65', b'\x41')
    calls = []
    monkeypatch.setattr(n3, 'FRAMES', 4)
    monkeypatch.setattr(n3, 'decode', lambda data, count: calls.append((data, count)))
    n3.check_h264_restart(key + delta + key + delta)
    assert calls == [(key + delta, 2)]
    with pytest.raises(ValueError, match='keyframe'):
        n3.check_h264_restart(key + delta * 3)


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
        n3.send_recovering(lambda: sender, 5)
    assert sender.fileno() == -1
    assert len(children) == {'bad_version': 0, 'exit': 4, 'stall': 4}.get(fault, 1)
    assert all(child.returncode is not None and child.stdout.closed for child in children)


def test_recovery_sends_before_next_tag_or_eof(feedback_pair, monkeypatch):
    sender, peer = feedback_pair
    data = flv.flv_header() + flv.avc_config() + flv.avc_picture(True, flv.IDR)
    expected = flv.AUD + flv.START + flv.SPS + flv.START + flv.PPS + flv.START + flv.IDR

    def encoder(portal, frames, *, recovery):
        assert recovery
        script = f'import sys, time; sys.stdout.buffer.write({data!r}); sys.stdout.flush()'
        if frames == 2:
            script += '; time.sleep(10)'  # No next tag or EOF until the receiver asks for a restart.
        return [sys.executable, '-c', script]

    monkeypatch.setattr(n3, 'command', encoder)
    peer.settimeout(2)
    peer.sendall(b'N3H\x01')
    with ThreadPoolExecutor(1) as pool, peer.makefile('rb') as stream:
        sent = pool.submit(n3.send_recovering, lambda: sender, 2)
        assert n3.read_frame(stream) == expected
        peer.sendall(b'N3I\x03')
        assert n3.read_frame(stream) == expected
        assert sent.result(timeout=3) == 2


@pytest.mark.parametrize('cut', [True, False])
def test_recovery_rejects_truncated_tag_or_failed_final_exit(feedback_pair, monkeypatch, cut):
    sender, peer = feedback_pair
    peer.sendall(b'N3H\x01')
    data = flv.flv_header() + flv.avc_config() + flv.avc_picture(True, flv.IDR)
    script = f'import sys; sys.stdout.buffer.write({data[:-1] if cut else data!r}); sys.exit({0 if cut else 7})'
    monkeypatch.setattr(n3, 'command', lambda *a, **kw: [sys.executable, '-c', script])
    with pytest.raises(ValueError, match='encoder ended early' if cut else 'failed after the final frame'):
        n3.send_recovering(lambda: sender, 1)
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
        n3.send_recovering(lambda: remote, 5)
    assert remote.closed


def test_recovery_gives_up_after_four_failed_connections(monkeypatch):
    calls = []

    def refused():
        calls.append(1)
        raise ConnectionRefusedError('receiver unavailable')

    monkeypatch.setattr(n3.time, 'sleep', lambda _seconds: None)
    with pytest.raises(ValueError, match='Recovery limit'):
        n3.send_recovering(refused, 10)
    assert len(calls) == 4


def test_endurance_never_reconnects():
    attempts = []

    def disconnect():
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
                    assert proc.stdout in feed.wait(sender, proc)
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
            n3.send_recovering(lambda: sender, 1800, portal)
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


def hevc_trial_packets():
    """Use FFprobe boundaries to isolate the receiver from the H.264-only sender."""
    data = subprocess.check_output(n3.codec_trial_command('hevc'), timeout=30)
    n3.decode(data, n3.FRAMES, 'hevc')
    assert not n3.video.split_aus(bytearray(data), flush=True)
    result = subprocess.check_output(['ffprobe', '-v', 'error', '-f', 'hevc', '-show_entries',
                                      'packet=pos,size,flags', '-of', 'json', 'pipe:0'], input=data, timeout=20)
    packets = json.loads(result)['packets']
    assert len(packets) == n3.FRAMES and 'K' in packets[0]['flags']
    units = [data[int(p['pos']):int(p['pos']) + int(p['size'])] for p in packets]
    assert b''.join(units) == data
    keys = [i for i, p in enumerate(packets) if 'K' in p['flags']]
    assert len(keys) > 1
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
@pytest.mark.parametrize('delay', [2.5, 3.5])
def test_receiver_server_reconnect(receiver_server, monkeypatch, nm, delay):
    proc, address = receiver_server
    data = flv.flv_header() + flv.avc_config() + flv.avc_picture(True, flv.IDR)
    key = flv.AUD + flv.START + flv.SPS + flv.START + flv.PPS + flv.START + flv.IDR
    sockets = []
    frame_checks = []
    disconnected = None

    def encoder(portal, frames, *, recovery):
        stream = data + (flv.avc_picture(False, flv.PSLICE) if frames == 2 else b'')
        return [sys.executable, '-c', f'import sys; sys.stdout.buffer.write({stream!r})']

    def connect():
        assert nm.active
        if disconnected is not None:
            time.sleep(max(0, delay - (time.monotonic() - disconnected)))
        sock = socket.create_connection(address, timeout=1)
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
    if delay < 3:
        assert result == 0 and len(sockets) == 2
        print(f'Reconnected and ready to send new keyframe after {frame_checks[-1] - disconnected:.3f} s')
    else:
        assert result == 1 and len(sockets) == 1
        assert any('Recovery limit' in message for message in nm.messages)
    frames, log = finish_server(proc, address, restore=True, timeout=5)
    assert all(sock.fileno() == -1 for sock in sockets)
    assert frames == key * len(sockets)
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
    subprocess.run([build_receiver_test(tmp_path, 'n3_receiver_pipeline')], check=True, timeout=10)


@pytest.fixture
def stream_receiver(tmp_path, encoder):
    if sys.platform != 'linux' or sys.maxsize <= 2**32:
        pytest.skip('requires 64-bit Linux')
    if encoder == 'nvenc' and os.getenv('N3_TEST_NVENC') != '1':
        pytest.skip('set N3_TEST_NVENC=1 to exercise the NVIDIA encoder')
    libs = ['libavcodec', 'libavutil', 'libswscale']
    if not shutil.which('ffmpeg') or not shutil.which('pkg-config') or subprocess.run(
            ['pkg-config', '--exists', *libs]).returncode:
        pytest.skip('requires FFmpeg with development libraries and pkg-config')
    flags = subprocess.check_output(['pkg-config', '--cflags', '--libs', *libs], text=True).split()
    return build_receiver_test(tmp_path, 'n3_receiver_pipeline', ['-DN3_TEST_STREAM', *flags])


def offline_session(nm, monkeypatch, send, *, fault=None):
    """Keep the simulated USB link active until the host has checked display restoration."""
    # Capture the real helper's desktop approval prompt and rollback result inside the test.
    monkeypatch.setattr(net, 'print', lambda text, **kw: nm.messages.append(text), raising=False)
    device = _Recorder(verify_sha=n3.video.RECEIVER_SHA256)
    with net.temporary_address(nm) as (nic, configured, maintain):
        assert nic == 'usb0' and configured()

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
            assert configured()
            nm.events.append('stream')
            return send(maintain)

        monkeypatch.setattr(n3.video, 'stream', stream)
        return n3.video.run(one_shot=shot, ffmpeg='ffmpeg', log=nm.messages.append,
                            connector=lambda *a, **kw: pytest.fail('unexpected device connection'))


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
        return n3.send_recovering(lambda: next(clients), 1, check_session=maintain)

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


@pytest.mark.parametrize('encoder', ['x264', 'nvenc'])
def test_automatic_recovery(stream_receiver, monkeypatch, encoder, capsys, nm):
    started = time.clock_gettime(time.CLOCK_BOOTTIME)
    nm.now = lambda: time.clock_gettime(time.CLOCK_BOOTTIME) - started
    long_run = encoder == 'nvenc' and os.getenv('N3_TEST_ENDURANCE') == '1'
    frames = (120 if long_run else 60) * n3.FPS if encoder == 'nvenc' else 60

    def send(maintain):
        return recovering_video(stream_receiver, monkeypatch, encoder, capsys, nm, frames, maintain)

    assert offline_session(nm, monkeypatch, send) == 0
    assert nm.events == ['checkpoint', 'activate', 'stop display', 'launch', 'stream', 'connect',
                         'connect', 'restore', 'check display', 'rollback']
    assert not nm.active and any('service is running' in line for line in nm.messages)
    assert nm.messages[-1] == 'Original connection and routes verified.'
    if long_run:
        assert len(nm.renewals) >= 3 and nm.now() > 90
    print('Checkpoint renewals (s)', [round(t, 2) for t in nm.renewals])
    print('Simulated session:', ' -> '.join(nm.events))


def recovering_video(stream_receiver, monkeypatch, encoder, capsys, nm, frames, maintain):
    original = n3.command
    starts = []

    def command(portal, frames, *, recovery):
        assert recovery
        starts.append(frames)
        if len(starts) == 1:
            return [sys.executable, '-c', 'raise SystemExit(7)']
        if encoder == 'nvenc':
            return original(portal, frames, recovery=recovery)
        return ['timeout', '-k', '2', '15', 'ffmpeg', '-v', 'error', '-nostdin', '-re',
                '-readrate_initial_burst', '0.001', *n3.synthetic_input(), '-c:v', 'libx264',
                '-preset', 'ultrafast', '-tune', 'zerolatency', '-x264-params', 'aud=1:keyint=120:scenecut=0',
                '-frames:v', str(frames), '-flush_packets', '1', '-f', 'flv', 'pipe:1']

    monkeypatch.setattr(n3, 'command', command)
    with socket.socket() as listener, socket.socket() as first, socket.socket() as second:
        for sock in (listener, first, second):
            sock.bind(('127.0.0.1', 0))
        listener.listen(1)
        clients = iter((first, second))

        def connect():
            assert nm.active
            nm.events.append('connect')
            sock = next(clients)
            sock.settimeout(2)
            sock.connect(listener.getsockname())
            return sock

        env = dict(os.environ, N3_FIRST=str(first.getsockname()[1]), N3_SECOND=str(second.getsockname()[1]),
                   N3_AUTO_RECOVERY='1')
        with subprocess.Popen([stream_receiver], stdin=listener, stdout=subprocess.PIPE, env=env) as reader:
            try:
                assert n3.send_recovering(connect, frames, check_session=maintain) == frames
                assert reader.wait(timeout=8) == 0
                clean, decoded, gated = map(int, reader.stdout.read().split())
                assert first.fileno() == second.fileno() == -1
            finally:
                if reader.poll() is None:
                    reader.kill()
    assert len(starts) == 4 and starts[:2] == [frames, frames]
    assert clean <= frames - starts[2]  # A successful TCP write can still be in flight at disconnect.
    assert decoded - clean + gated + 1 == starts[2]  # One deliberate decoder refusal.
    output = capsys.readouterr().out
    assert 'code 7' in output and 'keyframe request 4' in output
    print(f'{decoded}/{frames} displayed, {gated} waiting for IDR, 1 rejected, {frames - starts[2] - clean} in flight')
    return decoded


def send_pipewire_resets(monkeypatch, first, frames):
    from test_linux_n3_pipewire import generated_monitor

    with generated_monitor(monkeypatch, 'resets', *n3.SIZE) as portal:
        portal.cmd.extend(['--rate-sample', str(frames)])
        try:
            assert portal.start() == n3.SIZE
            assert n3.send_recovering(lambda: first, frames, portal, endurance=True) == frames
        finally:
            portal.stop()
    assert portal.proc.poll() is not None
    _, outputs, repeats, _ = portal.rate_counts
    assert outputs == frames and repeats < frames // 2
    return portal.capture_gaps


@pytest.mark.parametrize('encoder', [
    'x264', 'nvenc',
    pytest.param('pipewire', marks=pytest.mark.skipif(
        os.getenv('N3_TEST_PIPEWIRE') != '1', reason='set N3_TEST_PIPEWIRE=1 for isolated PipeWire and NVENC')),
])
def test_n3_stream_loopback(tmp_path, monkeypatch, encoder, stream_receiver):
    exe = stream_receiver
    frames = n3.FPS * 30
    if encoder == 'nvenc':
        cmd = n3.command(frames=frames)
    elif encoder == 'x264':
        frames = 30
        cmd = ['timeout', '-k', '2', '15', 'ffmpeg', '-v', 'error', '-nostdin', *n3.synthetic_input(), '-c:v', 'libx264',
               '-preset', 'ultrafast', '-tune', 'zerolatency', '-x264-params', 'aud=1',
               '-frames:v', str(frames), '-f', 'h264', 'pipe:1']

    sent, sample = [], []
    frame_au = n3.video.frame_au

    def record(au):
        packet = frame_au(au)
        if len(sample) < 5:
            sample.append(packet)
        sent.append(time.monotonic_ns() // 1000)
        return packet

    monkeypatch.setattr(n3.video, 'frame_au', record)
    with socket.socket() as listener, socket.socket() as first, socket.socket() as second:
        for sock in (listener, first, second):
            sock.bind(('127.0.0.1', 0))
        listener.listen(1)
        env = dict(os.environ, N3_FIRST=str(first.getsockname()[1]), N3_SECOND=str(second.getsockname()[1]))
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
                second.sendall(sample[1] + b''.join(sample[:3]))
                assert second.recv(4, socket.MSG_WAITALL) == b'N3I\x04'
                second.sendall(b''.join(sample) + sample[1][:9])
                second.shutdown(socket.SHUT_WR)
                assert reader.wait(timeout=8) == 0
            finally:
                if reader.poll() is None:
                    reader.kill()

    rows = [tuple(map(int, line.split())) for line in trace.read_text().splitlines()]
    assert len(rows) == len(sent) == frames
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
    raw = subprocess.run(['ffmpeg', '-v', 'error', '-f', 'h264', '-i', 'pipe:0', '-pix_fmt', 'nv12',
                          '-f', 'rawvideo', 'pipe:1'], input=b''.join(p[4:] for p in sample),
                         stdout=subprocess.PIPE, check=True, timeout=15).stdout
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
