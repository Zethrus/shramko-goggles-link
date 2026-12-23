"""Opt in to run the archived 0600 FFmpeg client under QEMU, never on a device."""
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from test_linux_n3_archive import _system_image
from test_linux_n3_video import FF, decoded_hashes, liftoff_clip, stock_mux, stock_transport, x264_command

from linux import n3_linux as n3


def _extract_runtime(image, system):
    # Pin the names, lengths and bytes again after debugfs, before linking or running anything.
    digest = hashlib.sha256()
    for name in ('bin/linker64', 'lib64/ld-android.so', 'lib64/libc++.so', 'lib64/libc.so',
                 'lib64/libdl.so', 'lib64/libffmpeg4.so', 'lib64/liblog.so', 'lib64/libm.so'):
        data = subprocess.check_output(['debugfs', '-R', f'cat /{name}', image], stderr=subprocess.DEVNULL)
        digest.update(f'{name}\n{len(data)}\n'.encode())
        digest.update(data)
        path = system / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    if digest.hexdigest() != '48a622ef103a6d781eaa70a7de745e64e37ea462ef0b40e7a5e9b193b6ae7258':
        raise ValueError('unexpected 0600 runtime')
    (system / 'bin/linker64').chmod(0o755)


def test_reject_incomplete_runtime(tmp_path, monkeypatch):
    monkeypatch.setattr(subprocess, 'check_output', lambda *args, **kwargs: b'')
    with pytest.raises(ValueError, match='unexpected 0600 runtime'):
        _extract_runtime('missing.img', tmp_path)
    assert not (tmp_path / 'bin/linker64').stat().st_mode & 0o111


@pytest.fixture(scope='module')
def android_reader():
    if os.getenv('N3_TEST_ANDROID_0600') != '1':
        pytest.skip('opt in with N3_TEST_ANDROID_0600=1 and N3_FIRMWARE_ARCHIVE')
    if sys.platform != 'linux' or os.getuid() == 0 or sys.flags.optimize:
        pytest.fail('requires unprivileged Linux with Python assertions enabled')
    archive = os.getenv('N3_FIRMWARE_ARCHIVE')
    if not archive:
        pytest.fail('set N3_FIRMWARE_ARCHIVE to the pinned 0600 update or Assistant cache')
    ndk = Path(os.getenv('ANDROID_NDK_HOME', Path.home() / 'Android/Sdk/ndk/26.1.10909125'))
    cc = ndk / 'toolchains/llvm/prebuilt/linux-x86_64/bin/aarch64-linux-android28-clang'
    qemu = shutil.which('qemu-aarch64-static')
    assert cc.is_file() and qemu and shutil.which('bwrap'), 'requires Android NDK, qemu-aarch64-static and bubblewrap'
    with tempfile.TemporaryDirectory() as folder:
        image = Path(folder) / 'system.img'
        if _system_image(Path(archive), image) != '0600':
            pytest.fail('requires the pinned N3 0600 archive')
        root = Path(folder) / 'root'
        _extract_runtime(image, root / 'system')
        for name in ('dev', 'proc', 'tmp'):
            (root / name).mkdir()
        (root / 'qemu').touch()
        subprocess.run([cc, '-std=c11', '-O2', '-Wall', '-Wextra', '-Werror', Path(__file__).with_name('n3_stock_http.c'),
                        '-L', root / 'system/lib64', '-lffmpeg4', '-o', root / 'reader'], check=True, timeout=30)
        yield ['timeout', '-k', '2', '120', 'bwrap', '--unshare-all', '--unshare-user', '--disable-userns',
               '--die-with-parent', '--new-session', '--clearenv', '--cap-drop', 'ALL', '--ro-bind', root, '/',
               '--ro-bind', qemu, '/qemu', '--proc', '/proc', '--dev', '/dev', '--tmpfs', '/tmp',
               '--chdir', '/', '/qemu', '/reader']


@pytest.mark.parametrize('source', ['x264', 'nvenc'])
def test_0600_http_decode(android_reader, source):
    if source == 'nvenc' and os.getenv('N3_TEST_NVENC') != '1':
        pytest.skip('requires the NVIDIA encoder')
    frames = n3.FPS
    cmd = x264_command(frames) if source == 'x264' else n3.command(frames=frames)
    video = subprocess.check_output(cmd, timeout=25)
    ts = stock_transport(video, 'h264', frames)
    expected = decoded_hashes(video, 'h264', 'yuv420p')
    assert len(expected) == frames
    cut = len(ts) // (2 * 188) * 188
    if source == 'x264':
        # The pinned decoder can return normal EOF on a broken connection. Compare every frame on retry.
        broken = subprocess.run([*android_reader, '--interrupt'], input=ts[:cut], capture_output=True, check=True)
        partial = broken.stdout.splitlines()
        assert 0 < len(partial) < frames and partial[0] == expected[0]
    ready = threading.Event()

    def feed():
        # Keep the HTTP response open and the second half unavailable until the first picture matches.
        with client.stdin:
            client.stdin.write(ts[:cut])
            client.stdin.flush()
            assert ready.wait(10), 'no matching picture before the second half'
            client.stdin.write(ts[cut:])

    with (subprocess.Popen(android_reader, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as client,
          ThreadPoolExecutor(1) as pool):
        writer = pool.submit(feed)
        first = client.stdout.readline().strip()
        if first == expected[0]:
            ready.set()
        received = [first, *client.stdout.read().splitlines()]
        writer.result()
        assert client.wait() == 0
    assert received == expected


@pytest.mark.skipif(os.getenv('N3_TEST_LIFTOFF') != '1', reason='requires the saved six-second Liftoff clip')
def test_0600_http_paced_liftoff(android_reader):
    clip = liftoff_clip()
    expected = decoded_hashes(clip.read_bytes(), 'mov', 'yuv420p')
    assert len(expected) == n3.FRAMES
    cmd = ['timeout', '-k', '2', '120', *FF, '-re', '-readrate_initial_burst', '0.001',
           '-protocol_whitelist', 'file', '-f', 'mov', '-i', clip, *stock_mux(n3.FRAMES)]
    with (subprocess.Popen(cmd, stdout=subprocess.PIPE) as sender,
          subprocess.Popen(android_reader, stdin=sender.stdout, stdout=subprocess.PIPE) as client):
        sender.stdout.close()
        assert client.stdout.readline().strip() == expected[0]
        assert sender.poll() is None, 'sender already ended before the first picture'
        assert client.stdout.read().splitlines() == expected[1:]
        assert client.wait() == sender.wait() == 0


def test_0600_http_requires_both_tracks(android_reader):
    video = subprocess.check_output(x264_command(24), timeout=25)
    ts = subprocess.check_output([*FF, '-r', str(n3.FPS), '-f', 'h264', '-i', 'pipe:0',
                                  '-c:v', 'copy', '-an', '-f', 'mpegts', 'pipe:1'], input=video, timeout=15)
    result = subprocess.run(android_reader, input=ts, stdout=subprocess.PIPE)
    assert result.returncode == 4 and not result.stdout
