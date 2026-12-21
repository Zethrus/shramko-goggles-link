"""Offline codec and link checks. Only the opt-in synthetic NVENC tests need a GPU."""
import io
import json
import os
import shutil
import socket
import statistics
import struct
import subprocess
import sys
import time
import zlib
from concurrent.futures import ThreadPoolExecutor

import pytest

from linux import n3_linux as n3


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
    subprocess.run([build_receiver_test(tmp_path, 'n3_receiver_session')], check=True, timeout=5)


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


@pytest.mark.skipif(sys.platform != 'linux' or sys.maxsize <= 2**32, reason='requires 64-bit Linux')
@pytest.mark.parametrize('encoder', ['x264', 'nvenc'])
def test_n3_stream_loopback(tmp_path, monkeypatch, encoder):
    if encoder == 'nvenc' and os.getenv('N3_TEST_NVENC') != '1':
        pytest.skip('set N3_TEST_NVENC=1 to exercise the NVIDIA encoder')
    libs = ['libavcodec', 'libavutil', 'libswscale']
    if not shutil.which('ffmpeg') or not shutil.which('pkg-config') or subprocess.run(
            ['pkg-config', '--exists', *libs]).returncode:
        pytest.skip('requires FFmpeg with development libraries and pkg-config')
    flags = subprocess.check_output(['pkg-config', '--cflags', '--libs', *libs], text=True).split()
    exe = build_receiver_test(tmp_path, 'n3_receiver_pipeline', ['-DN3_TEST_STREAM', *flags])
    if encoder == 'nvenc':
        frames = n3.FPS * 30
        cmd = n3.command(frames=frames)
    else:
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
