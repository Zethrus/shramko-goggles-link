"""Exercise the N3 watchdog on the PC. Loopback only, no desktop capture or device commands."""
import os
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager

import pytest

from linux import n3_linux as n3
from n3_display_watchdog import supervise
from n3_loopback import run_recovery
from test_linux_n3_video import build_receiver_test, stream_receiver as stream_receiver, x264_command

pytestmark = pytest.mark.skipif(sys.platform != 'linux', reason='Linux pipe and signal simulation')


class Display:
    def __init__(self):
        self.lock = threading.Lock()
        self.state = 'running'
        self.attempts = 0
        self.child = None
        self.started = threading.Event()

    def status(self):
        return self.state

    def stop(self):
        assert self.lock.locked() and self.state == 'running'
        self.state = 'stopped'

    def restart(self):
        assert self.lock.locked()
        assert self.child is None or self.child.returncode is not None
        self.attempts += 1
        self.state = 'running'

    def launch(self, *cmd, stdin=subprocess.DEVNULL, env=None, stderr=None):
        assert self.lock.locked() and self.state == 'stopped'
        self.child = subprocess.Popen(cmd, stdin=stdin, stdout=subprocess.PIPE, env=env, stderr=stderr)
        self.started.set()
        return self.child


@contextmanager
def link():
    reader, writer = os.pipe()
    with os.fdopen(reader, 'rb', buffering=0) as host, os.fdopen(writer, 'wb', buffering=0) as pc:
        yield host, pc


def test_watchdog_covers_receiver_exits(tmp_path):
    pipeline = build_receiver_test(tmp_path, 'n3_receiver_pipeline')
    session = build_receiver_test(tmp_path, 'n3_receiver_session')
    display = Display()
    cases = [(session, 'loader', 2), (pipeline, '--smoke-test', 0), (pipeline, '0', 0)]
    cases.extend((pipeline, str(step), 3) for step in range(1, 67))
    for number, (exe, mode, code) in enumerate(cases, 1):
        with link() as (host, pc):
            pc.write(b'L')
            reason = supervise(display, host, lambda: display.launch(exe, mode), startup=3, idle=1)
        assert reason == 'receiver exited' and display.child.returncode == code, mode
        assert display.state == 'running' and display.attempts == number


def test_watchdog_drains_returns_after_exit():
    display = Display()
    counts = []

    def launch():
        child = display.launch(sys.executable, '-I', '-c', 'import os; os.write(1, b"...")')
        assert child.wait(timeout=2) == 0
        return child

    with link() as (host, pc):
        pc.write(b'L')
        assert supervise(display, host, launch, startup=3, idle=1, on_progress=counts.append) == 'receiver exited'
    assert sum(counts) == 3


@pytest.mark.parametrize('fault', ['link lost', 'startup timeout', 'stop failed', 'launch failed'])
def test_watchdog_before_receiver(fault):
    display = Display()

    def launch():
        assert fault == 'launch failed'
        raise OSError('launch failed')

    with link() as (host, pc):
        if fault == 'link lost':
            pc.close()
        elif fault == 'launch failed':
            pc.write(b'L')
        elif fault == 'stop failed':
            def lost_reply():
                display.state = 'stopped'
                raise OSError('stop failed')
            display.stop = lost_reply
        if fault.endswith('failed'):
            with pytest.raises(OSError, match=fault):
                supervise(display, host, launch, startup=1, idle=1)
        else:
            assert supervise(display, host, launch, startup=0.05, idle=1) == fault
    assert display.attempts == 1 and display.state == 'running'


def test_watchdog_requires_stop_confirmation():
    display = Display()
    display.stop = lambda: None
    with link() as (host, pc):
        pc.write(b'L')
        assert supervise(display, host, None, startup=1, idle=1) == 'stop unconfirmed'
    assert display.child is None and display.state == 'running' and not display.attempts


@pytest.mark.parametrize('event', ['stop', 'link lost', 'PC crash', 'receiver killed',
                                  'startup timeout', 'frames stalled', 'invalid progress'])
def test_watchdog_independent_processes(event):
    display = Display()
    sender = """import os, signal
os.write(1, b'L')
if os.read(0, 1) == b'S':
    os.write(1, b'S')
else:
    os.close(1)
signal.pause()
"""
    receiver = """import os, signal, sys, time
signal.signal(signal.SIGTERM, signal.SIG_IGN)
if sys.argv[1] == 'invalid progress':
    os.write(1, b'?')
elif sys.argv[1] != 'startup timeout':
    for _ in range(12):
        os.write(1, b'.')
        time.sleep(0.05)
signal.pause()
"""

    def launch():
        return display.launch(sys.executable, '-I', '-c', receiver, event)

    with subprocess.Popen([sys.executable, '-I', '-c', sender], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, bufsize=0) as pc:
        try:
            with ThreadPoolExecutor(1) as pool:
                start = time.monotonic()
                task = pool.submit(supervise, display, pc.stdout, launch, startup=1, idle=0.2)
                assert display.started.wait(2)
                if event == 'PC crash':
                    pc.kill()
                elif event == 'receiver killed':
                    display.child.kill()
                elif event in ('stop', 'link lost'):
                    pc.stdin.write(b'S' if event == 'stop' else b'X')
                reason = task.result(timeout=4)
            expected = {'receiver killed': 'receiver exited', 'PC crash': 'link lost'}
            assert reason == expected.get(event, event)
            if event != 'PC crash':
                assert pc.poll() is None
            if event in ('startup timeout', 'frames stalled'):
                assert display.child.returncode == -signal.SIGKILL
            if event == 'frames stalled':
                assert time.monotonic() - start >= 0.55 + 0.2 + 0.25
            assert display.attempts == 1 and display.state == 'running'
        finally:
            if pc.poll() is None:
                pc.kill()


@pytest.mark.parametrize('fault', ['retry', 'lost reply', 'never starts', 'no status', 'restart failed',
                                  'status failed'])
def test_watchdog_recovery_checks(fault):
    display = Display()
    restart = display.restart
    status = display.status

    def check():
        if fault == 'status failed' and display.attempts:
            raise OSError('no service reply')
        return status()

    display.status = check

    def attempt():
        if fault == 'restart failed':
            display.attempts += 1
            raise OSError('simulated request failed')
        restart()
        if fault == 'never starts' or (fault == 'retry' and display.attempts == 1):
            display.state = 'stopped'
        if fault == 'lost reply':
            raise OSError('acknowledgement lost')
        if fault == 'no status':
            display.state = ''

    display.restart = attempt
    with link() as (host, pc):
        pc.close()
        if fault in ('never starts', 'no status', 'restart failed', 'status failed'):
            with pytest.raises(RuntimeError, match='recovery unconfirmed'):
                supervise(display, host, None, startup=1, idle=1)
            with pytest.raises(RuntimeError, match='initial display state unconfirmed'):
                supervise(display, host, None, startup=1, idle=1)
            assert display.attempts == 3
        else:
            assert supervise(display, host, None, startup=1, idle=1) == 'link lost'
            assert display.attempts == (2 if fault == 'retry' else 1)


def test_watchdog_rejects_overlap_and_ignores_old_pipe():
    display = Display()
    restart = display.restart
    with link() as (old, first), link() as (host, pc):
        def retry_during_recovery():
            with pytest.raises(RuntimeError, match='busy'):
                supervise(display, host, None, startup=1, idle=1)
            restart()

        display.restart = retry_during_recovery
        assert supervise(display, old, None, startup=0.05, idle=1) == 'startup timeout'
        first.write(b'LS')
        display.restart = restart
        pc.write(b'LS')
        def launch():
            return display.launch(sys.executable, '-I', '-c', 'import signal; signal.pause()')

        assert supervise(display, host, launch, startup=1, idle=1) == 'stop'
        assert old.read(2) == b'LS'
        assert display.attempts == 2 and display.state == 'running'


@pytest.mark.parametrize('encoder', ['x264', 'nvenc'])
@pytest.mark.parametrize('fault, expected', [
    ('before IDR', 'startup timeout'), ('partial frame', 'frames stalled'),
    ('frozen receiver', 'frames stalled'), ('lost host', 'link lost'),
    ('held display', 'frames stalled'), ('reconnect', 'stop'),
    ('no reconnect', 'frames stalled'), ('steady', 'stop'),
])
def test_watchdog_h264(stream_receiver, encoder, fault, expected, capfd):
    cmd = n3.command(frames=5) if encoder == 'nvenc' else x264_command(5)
    data = subprocess.check_output(cmd, timeout=20)
    units = n3.video.split_aus(bytearray(data), flush=True)
    assert [n3.video.analyze_au(unit)[1] for unit in units] == [1, 0, 0, 0, 0]
    packets = [n3.video.frame_au(unit) for unit in units]
    display = Display()
    returned = threading.Semaphore(0)
    idle = 4 if fault in ('reconnect', 'no reconnect') else 0.8

    def expect_frames(count):
        for _ in range(count):
            assert returned.acquire(timeout=2), 'missing display callback'
        assert display.state == 'stopped' and not display.attempts

    with link() as (host, pc), socket.socket() as listener, socket.socket() as first, socket.socket() as second:
        for sock in (listener, first, second):
            sock.bind(('127.0.0.1', 0))
            sock.settimeout(3)
        listener.setblocking(True)
        listener.listen(1)
        address = listener.getsockname()
        env = dict(os.environ, N3_FIRST=str(first.getsockname()[1]), N3_SECOND=str(second.getsockname()[1]),
                   N3_WATCHDOG_PROGRESS='1')
        env.pop('N3_AUTO_RECOVERY', None)

        def launch():
            return display.launch(stream_receiver, stdin=listener, env=env)

        with ThreadPoolExecutor(1) as pool:
            pc.write(b'L')
            task = pool.submit(supervise, display, host, launch, startup=1.5, idle=idle,
                               on_progress=returned.release)
            assert display.started.wait(2)
            listener.close()
            first.connect(address)
            assert n3.feedback(first) == b'N3H\x01'
            if fault == 'before IDR':
                # Traffic and keyframe requests must not keep a blank screen alive.
                first.sendall(packets[1])
                time.sleep(0.6)
                first.sendall(packets[1])
                assert n3.feedback(first)[:3] == b'N3I'
            elif fault == 'steady':
                # Outlast the original idle deadline, renewing only through returned frames.
                for index, packet in enumerate(packets):
                    if index:
                        time.sleep(0.25)
                    first.sendall(packet)
                    expect_frames(1)
                pc.write(b'S')
            else:
                first.sendall(b''.join(packets))
                expect_frames(5)
                if fault == 'partial frame':
                    first.sendall(packets[0][:9])
                elif fault == 'frozen receiver':
                    display.child.send_signal(signal.SIGSTOP)
                elif fault == 'lost host':
                    pc.close()
                elif fault == 'no reconnect':
                    first.shutdown(socket.SHUT_WR)
                else:
                    first.shutdown(socket.SHUT_WR)
                    if fault == 'reconnect':
                        time.sleep(2.5)
                    second.connect(address)
                    assert n3.feedback(second) == b'N3H\x01'
                    # Same refusal and IDR replay as the loopback test, with three held display slots.
                    second.sendall(packets[1] + b''.join(packets[:3]))
                    assert n3.feedback(second) == b'N3I\x04'
                    expect_frames(1)
                    second.sendall(b''.join(packets[:4]))
                    if fault == 'reconnect':
                        second.sendall(packets[4])
                        expect_frames(2)
                        pc.write(b'S')
            assert task.result(timeout=5) == expected
        assert not returned.acquire(blocking=False)
        if fault in ('held display', 'reconnect'):
            assert 'dec=10 push=9 pop=6' in capfd.readouterr().err
        assert display.child.returncode == (-signal.SIGKILL if fault == 'frozen receiver' else -signal.SIGTERM)
        assert display.state == 'running' and display.attempts == 1
        with pytest.raises(ConnectionRefusedError):
            socket.create_connection(address, timeout=1).close()


@pytest.mark.skipif(os.getenv('N3_TEST_WATCHDOG_SESSION') != '1',
                    reason='requires private PipeWire, NVENC and NetworkManager namespaces')
@pytest.mark.parametrize('encoder', ['pipewire'])
@pytest.mark.parametrize('freeze', [False, True], ids=['recover', 'freeze'])
def test_watchdog_session(stream_receiver, monkeypatch, freeze):
    from test_linux_n3_pipewire import generated_monitor

    display = Display()
    long_run = os.getenv('N3_TEST_ENDURANCE') == '1'
    frames = (105 if long_run else 6) * n3.FPS
    timeouts = []
    returned = 0
    frozen = False

    def progress(count):
        nonlocal returned
        returned += count

    def watch(listener, env, send):
        with link() as (host, pc), tempfile.TemporaryFile() as log, ThreadPoolExecutor(1) as pool:
            def launch():
                return display.launch(stream_receiver, stdin=listener, env=dict(env, N3_WATCHDOG_PROGRESS='1'),
                                      stderr=log)

            pc.write(b'L')
            task = pool.submit(supervise, display, host, launch, startup=10, idle=4, on_progress=progress)
            try:
                assert display.started.wait(3)
                assert send() == frames
                assert task.result(timeout=8) == 'receiver exited'
                log.seek(0)
                lines = log.read().splitlines()
                assert display.child.returncode == 0, lines[-5:]
                clean, decoded, gated = map(int, lines[-1].split())
                assert returned == decoded
                return clean, decoded, gated
            finally:
                if not task.done() and not frozen:
                    pc.close()
                reason = task.result(timeout=8)
                if frozen:
                    assert reason == 'frames stalled'

    @contextmanager
    def network():
        lab = n3.ROOT / 'tests/n3_network_namespace.sh'
        control, peer = socket.socketpair(type=socket.SOCK_SEQPACKET)
        with control, peer, subprocess.Popen(['bash', lab, 'watchdog'], stdin=peer) as proc:
            peer.close()
            control.settimeout(10)

            def configured():
                control.sendall(b'check')
                return control.recv(8) == b'active'

            def maintain():
                nonlocal frozen
                control.sendall(b'frame')
                reply = control.recv(8)
                if reply != b'-':
                    timeouts.append(int(reply))
                if freeze and not frozen and returned >= (31 if long_run else 2) * n3.FPS:
                    frozen = True
                    display.child.send_signal(signal.SIGSTOP)

            try:
                yield 'n3lab0', configured, maintain
            finally:
                try:
                    assert portal.proc.poll() is not None and configured()
                    assert display.state == 'running' and display.attempts == 1
                finally:
                    control.close()
                    assert proc.wait(timeout=15) == 0

    def session(connect, run_reader):
        assert n3.run_offline_session(portal, frames, connect, network=network, receiver=run_reader)

    with generated_monitor(monkeypatch, 'resets', *n3.SIZE) as portal:
        portal.cmd.extend(['--rate-sample', str(frames + 1)])
        if freeze:
            with pytest.raises(ValueError, match='Recovery limit reached'):
                run_recovery(stream_receiver, frames, session, watch=watch)
            assert frozen and display.child.returncode == -signal.SIGKILL
        else:
            run_recovery(stream_receiver, frames, session, watch=watch)
            _, outputs, repeats, _ = portal.rate_counts
            assert outputs == frames + 1 and repeats < outputs // 2
    expected = ([120] if freeze else [120, 150, 180]) if long_run else []
    assert len(timeouts) == len(expected) and all(abs(a - b) <= 2 for a, b in zip(timeouts, expected))
    print(f'{returned} frame returns, checkpoint timeouts {timeouts} s, frozen={frozen}')
