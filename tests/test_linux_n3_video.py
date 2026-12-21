"""Offline codec and link checks. Only the opt-in synthetic NVENC test needs a GPU."""
import io
import os
import shutil
import socket
import struct
import subprocess
import sys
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


@pytest.mark.skipif(sys.platform != 'linux' or not shutil.which('cc'), reason='requires Linux and cc')
@pytest.mark.parametrize('nvenc', [False, True], ids=['keyframe', 'nvenc'])
def test_bundled_receiver_input(tmp_path, nvenc):
    if nvenc and os.getenv('N3_TEST_NVENC') != '1':
        pytest.skip('set N3_TEST_NVENC=1 to exercise the NVIDIA encoder')
    source = n3.ROOT / 'goggles-mods/dist-n3-video0/src'
    exe = tmp_path / 'receiver-input'
    subprocess.run(['cc', '-std=gnu11', '-O2', '-Wall', '-I', source, n3.ROOT / 'tests/n3_receiver_input.c',
                    '-pthread', '-ldl', '-o', exe], check=True, timeout=30)
    if nvenc:
        cmd = n3.command()
    else:
        key = n3.video.AUD + b'\xf0\x00\x00\x01\x65\x80'
        delta = key.replace(b'\x65', b'\x41')
        cmd = [sys.executable, '-c', f'import sys; sys.stdout.buffer.write({delta + key + delta!r})']

    sender, receiver = socket.socketpair()
    with ThreadPoolExecutor(1) as pool, sender, receiver:
        sender.settimeout(8)
        reader = pool.submit(subprocess.run, [exe], stdin=receiver, stdout=subprocess.PIPE, check=True, timeout=30)
        assert sender.recv(4, socket.MSG_WAITALL) == b'N3H\x01'
        assert n3.video.send_video(cmd, sender) == (n3.FRAMES if nvenc else 3)
        data = reader.result().stdout
    if nvenc:
        n3.decode(data)
        n3.check_h264_restart(data)
    else:
        assert data == key + delta  # The receiver discards the leading delta before the first IDR.
