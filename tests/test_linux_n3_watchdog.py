"""Exercise the N3 watchdog on the PC. Loopback only, no desktop capture or device commands."""
import ctypes
import hashlib
import multiprocessing
import os
import select
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import zlib
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager, nullcontext
from functools import partial
from multiprocessing import reduction
from pathlib import Path

import pytest

from linux import n3_linux as n3
from n3_display_watchdog import (
    BURST_BYTES, DISPLAY_SAMPLE, FRAME_BYTES, F_ADD_SEALS, F_SEAL_GROW, F_SEAL_SHRINK, F_SEAL_WRITE,
    FrameOwner, _FileWatch, _read_picture, _reap_adopted, guard_session, process_monitor, recover_orphaned_display, supervise,
)
from n3_loopback import run_recovery
from test_linux_n3_video import (
    build_receiver_test, reference_nv12, run_idr_trial, stream_receiver as stream_receiver, x264_command,
)

pytestmark = pytest.mark.skipif(sys.platform != 'linux', reason='Linux pipe and signal simulation')


class Display:
    def __init__(self):
        self.lock = threading.Lock()
        self.pending = None
        self.state = 'running'
        self.attempts = 0
        self.child = None
        self.frame = None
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

    def launch(self, *cmd, stdin=subprocess.DEVNULL, env=None, stderr=None, pass_fds=()):
        assert self.lock.locked() and self.state == 'stopped'
        self.child = subprocess.Popen(cmd, stdin=stdin, stdout=subprocess.PIPE, env=env, stderr=stderr,
                                      pass_fds=pass_fds)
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
            reason = supervise(display, host, lambda spawn: spawn(exe, mode), startup=3, idle=1)
        assert reason == 'receiver exited' and display.child.returncode == code, mode
        assert display.state == 'running' and display.attempts == number


def test_watchdog_drains_returns_after_exit():
    display = Display()
    counts = []

    def launch(spawn):
        child = spawn(sys.executable, '-I', '-c', 'import os; os.write(1, b"...")')
        assert child.wait(timeout=2) == 0
        return child

    with link() as (host, pc):
        pc.write(b'L')
        assert supervise(display, host, launch, startup=3, idle=1, on_progress=counts.append) == 'receiver exited'
    assert sum(counts) == 3


@pytest.mark.parametrize('events', [b'00', b'0B', b'0AA', b'8', b'0.', b'.0A'])
def test_watchdog_rejects_invalid_frame_events(events):
    display = Display()

    def launch(spawn):
        return spawn(sys.executable, '-I', '-c', f'import os; os.write(1, {events!r})')

    with link() as (host, pc):
        pc.write(b'L')
        assert supervise(display, host, launch, startup=2, idle=1) == 'invalid progress'
    assert display.state == 'running' and display.attempts == 1


@pytest.mark.parametrize('fault', ['link lost', 'startup timeout', 'stop failed', 'launch failed'])
def test_watchdog_before_receiver(fault):
    display = Display()

    def launch(spawn):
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


@pytest.mark.parametrize('channel', [link, socket.socketpair])
def test_watchdog_host_dies_with_launch_queued(channel):
    display = Display()
    stop = display.stop
    with ExitStack() as stack:
        if channel is link:
            host, pc = stack.enter_context(link())
            pc.write(b'L')
        else:
            host, pc = map(stack.enter_context, channel())
            pc.sendall(b'L')

        def disconnect():
            stop()
            pc.close()

        display.stop = disconnect
        assert supervise(display, host, None, startup=1, idle=1) == 'link lost'
        assert display.child is None and display.state == 'running' and display.attempts == 1


def test_watchdog_stop_outlasts_startup():
    display = Display()
    stop = display.stop

    def delayed_stop():
        pc.close()
        time.sleep(0.08)
        stop()

    display.stop = delayed_stop
    with link() as (host, pc):
        pc.write(b'L')
        # The startup budget expires first. Recovery must wait for stop to finish.
        assert supervise(display, host, None, startup=0.05, idle=1) == 'stop unconfirmed'
        assert display.state == 'running' and display.attempts == 1 and not display.lock.locked()


@pytest.mark.parametrize('fault', ['initial status', 'stop', 'stop status', 'restart', 'restart status'])
def test_watchdog_stalled_service(fault):
    display = Display()
    resume = threading.Event()
    initial_status, stop, restart = display.status, display.stop, display.restart

    def stall():
        pc.close()
        assert resume.wait(3), 'watchdog waited for the blocked service'

    def status():
        state = display.state
        phase = 'restart status' if display.attempts else 'stop status' if state == 'stopped' else 'initial status'
        if fault == phase:
            stall()
        return state

    def stop_request():
        if fault == 'stop':
            stall()
        stop()
        if fault.startswith('restart'):
            pc.close()

    def restart_request():
        if fault == 'restart':
            stall()
        restart()

    display.status, display.stop, display.restart = status, stop_request, restart_request
    with link() as (host, pc), link() as (other, sender):
        pc.write(b'L')
        sender.write(b'L')
        try:
            start = time.monotonic()
            expected = 'initial display state' if fault == 'initial status' else 'display recovery'
            with pytest.raises(RuntimeError, match=f'{expected} unconfirmed'):
                supervise(display, host, None, startup=1, idle=1)
            assert time.monotonic() - start < 1 and pc.closed
            pending = display.pending
            assert not pending.done() and display.lock.locked()
            with pytest.raises(RuntimeError, match='display busy'):
                supervise(display, other, None, startup=1, idle=1)
            assert display.pending is pending and display.child is None
        finally:
            resume.set()
        pending.result(timeout=1)
        assert display.lock.acquire(timeout=1)
        display.lock.release()
        # Even a late "running" reply cannot authorize a new handoff.
        display.status = lambda: 'stopped'
        with pytest.raises(RuntimeError, match='initial display state unconfirmed'):
            supervise(display, other, None, startup=1, idle=1)
        display.status, display.stop, display.restart = initial_status, stop, restart
        display.state = 'running'  # Independent confirmation after simulated service recovery.

        def launch(spawn):
            child = spawn(sys.executable, '-I', '-c', 'import signal; signal.pause()')
            sender.write(b'S')
            return child

        assert supervise(display, other, launch, startup=1, idle=1) == 'stop'
        assert display.child.returncode == -signal.SIGTERM and display.state == 'running'


@pytest.mark.parametrize('stage', ['before', 'after'])
@pytest.mark.parametrize('event', ['link lost', 'stop', 'startup timeout'])
def test_watchdog_stalled_launcher(stage, event):
    display = Display()
    stalled, resume, finished = threading.Event(), threading.Event(), threading.Event()
    cmd = (sys.executable, '-I', '-c', 'import signal; signal.pause()')

    def launch(spawn):
        if stage == 'after':
            child = spawn(*cmd)
            child.send_signal(signal.SIGSTOP)
            os.waitid(os.P_PID, child.pid, os.WSTOPPED | os.WNOWAIT)
        stalled.set()
        assert resume.wait(5)
        with pytest.raises(RuntimeError, match='launch revoked'):
            spawn(*cmd)
        finished.set()
        return child if stage == 'after' else None

    with link() as (host, pc), ThreadPoolExecutor(1) as pool:
        pc.write(b'L')
        startup = 0.3 if event == 'startup timeout' else 4
        task = pool.submit(supervise, display, host, launch, startup=startup, idle=1)
        try:
            assert stalled.wait(2)
            if event == 'link lost':
                pc.close()
            elif event == 'stop':
                pc.write(b'S')
            assert task.result(timeout=2) == event
            assert display.state == 'running' and display.attempts == 1
            if stage == 'after':
                assert display.child.returncode == -signal.SIGKILL and display.child.stdout.closed
            else:
                assert display.child is None

            # Resume the stale launcher while a new receiver owns the same display.
            with link() as (other, sender):
                def replacement(spawn):
                    child = spawn(*cmd)
                    resume.set()
                    assert finished.wait(1) and display.child is child and child.poll() is None
                    sender.write(b'S')
                    return child

                sender.write(b'L')
                assert supervise(display, other, replacement, startup=2, idle=1) == 'stop'
                assert display.child.returncode == -signal.SIGTERM and display.attempts == 2
        finally:
            resume.set()


@pytest.mark.parametrize('succeeds', [True, False], ids=['created', 'failed'])
def test_watchdog_creation_pending(succeeds):
    display = Display()
    create = display.launch
    entered, resume = threading.Event(), threading.Event()

    def slow_create(*cmd):
        entered.set()
        assert resume.wait(4)
        if not succeeds:
            raise OSError('late creation failure')
        return create(*cmd)

    def launch(spawn):
        return spawn(sys.executable, '-I', '-c', 'import signal; signal.pause()')

    display.launch = slow_create
    with link() as (host, pc), ThreadPoolExecutor(1) as pool:
        pc.write(b'L')
        task = pool.submit(supervise, display, host, launch, startup=4, idle=1)
        try:
            assert entered.wait(2)
            pc.close()
            with pytest.raises(RuntimeError, match='creation pending'):
                task.result(timeout=1)
            assert display.state == 'stopped' and display.attempts == 0
            with pytest.raises(RuntimeError, match='display busy'):
                supervise(display, host, None, startup=1, idle=1)
        finally:
            resume.set()
        assert display.lock.acquire(timeout=2)
        display.lock.release()
        if succeeds:
            assert display.child.returncode == -signal.SIGTERM and display.child.stdout.closed
        else:
            assert display.child is None
        assert display.state == 'running' and display.attempts == 1


@pytest.mark.parametrize('fault', ['exception', 'wrong handle'])
def test_watchdog_launcher_fails_after_creation(fault):
    display = Display()

    def launch(spawn):
        spawn(sys.executable, '-I', '-c', 'import signal; signal.pause()')
        if fault == 'wrong handle':
            return object()
        raise OSError('launcher failed after creation')

    with link() as (host, pc):
        pc.write(b'L')
        error = (OSError, 'failed after creation') if fault == 'exception' else (RuntimeError, 'launch unconfirmed')
        with pytest.raises(error[0], match=error[1]):
            supervise(display, host, launch, startup=1, idle=1)
    assert display.child.returncode == -signal.SIGTERM and display.state == 'running'


@pytest.mark.parametrize('event', ['stop', 'link lost', 'PC crash', 'receiver killed',
                                  'startup timeout', 'frames stalled', 'invalid progress', 'callback timeout'])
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
elif sys.argv[1] == 'callback timeout':
    os.write(1, b'0')
    try:
        for _ in range(12):
            os.write(1, b'1B')
            time.sleep(0.05)
        os.write(1, b'A')  # Too late even though slot 1 kept returning.
    except BrokenPipeError:
        pass  # Simulate a stuck receiver even after the watchdog closes its pipe.
elif sys.argv[1] != 'startup timeout':
    for _ in range(12):
        os.write(1, b'.')
        time.sleep(0.05)
signal.pause()
"""

    def launch(spawn):
        return spawn(sys.executable, '-I', '-c', receiver, event)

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
            if event in ('startup timeout', 'frames stalled', 'callback timeout'):
                assert display.child.returncode == -signal.SIGKILL
            if event == 'frames stalled':
                assert time.monotonic() - start >= 0.55 + 0.2 + 0.25
            assert display.attempts == 1 and display.state == 'running'
        finally:
            if pc.poll() is None:
                pc.kill()


@pytest.mark.parametrize('fault', ['stop', 'killed', 'suspended', 'restart failed'])
def test_watchdog_process_loss(fault):
    display = Display()
    if fault == 'restart failed':
        display.restart = lambda: None

    def launch(spawn):
        return spawn(sys.executable, '-I', '-c', 'import os, signal; os.write(1, b"."); signal.pause()')

    def interrupt(count, watchdog):
        assert count == 1 and display.state == 'stopped' and display.child.poll() is None
        if fault == 'stop':
            pc.write(b'S')
        elif fault == 'suspended':
            watchdog.send_signal(signal.SIGSTOP)
        else:
            watchdog.kill()

    with link() as (host, pc):
        pc.write(b'L')

        def run():
            return supervise(display, host, launch, startup=2, idle=0.2, on_progress=interrupt, monitor=process_monitor)

        if fault == 'restart failed':
            with pytest.raises(RuntimeError, match='display recovery unconfirmed'):
                run()
            with pytest.raises(RuntimeError, match='initial display state unconfirmed'):
                run()
        else:
            expected = {'stop': 'stop', 'suspended': 'watchdog stalled', 'killed': 'watchdog lost'}
            assert run() == expected[fault]
            assert display.state == 'running' and display.attempts == 1
        assert display.child.returncode == -signal.SIGTERM and not display.lock.locked()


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

        def launch(spawn):
            return spawn(sys.executable, '-I', '-c', 'import signal; signal.pause()')

        assert supervise(display, host, launch, startup=1, idle=1) == 'stop'
        assert old.read(2) == b'LS'
        assert display.attempts == 2 and display.state == 'running'


def video_packets(encoder, count=5):
    cmd = n3.command(frames=count) if encoder == 'nvenc' else x264_command(count)
    data = subprocess.check_output(cmd, timeout=20)
    units = n3.video.split_aus(bytearray(data), flush=True)
    assert [n3.video.analyze_au(unit)[1] for unit in units] == [1] + [0] * (count - 1)
    return [n3.video.frame_au(unit) for unit in units]


CLOSE_FAILURES = {
    'close-error': ('-1, instance retained, driver 0', 'display close failed'),
    'close-shared': ('0, instance retained, driver 0', 'shared display still open'),
    'close-unverified': ('0, instance cleared, driver 0', 'driver close unconfirmed'),
    'close-ignored-join': ('0, instance cleared, driver 1', 'pop reader still active'),
}
RELEASE_CASES = ('late-reader', 'blocked-reader', 'rewritten', 'close-only', 'drained-error', 'drained-close',
                 'split-pop', 'split-blocked', 'split-error',
                 'drained-ok', 'lost confirmation', 'guarded-stop', 'guarded-blocked', *CLOSE_FAILURES)
# Receiver exit and decoder completions are independent when the display holds its own copy.
BOUNDED_RESULTS = {
    'burst': (0, 10), 'burst-extra': (0, 10), 'burst-short': (5, 4),
    'burst-close-unverified': (4, 10), 'single-copy-close-unverified': (4, 1),
    **{f'single-{fault}': (4, 1) for fault in CLOSE_FAILURES},
    'burst-missing': (4, 9), 'burst-error': (4, 8), 'burst-blocked': (4, 10),
    'burst-killed': (-signal.SIGKILL, 8), 'burst-local-return': (0, 10),
    'guarded-error': (4, 0),
    'single': (0, 1), 'single-leftover': (0, 1), 'single-missing': (4, 0), 'single-eof': (5, 0),
    'single-killed': (-signal.SIGKILL, 0), 'single-local-return': (0, 1), 'single-bad-handle': (4, 0),
    'single-copy': (0, 1), 'single-copy-alloc': (4, 0), 'single-copy-push': (4, 0),
    'single-copy-no-source': (4, 0), 'single-copy-missing': (4, 1), 'single-copy-error': (4, 1),
    'single-copy-delayed': (0, 1), 'single-copy-reader': (0, 1), 'single-copy-blocked': (4, 1),
    'single-copy-link': (0, 1), 'single-copy-link-blocked': (4, 1), 'single-copy-reset': (0, 1),
}
COPY_LINK_LOSS = ('single-copy-link', 'single-copy-link-blocked', 'single-copy-reset')
BOUNDED_CASES = (*BOUNDED_RESULTS, 'single-frozen', 'single-partial', 'burst-stall')
SHARED_FRAME_CASES = ('single', 'single-killed', 'single-frozen', 'single-missing', 'single-local-return',
                      'single-close-unverified', 'single-bad-handle', 'single-eof',
                      *(case for case in BOUNDED_CASES if case.startswith('burst')))
FILE_CONFLICTS = ('active', 'log-append', 'log-truncate', 'log-replace', 'log-overwrite')
# Screen visible, controls responsive, two luma samples outside the menu.
FIRST_PICTURE = (True, True, b'\x10\xeb')
NEXT_PICTURE = (True, True, b'\xeb\x10')
BAD_PATTERNS = {'frozen picture': FIRST_PICTURE[2], 'wrong pattern': b'\xeb\xeb'}
PROBE_FAILURES = {
    'probe stalled': (-signal.SIGKILL, NEXT_PICTURE[2]),
    'probe crashed': (-signal.SIGKILL, NEXT_PICTURE[2]),
    'probe truncated frame': (5, b''),
    'probe short reply': (0, NEXT_PICTURE[2][:1]),
    'probe early second picture': (0, NEXT_PICTURE[2]),
}
VIDEO_FAILURES = (*BAD_PATTERNS, *PROBE_FAILURES)


def screen_reply(picture, sampled_ns):
    screen, buttons, pixels = picture
    return screen, buttons, DISPLAY_SAMPLE.pack(sampled_ns, pixels)


def check_recovery_video(receiver, encoder, fault, lease, control, receive):
    """Feed a fresh loopback decoder only after rollback and on the guard's request."""
    cmd = n3.command(frames=2) if encoder == 'nvenc' else x264_command(2)
    source = 'color=black:size=1920x1080:rate=60,drawbox=x=960:w=960:h=ih:c=white:t=fill'
    if fault == 'wrong pattern':
        source += ",drawbox=w=960:h=ih:c=white:t=fill:enable='eq(n,1)'"
    elif fault != 'frozen picture':
        source += ",hflip=enable='eq(n,1)'"
    cmd[cmd.index('-i') + 1] = source + ',format=nv12'
    first, second = n3.video.split_aus(bytearray(subprocess.check_output(cmd, timeout=20)), flush=True)
    with socket.socket() as listener, socket.socket() as client:
        listener.bind(('127.0.0.1', 0))
        listener.listen(1)
        address = listener.getsockname()
        client.bind(('127.0.0.1', 0))
        client.settimeout(2)

        env = {'N3_FIRST': str(client.getsockname()[1]), 'N3_TEST_PATTERN': fault}
        with subprocess.Popen([receiver], stdin=listener, stdout=subprocess.PIPE, env=env) as probe:
            try:
                listener.close()
                client.connect(address)
                assert n3.feedback(client) == b'N3H\x01'
                control.send('restored')
                assert receive() == 'awaiting screen, buttons and video' and not lease.acquire(False)
                client.sendall(n3.video.frame_au(first))
                assert select.select([probe.stdout], [], [], 2)[0]
                sample = os.read(probe.stdout.fileno(), DISPLAY_SAMPLE.size)
                assert DISPLAY_SAMPLE.unpack(sample)[1] == FIRST_PICTURE[2]
                packet = n3.video.frame_au(second)
                if fault == 'probe early second picture':
                    # Queue the correct pixels before the guard can request them.
                    client.sendall(packet)
                    assert select.select([probe.stdout], [], [], 2)[0]
                control.send((True, True, sample))

                assert receive() == 'awaiting screen, buttons and video' and not lease.acquire(False)
                if fault != 'probe early second picture':
                    client.sendall(packet[:-1] if fault == 'probe truncated frame' else packet)
                client.shutdown(socket.SHUT_WR)
                # A complete sample on stdout can precede buffer release. Wait for exit or guard timeout.
                fd = os.pidfd_open(probe.pid)
                try:
                    ready = select.select([fd, control], [], [], 1)[0]
                finally:
                    os.close(fd)
                assert ready and (control in ready) == (fault == 'probe stalled')
                if control in ready:
                    stopped = os.waitid(os.P_PID, probe.pid, os.WSTOPPED | os.WNOHANG | os.WNOWAIT)
                    assert stopped and stopped.si_status == signal.SIGSTOP and not lease.acquire(False)
                    probe.kill()
                sample, _ = probe.communicate(timeout=2)
                expected = (0, BAD_PATTERNS.get(fault, NEXT_PICTURE[2]))
                pixels = sample[DISPLAY_SAMPLE.size - 2:]
                assert (probe.returncode, pixels) == PROBE_FAILURES.get(fault, expected)
                if control not in ready:
                    control.send((True, True, sample) if probe.returncode == 0 else None)
            finally:
                if probe.poll() is None:
                    probe.kill()
        with pytest.raises(ConnectionRefusedError):
            socket.create_connection(address, timeout=1).close()


def session_tree(root):
    (root / 'data/local/tmp').mkdir(parents=True)
    (root / 'vendor').mkdir()
    return root


def guarded_run(lease, running, control, fault, receiver=None, renewal=None, root=None, service_fault=None):
    """The simulated files, service state and outer lock survive supervisor death."""
    display = Display()
    stop, restart = display.stop, display.restart
    service_fault = service_fault or fault
    retained = fault == 'owner lost retained'
    owner_loss = retained or fault in ('owner lost', 'owner lost frozen')
    freeze = fault in ('suspended', 'owner lost frozen')
    if owner_loss:
        fault = 'burst-stall'  # No further submissions to reveal a broken owner connection.
    resume = threading.Event() if service_fault in ('late restart', 'late status') else None
    release = fault in RELEASE_CASES
    pause_startup = fault.startswith('burst-pause-')
    startup_failure = pause_startup or fault.startswith(('burst-alloc-', 'burst-init-'))
    bounded = fault in BOUNDED_CASES or startup_failure
    frame_fd = None
    lifetime = ()

    def arm(watchdog):
        child = display.child
        if child and freeze:
            child.send_signal(signal.SIGSTOP)
            os.waitid(os.P_PID, child.pid, os.WSTOPPED | os.WNOWAIT)
        control.send(('armed', os.getpid(), child and child.pid, watchdog and watchdog.pid))

    def crash(watchdog=None):
        arm(watchdog)
        assert control.poll(5) and control.recv() == 'crash'
        os.kill(os.getpid(), signal.SIGKILL)

    def stop_service():
        stop()
        running.value = False
        if fault == 'startup':
            crash()

    def restore_service():
        if service_fault == 'late restart':
            control.send(('restart', os.getpid()))
            assert resume.wait(25)
            restart()
            running.value = True
            return
        restart()
        running.value = service_fault != 'restart failed' and not (service_fault == 'retry' and display.attempts == 1)
        control.send(('restart', os.getpid()))
        if service_fault == 'lost reply':
            raise OSError('simulated lost restart acknowledgement')

    def status():
        assert not lease.acquire(False), 'display released before status check'
        if service_fault == 'late status' and display.attempts:
            assert resume.wait(25)
        if service_fault == 'status lost' and display.attempts:
            raise OSError('simulated missing confirmation')
        return 'running' if running.value else 'stopped'

    pictures = iter((FIRST_PICTURE, NEXT_PICTURE))
    external_ui = receiver is not None or fault == 'ui check'

    def observe_ui():
        if external_ui:
            control.send('awaiting screen, buttons and video')
            return control.recv()
        return screen_reply(next(pictures), time.monotonic_ns())

    display.status = status
    display.observe_ui = observe_ui
    display.stop, display.restart = stop_service, restore_service

    def session(log_fd):
        returned = 0
        after_renewal = renewal is not None and os.getenv('N3_TEST_ENDURANCE') == '1'

        def progress(count, watchdog):
            nonlocal returned
            returned += count
            if fault in COPY_LINK_LOSS:
                if fault == 'single-copy-reset':
                    control.send('reading copy')
                    assert control.poll(2) and control.recv() == 'reset'
                pc.close()
                return
            if bounded:
                if fault == 'burst-stall' and returned == 8:
                    if owner_loss:
                        arm(watchdog)
                    else:
                        control.send('eight returns')
                return  # The receiver must stop independently of the host and its control pipe.
            if release:
                pc.write(b'S')
            elif returned >= (5 if renewal is None else n3.FPS) and (not after_renewal or renewal.value):
                crash(watchdog)

        with link() as (host, pc):
            def launch(spawn):
                if startup_failure:
                    child = spawn(receiver, env=dict(os.environ, N3_WATCHDOG_PROGRESS=fault), stderr=log_fd)
                    if pause_startup:
                        stopped = os.waitid(os.P_PID, child.pid, os.WSTOPPED | os.WEXITED | os.WNOWAIT)
                        assert stopped.si_code == os.CLD_STOPPED and stopped.si_status == signal.SIGSTOP
                        control.send(('paused', os.getpid(), child.pid))
                        # Hold the supervisor here until the test has selected which processes die.
                        assert control.poll(5) and control.recv() == 'monitor'
                    return child
                if fault == 'log-only':
                    script = "import os,time\nfor i in range(400):\n os.write(2, b'waiting\\n'); time.sleep(.01)"
                    return spawn(sys.executable, '-I', '-c', script, stderr=log_fd)
                if receiver:
                    with socket.socket() as listener:
                        listener.bind(('127.0.0.1', 0))
                        listener.listen(1)
                        env = dict(os.environ, N3_FIRST=str(control.recv()), N3_WATCHDOG_PROGRESS='1')
                        env.pop('N3_TEST_FRAME_FD', None)
                        env.pop('N3_TEST_OWNER_FD', None)
                        env.pop('N3_TEST_LIFETIME_FD', None)
                        fds = ()
                        if frame_fd is not None:
                            env['N3_TEST_FRAME_FD'] = str(frame_fd)
                            owner_fd = display.frame.receiver.fileno()
                            env['N3_TEST_OWNER_FD'] = str(owner_fd)
                            env['N3_TEST_LIFETIME_FD'] = str(lifetime[0].fileno())
                            fds = (frame_fd, owner_fd, lifetime[0].fileno())
                        if release:
                            env['N3_WATCHDOG_PROGRESS'] = 'release' if fault == 'lost confirmation' else fault
                        if bounded:
                            env['N3_WATCHDOG_PROGRESS'] = (
                                'single' if fault in ('single-leftover', 'single-partial', 'single-eof') else fault)
                            if fault in ('burst-extra', 'burst-short', 'burst-stall'):
                                env['N3_WATCHDOG_PROGRESS'] = 'burst'
                            if fault == 'single-killed':
                                env['N3_WATCHDOG_PROGRESS'] = 'single-frozen'
                        env.pop('N3_AUTO_RECOVERY', None)
                        child = spawn(receiver, stdin=listener, env=env, stderr=log_fd, pass_fds=fds)
                        control.send(('listen', listener.getsockname()))
                        if fault in ('single-frozen', 'single-killed'):
                            stopped = os.waitid(os.P_PID, child.pid, os.WSTOPPED | os.WNOWAIT)
                            assert stopped.si_status == signal.SIGSTOP
                            if fault == 'single-killed':
                                child.kill()
                                return child
                            control.send(('frozen', os.getpid(), child.pid))
                            os.kill(os.getpid(), signal.SIGSTOP)
                        return child
                return spawn(sys.executable, '-I', '-c', 'import signal; signal.pause()')

            if fault == 'creation':
                create = display.launch

                def interrupted(*cmd):
                    create(*cmd)
                    crash()  # No process handle has reached the supervisor yet.

                display.launch = interrupted
            pc.write(b'L')
            if fault == 'already stopped':
                with pytest.raises(RuntimeError, match='initial display state unconfirmed'):
                    supervise(display, host, None, startup=1, idle=1)
                return
            if fault in ('clean', 'ui check'):
                pc.write(b'S')
            monitor = partial(process_monitor, owner=display.frame.receiver) if display.frame else process_monitor
            reason = supervise(display, host, launch, startup=10, idle=5, monitor=monitor,
                               on_progress=progress)
            if bounded:
                control.send(('bounded exit', reason, display.child.returncode, returned))
                if reason != 'receiver exited' or returned != (10 if fault.startswith('burst') else 1):
                    raise RuntimeError('bounded playback unconfirmed')
                return
            assert reason == 'stop'
            if release:
                control.send(('receiver exit', display.child.returncode))
                if fault == 'lost confirmation':
                    os.kill(os.getpid(), signal.SIGKILL)

    def confirm_cleanup():
        if frame_fd is not None:
            # After reaping, a write seal also checks that no writable shared mapping survived.
            fcntl.fcntl(frame_fd, F_ADD_SEALS, F_SEAL_WRITE)
            owner = display.frame
            digests = []
            for slot, frame in enumerate(owner.frames or [None]):
                # Truncated input and rejected descriptors still leave a decoder slot to check.
                if frame is None:
                    data = os.pread(frame_fd, FRAME_BYTES, 0)
                    assert len(data) == FRAME_BYTES
                else:
                    data = frame.read()
                    other = ctypes.create_string_buffer(frame.snapshot)
                    assert not owner.pop(ctypes.addressof(other))
                    if slot in owner.returns:
                        assert not owner.pop(frame.user_ctx)
                visible = b''.join(data[row * 2048:row * 2048 + 1920] for row in range(1620))
                digests.append(hashlib.sha256(visible).digest())
            control.send(('retained frames', os.getpid(), len(owner.frames), owner.returns, digests))
        control.send('awaiting rollback')
        if not control.poll(20) or control.recv() != 'restored':
            raise RuntimeError('network recovery unconfirmed')
        if resume is not None:
            # Complete the outstanding request only after the guard has exhausted recovery.
            pending = display.pending
            held = display.lock.locked() and not pending.done()
            resume.set()
            pending.result(timeout=1)
            assert display.lock.acquire(timeout=1)
            display.lock.release()
            control.send(('late reply', held))

    def stage(tmp):
        name = 'n3_video0_rx.b64' if fault == 'startup' else 'v0.log'
        os.mkdir('shramko-n3', dir_fd=tmp)
        scratch = os.open('shramko-n3', os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=tmp)
        try:
            fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=scratch)
            if fault != 'startup':
                return name, fd
            with os.fdopen(fd, 'wb') as f:
                f.write(b'partial')
            return name, None
        finally:
            os.close(scratch)

    check_rollback = renewal is not None or external_ui or fault == 'log-only'
    staged = root is not None and (bounded or fault in ('startup', 'log-only') or fault in FILE_CONFLICTS)
    timeout = 1 if fault == 'log-only' else 3 if bounded else None
    try:
        if fault in SHARED_FRAME_CASES:
            import fcntl
            frame_fd = (reduction.recv_handle(control) if retained else
                        os.memfd_create('n3-test-frame', os.MFD_CLOEXEC | os.MFD_ALLOW_SEALING))
            display.frame = FrameOwner(frame_fd, fault.startswith('burst'))
            # Only the owner and its forked supervisor keep the peer open.
            lifetime = socket.socketpair()
            os.posix_fallocate(frame_fd, 0, display.frame.count * display.frame.size)
            fcntl.fcntl(frame_fd, F_ADD_SEALS, F_SEAL_GROW | F_SEAL_SHRINK)
        with (tempfile.TemporaryDirectory() if root is None else nullcontext()) as folder:
            if root is None:
                root = session_tree(Path(folder))
            control.send(guard_session(display, lease, session, root=root, require_release=release or bounded,
                                       stage=stage if staged else None,
                                       supervisor_timeout=timeout,
                                       confirm_cleanup=confirm_cleanup if check_rollback else None))
    except RuntimeError as exc:
        control.send(str(exc))
        if frame_fd is not None:
            # Only the test runner can end an uncertain simulation.
            assert control.poll(10) and control.recv() == 'end simulation'
            for frame in display.frame.frames:
                frame.read()
    finally:
        for endpoint in lifetime:
            endpoint.close()
        if display.frame is not None:
            display.frame.owner.close()
            display.frame.receiver.close()
        if frame_fd is not None:
            os.close(frame_fd)
        control.close()


@contextmanager
def recovery_process(ctx, lease, running, fault, receiver=None, renewal=None, *, root=None, service_fault=None,
                     expected_exit=0):
    local, remote = ctx.Pipe()
    guard = ctx.Process(target=guarded_run, args=(lease, running, remote, fault, receiver, renewal, root, service_fault))
    guard.start()
    remote.close()

    def receive(timeout=5):
        assert local.poll(timeout), 'no response from recovery process'
        return local.recv()

    with local:
        try:
            yield guard.pid, local, receive
        finally:
            local.close()
            guard.join(7)
            if guard.is_alive():
                guard.kill()
                guard.join(2)
            assert guard.exitcode == expected_exit
            guard.close()


@pytest.mark.parametrize('path', [
    n3.video.DEVICE_SCRATCH.lstrip('/'), 'data/local/tmp/odji', 'vendor/mod_n3_menu.so',
    'vendor/tinkerglass', 'data/shramko-analog', 'data/local/tmp/stop_revert.log',
    'data/local/tmp/stop_revert.sh.b64', 'data/local/tmp/stop_root.sh',
])
def test_guard_file_preflight_preserves_conflicts(tmp_path, path):
    root = session_tree(tmp_path)
    item = root / path
    if item.name in ('shramko-n3', 'odji'):
        item.mkdir()
        item = item / 'existing'
    item.write_bytes(b'keep')
    ctx = multiprocessing.get_context('spawn')
    lease, running = ctx.Lock(), ctx.RawValue('b', True)
    with recovery_process(ctx, lease, running, 'clean', root=root) as (_, _, receive):
        assert receive() == f'file preflight conflict: {Path(path).name}'
    assert running.value and item.read_bytes() == b'keep'
    assert lease.acquire(False)
    lease.release()


@pytest.mark.parametrize('fault', ['missing', 'link', 'dangling'])
def test_guard_file_preflight_unknown(tmp_path, fault):
    root = session_tree(tmp_path)
    vendor = root / 'vendor'
    vendor.rename(root / 'original')
    if fault == 'link':
        vendor.symlink_to(root / 'original')
    elif fault == 'dangling':
        vendor.mkdir()
        (root / 'data/local/tmp/shramko-n3').symlink_to(root / 'absent')
    ctx = multiprocessing.get_context('spawn')
    running = ctx.RawValue('b', True)
    with recovery_process(ctx, ctx.Lock(), running, 'clean', root=root) as (_, _, receive):
        assert receive() == ('file preflight conflict: shramko-n3' if fault == 'dangling'
                             else 'file preflight unconfirmed')
    assert running.value


@pytest.mark.parametrize('fault', ['clean', 'partial', 'log', 'menu', 'missing', 'replaced'])
def test_guard_file_cleanup_after_crash(tmp_path, fault):
    root = session_tree(tmp_path)
    tmp = root / 'data/local/tmp'
    sibling = tmp / 'shramko-n3.backup'
    sibling.write_bytes(b'keep')
    ctx = multiprocessing.get_context('spawn')
    lease, running = ctx.Lock(), ctx.RawValue('b', True)
    with recovery_process(ctx, lease, running, 'startup', renewal=ctx.RawValue('i', 0),
                          root=root) as (owner, control, receive):
        assert receive()[0] == 'armed' and not running.value
        scratch = tmp / 'shramko-n3'
        pending = scratch / 'n3_video0_rx.b64'
        assert pending.read_bytes() == b'partial'
        control.send('crash')
        assert receive() == ('restart', owner) and running.value
        assert receive() == 'awaiting rollback'
        if fault != 'partial':
            pending.unlink()
            scratch.rmdir()
        if fault == 'log':
            (tmp / 'stop_revert.sh.out').touch()
        if fault == 'menu':
            (root / 'vendor/mod_n3_menu.so').touch()
        if fault in ('missing', 'replaced'):
            (root / 'vendor').rename(root / 'old')
            if fault == 'replaced':
                (root / 'vendor').mkdir()
        control.send('restored')
        result = receive()
    assert sibling.read_bytes() == b'keep'
    if fault == 'clean':
        assert result == (-signal.SIGKILL, {})
        assert lease.acquire(False)
        lease.release()
    else:
        assert result.startswith('file cleanup')
        if fault == 'partial':
            # A new launcher no longer shares the old lock, but sees the abandoned transfer.
            with recovery_process(ctx, ctx.Lock(), running, 'clean', root=root) as (_, _, fresh):
                assert fresh() == 'file preflight conflict: shramko-n3'
            assert pending.read_bytes() == b'partial'
        with recovery_process(ctx, lease, running, 'clean') as (_, _, retry):
            assert retry() == 'display busy'


@pytest.mark.parametrize('sampled_ns', [1000, 1001, 1002, 1003, 1004])
def test_picture_freshness_within_one_microsecond(monkeypatch, sampled_ns):
    display = Display()
    display.observe_ui = lambda: screen_reply(FIRST_PICTURE, sampled_ns)
    monkeypatch.setattr(time, 'monotonic_ns', iter((1001, 1003)).__next__)
    expected = FIRST_PICTURE[2] if 1001 <= sampled_ns <= 1003 else None
    assert _read_picture(display) == expected


@pytest.mark.parametrize('fault, observations', [
    ('blank', [(False, True, b'\x10\xeb')]),
    ('buttons frozen', [(True, False, b'\x10\xeb')]),
    ('numeric flags', [(1, 1, b'\x10\xeb')]),
    ('missing video', [(True, True)]),
    ('before rollback', [FIRST_PICTURE]),
    ('future timestamp', [FIRST_PICTURE]),
    ('replayed timestamp', [FIRST_PICTURE, NEXT_PICTURE]),
    ('no reply', [None]),
    ('one picture', [FIRST_PICTURE, None]),
    ('frozen picture', [FIRST_PICTURE, FIRST_PICTURE]),
    ('wrong picture', [FIRST_PICTURE, (True, True, b'\x10\xec')]),
    ('out of order', [NEXT_PICTURE]),
    ('buttons stopped', [FIRST_PICTURE, (True, False, b'\xeb\x10')]),
    ('service exited', [FIRST_PICTURE, NEXT_PICTURE]),
    ('healthy', [FIRST_PICTURE, NEXT_PICTURE]),
])
def test_guard_requires_responsive_ui_after_rollback(fault, observations):
    ctx = multiprocessing.get_context('spawn')
    lease, running = ctx.Lock(), ctx.RawValue('b', True)
    with recovery_process(ctx, lease, running, 'ui check') as (_, control, receive):
        assert receive()[0] == 'restart'
        assert receive() == 'awaiting rollback' and running.value
        if fault == 'service exited':
            running.value = False
        before_rollback = time.monotonic_ns()
        control.send('restored')
        sampled = None
        for observation in observations:
            assert receive() == 'awaiting screen, buttons and video' and not lease.acquire(False)
            if observation is None:
                continue
            if len(observation) == 3:
                now = time.monotonic_ns()
                if fault == 'before rollback':
                    sampled = before_rollback
                elif fault == 'future timestamp':
                    sampled = now + 1_000_000_000
                elif fault != 'replayed timestamp' or sampled is None:
                    sampled = now
                observation = screen_reply(observation, sampled)
            control.send(observation)
        assert receive() == ((0, {}) if fault == 'healthy' else 'display recovery unconfirmed')
    with recovery_process(ctx, lease, running, 'clean') as (_, _, retry):
        if fault == 'healthy':
            assert retry()[0] == 'restart' and retry() == (0, {})
        else:
            assert retry() == 'display busy'


def test_guard_blocks_retry_after_unconfirmed_rollback():
    ctx = multiprocessing.get_context('spawn')
    lease, running = ctx.Lock(), ctx.RawValue('b', True)
    with recovery_process(ctx, lease, running, 'startup', renewal=ctx.RawValue('i', 0)) as (owner, control, receive):
        assert receive()[0] == 'armed'
        control.send('crash')
        assert receive() == ('restart', owner)
        assert receive() == 'awaiting rollback' and running.value
        control.send('unverified')
        assert receive() == 'network recovery unconfirmed'
    with recovery_process(ctx, lease, running, 'clean') as (_, _, retry):
        assert retry() == 'display busy'


@pytest.mark.parametrize('failure', ['overflow', 'read error', 'flood'])
def test_guard_file_monitor_fails_closed(monkeypatch, failure):
    with ExitStack() as opened:
        watch = _FileWatch(opened)
        watch.names[1] = {'odji'}

        def read(fd, size):
            assert fd == watch.fd
            if failure == 'read error':
                raise OSError
            if failure == 'overflow':
                return watch._event.pack(-1, 0x4000, 0, 0)
            return watch._event.pack(1, 0x100, 0, 8) + b'backup\0\0'

        monkeypatch.setattr(os, 'read', read)
        assert watch.conflict()


def test_guard_log_burst_yields_only_during_playback(tmp_path, monkeypatch):
    with ExitStack() as opened, (tmp_path / 'v0.log').open('xb', buffering=0) as log:
        directory = os.open(tmp_path, os.O_DIRECTORY)
        opened.callback(os.close, directory)
        watch = _FileWatch(opened)
        wd = watch.add(directory, None)
        watch.track_log(wd, directory, log.fileno())
        log.write(b'normal')
        # Simulate a fresh modification on every read, even after a full event batch.
        modification = watch._event.pack(wd, 0x002, 0, 8) + b'v0.log\0\0'
        monkeypatch.setattr(os, 'read', lambda fd, size: modification)
        assert not watch.conflict(playing=True)
        assert watch.conflict()  # The final inspection must reach an empty queue.
        os.truncate(tmp_path / 'v0.log', 0)
        assert watch.conflict(playing=True)


def test_guard_log_only_cannot_extend_timeout(tmp_path):
    root = session_tree(tmp_path)
    log = root / n3.video.DEVICE_LOG.lstrip('/')
    ctx = multiprocessing.get_context('spawn')
    lease, running = ctx.Lock(), ctx.RawValue('b', True)
    with recovery_process(ctx, lease, running, 'log-only', root=root) as (owner, control, receive):
        assert receive(3) == ('restart', owner) and running.value
        assert receive() == 'awaiting rollback'
        assert log.read_bytes().count(b'waiting\n') > 5
        log.unlink()
        log.parent.rmdir()
        control.send('restored')
        assert receive() == 'receiver release unconfirmed'
    assert not lease.acquire(False)


@pytest.mark.parametrize('conflict', ['wrong file', 'hard link', 'nonempty', 'reopen'])
def test_guard_log_identity(tmp_path, conflict):
    path = tmp_path / 'v0.log'
    with ExitStack() as opened, path.open('xb', buffering=0) as log:
        directory = os.open(tmp_path, os.O_DIRECTORY)
        opened.callback(os.close, directory)
        watch = _FileWatch(opened)
        if conflict == 'wrong file':
            path.rename(tmp_path / 'original')
            path.touch()
        elif conflict == 'hard link':
            (tmp_path / 'copy').hardlink_to(path)
        elif conflict == 'nonempty':
            log.write(b'old')
        wd = watch.add(directory, None)
        if conflict == 'reopen':
            watch.track_log(wd, directory, log.fileno())
            log.write(b'normal')
            assert not watch.conflict()
            with path.open('rb'):
                assert watch.conflict()
        else:
            with pytest.raises(RuntimeError, match='file preflight conflict'):
                watch.track_log(wd, directory, log.fileno())


@pytest.mark.parametrize('change', ['rewrite', 'swap', 'menu', 'helper', 'foreign', 'unrelated'])
def test_guard_active_file_change(tmp_path, change):
    root = session_tree(tmp_path)
    tmp = root / 'data/local/tmp'
    scratch = tmp / 'shramko-n3'
    pending = scratch / 'n3_video0_rx.b64'
    ctx = multiprocessing.get_context('spawn')
    lease, running = ctx.Lock(), ctx.RawValue('b', True)
    with recovery_process(ctx, lease, running, 'startup', renewal=ctx.RawValue('i', 0),
                          root=root) as (owner, control, receive):
        assert receive()[0] == 'armed' and not running.value
        if change == 'rewrite':
            pending.write_bytes(b'changed')
            pending.write_bytes(b'partial')
        elif change == 'swap':
            scratch.rename(tmp / 'original')
            (tmp / 'original').rename(scratch)
        elif change == 'foreign':
            (scratch / 'other').write_bytes(b'keep')
        else:
            transient = {'menu': root / 'vendor/mod_n3_menu.so', 'helper': tmp / 'stop_revert.sh',
                         'unrelated': tmp / 'shramko-n3.backup'}[change]
            transient.touch()
            transient.unlink()
        if change == 'unrelated':
            control.send('crash')
        assert receive(2) == ('restart', owner) and running.value
        assert receive() == 'awaiting rollback'
        # Simulate normal removal of the test's own transfer. Never remove a foreign entry.
        if change != 'foreign':
            assert pending.read_bytes() == b'partial'
            pending.unlink()
            scratch.rmdir()
        control.send('restored')
        result = receive()
    if change == 'unrelated':
        assert result == (-signal.SIGKILL, {})
        assert lease.acquire(False)
        lease.release()
        return
    if change == 'foreign':
        assert result == 'file cleanup conflict: shramko-n3'
        assert (scratch / 'other').read_bytes() == b'keep'
    else:
        assert result == 'file conflict during playback'
    assert not lease.acquire(False)


@pytest.mark.parametrize('fault', ['startup', 'creation', 'clean', 'already stopped'])
def test_guard_during_startup(fault):
    ctx = multiprocessing.get_context('spawn')
    lease, running = ctx.Lock(), ctx.RawValue('b', fault != 'already stopped')
    with recovery_process(ctx, lease, running, fault) as (owner, control, receive):
        if fault == 'already stopped':
            assert receive() == (0, {}) and not running.value
            return
        if fault != 'clean':
            phase, supervisor, receiver, _ = receive()
            assert phase == 'armed' and supervisor != owner and not running.value
            control.send('crash')
        phase, restored_by = receive()
        assert phase == 'restart' and (restored_by == owner) == (fault != 'clean')
        status, exits = receive()
        assert status == (0 if fault == 'clean' else -signal.SIGKILL)
        assert exits == ({receiver: -signal.SIGTERM} if fault == 'creation' else {})
        assert running.value


@pytest.mark.parametrize('encoder', ['x264', 'nvenc'])
@pytest.mark.parametrize('fault', ('responsive', 'suspended', 'restart failed', 'status lost',
                                   *VIDEO_FAILURES) + FILE_CONFLICTS)
def test_guard_supervisor_loss(stream_receiver, encoder, fault, tmp_path):
    video = b''.join(video_packets(encoder))
    ctx = multiprocessing.get_context('spawn')
    lease, running = ctx.Lock(), ctx.RawValue('b', True)
    root = session_tree(tmp_path)
    with recovery_process(ctx, lease, running, fault, stream_receiver, root=root) as (owner, control, receive), \
            socket.socket() as client, ExitStack() as cleanup:
        client.settimeout(3)
        client.bind(('127.0.0.1', 0))
        control.send(client.getsockname()[1])
        phase, address = receive()
        assert phase == 'listen'
        client.connect(address)
        assert n3.feedback(client) == b'N3H\x01'
        client.sendall(video)
        phase, supervisor, receiver, watchdog = receive()
        assert phase == 'armed' and len({owner, supervisor, receiver, watchdog}) == 4
        fds = []
        for pid in (supervisor, receiver, watchdog):
            fd = os.pidfd_open(pid)
            cleanup.callback(os.close, fd)
            fds.append(fd)
        assert not running.value and not select.select(fds, [], [], 0)[0]
        with recovery_process(ctx, lease, running, 'clean') as (_, _, competing):
            assert competing() == 'display busy'
        log = root / n3.video.DEVICE_LOG.lstrip('/')
        if fault == 'active':
            transient = log.parent / 'foreign'
            transient.touch()
            transient.unlink()
        elif fault == 'log-append':
            with log.open('ab') as other:
                other.write(b'foreign\n')
        elif fault == 'log-overwrite':
            # Same size, with the second writer still open when the guard intervenes.
            other = cleanup.enter_context(log.open('r+b', buffering=0))
            assert other.write(b'foreign') == 7
        elif fault == 'log-truncate':
            assert log.stat().st_size > 0
            os.truncate(log, 0)
        elif fault == 'log-replace':
            replacement = root / 'replacement'
            replacement.write_bytes(b'foreign')
            replacement.replace(log)
        else:
            control.send('crash')
        assert receive(2) == ('restart', owner)
        assert len(select.select(fds, [], [], 0)[0]) == 3
        if fault in FILE_CONFLICTS:
            assert receive() == 'awaiting rollback' and running.value
            if fault == 'log-replace':
                log.rename(replacement)
                assert replacement.read_bytes() == b'foreign'
            else:
                log.unlink()
            log.parent.rmdir()
            control.send('restored')
            assert receive() == 'file conflict during playback'
        elif fault in ('restart failed', 'status lost'):
            assert receive() == receive() == ('restart', owner)
            assert receive() == 'awaiting rollback' and not lease.acquire(False)
            control.send('restored')
            assert receive() == 'display recovery unconfirmed'
            assert bool(running.value) == (fault == 'status lost')
        else:
            assert receive() == 'awaiting rollback' and running.value
            check_recovery_video(stream_receiver, encoder, fault, lease, control, receive)
            if fault in VIDEO_FAILURES:
                assert receive() == 'display recovery unconfirmed' and running.value
            else:
                status, exits = receive()
                assert status == -signal.SIGKILL and running.value
                assert exits[receiver] == (-signal.SIGKILL if fault == 'suspended' else -signal.SIGTERM)
                assert watchdog in exits
        with pytest.raises(ConnectionRefusedError):
            socket.create_connection(address, timeout=1).close()

    with recovery_process(ctx, lease, running, 'clean') as (_, _, retry):
        if fault in ('restart failed', 'status lost', *VIDEO_FAILURES) or fault in FILE_CONFLICTS:
            assert retry() == 'display busy'
        else:
            assert retry()[0] == 'restart' and retry() == (0, {})


DUAL_LOSS = {'both idle': 0, 'both header': 2, 'both payload': 9}


def test_orphan_restart_requires_matching_exits_and_lock():
    display = Display()
    display.state = 'stopped'
    lease = threading.Lock()
    with ExitStack() as cleanup:
        fds = []
        for index in range(5):
            cmd = 'pass' if index == 0 else 'import signal; signal.pause()'
            proc = cleanup.enter_context(subprocess.Popen([sys.executable, '-I', '-c', cmd]))
            if index:
                proc.kill()
            fd = os.pidfd_open(proc.pid)
            cleanup.callback(os.close, fd)
            fds.append(fd)
        normal, owner, supervisor, receiver, watchdog = fds
        # No valid frame descriptor is needed. Refuse before touching the pixel storage.
        recover = partial(recover_orphaned_display, display, lease, -1, supervisor=supervisor,
                          receiver=receiver, timeout=2)
        with pytest.raises(RuntimeError, match='dual crash unconfirmed'):
            recover(owner=normal, watchdog=watchdog)
        with pytest.raises(RuntimeError, match='playback exit unconfirmed'):
            recover(owner=owner, watchdog=receiver)
        with pytest.raises(RuntimeError, match='session lock lost'):
            recover(owner=owner, watchdog=watchdog)
        assert not display.attempts and not lease.locked()


def _lose_both(fds, owner, supervisor, child, watchdog, fault, frozen):
    # Stop the owner before killing the supervisor so neither can intervene.
    signal.pidfd_send_signal(fds[owner], signal.SIGSTOP)
    assert os.waitid(os.P_PIDFD, fds[owner], os.WSTOPPED).si_status == signal.SIGSTOP
    if frozen:
        signal.pidfd_send_signal(fds[child], signal.SIGSTOP)
    if fault == 'both payload':
        signal.pidfd_send_signal(fds[watchdog], signal.SIGSTOP)
    signal.pidfd_send_signal(fds[supervisor], signal.SIGKILL)
    assert select.select([fds[supervisor]], [], [], 1)[0]
    if fault == 'both payload':
        signal.pidfd_send_signal(fds[watchdog], signal.SIGKILL)
    assert not select.select([fds[child]], [], [], 0)[0]
    signal.pidfd_send_signal(fds[owner], signal.SIGKILL)


def _check_fallback(lease, running, frame_fd, fds, owner, supervisor, child, watchdog, fallback):
    import errno
    import mmap

    display = Display()
    restart = display.restart

    def restore():
        assert len(select.select(list(fds.values()), [], [], 0)[0]) == 4
        assert not lease.acquire(False)
        restart()
        running.value = fallback != 'failed' and (fallback != 'retry' or display.attempts > 1)

    def status():
        if fallback == 'status lost' and display.attempts:
            raise OSError('missing status')
        return 'running' if running.value else 'stopped'

    display.restart, display.status = restore, status
    recover = partial(recover_orphaned_display, display, lease, frame_fd, owner=fds[owner],
                      supervisor=fds[supervisor], receiver=fds[child], watchdog=fds[watchdog], timeout=2)
    if fallback == 'frozen':
        with pytest.raises(RuntimeError, match='playback exit unconfirmed'):
            recover()
        assert not display.attempts and not running.value
        signal.pidfd_send_signal(fds[child], signal.SIGCONT)
    elif fallback == 'writer':
        with mmap.mmap(frame_fd, BURST_BYTES), pytest.raises(OSError) as error:
            recover()
        assert error.value.errno == errno.EBUSY and not display.attempts and not running.value
    elif fallback in ('failed', 'status lost'):
        with pytest.raises(RuntimeError, match='display recovery unconfirmed'):
            recover()
        assert display.attempts == 3 and bool(running.value) == (fallback == 'status lost')
    else:
        recover()
        assert running.value and display.attempts == (2 if fallback == 'retry' else 1)


def _check_dual_exit(fds, owner, supervisor, child, watchdog, fault):
    assert select.select([fds[child]], [], [], 2)[0], 'receiver still waiting for video'
    assert select.select([fds[owner]], [], [], 1)[0]
    assert select.select([fds[watchdog]], [], [], 1)[0]
    assert os.waitstatus_to_exitcode(os.waitpid(supervisor, 0)[1]) == -signal.SIGKILL
    assert os.waitstatus_to_exitcode(os.waitpid(child, 0)[1]) == 4
    status = os.waitstatus_to_exitcode(os.waitpid(watchdog, 0)[1])
    assert status in ((-signal.SIGKILL,) if fault == 'both payload' else (0, 1))


def _lose_frame_owner(lease, running, receiver, root, video, fault, fallback=None, retained=None):
    # Only this isolated observer may adopt the orphaned supervisor.
    assert ctypes.CDLL(None).prctl(36, 1, 0, 0, 0) == 0  # PR_SET_CHILD_SUBREAPER
    ctx = multiprocessing.get_context('spawn')
    service = 'restart failed' if fault == 'restart failed' else None
    mode = 'owner lost frozen' if fault == 'frozen' else 'owner lost'
    if fallback:
        mode = 'owner lost retained'
    try:
        with recovery_process(ctx, lease, running, mode, receiver, root=root, service_fault=service,
                              expected_exit=-signal.SIGKILL) as (owner, control, receive), \
                socket.socket() as client, ExitStack() as cleanup:
            if fallback:
                frame_fd = retained.detach()
                cleanup.callback(os.close, frame_fd)
                reduction.send_handle(control, frame_fd, owner)
            client.settimeout(3)
            client.bind(('127.0.0.1', 0))
            control.send(client.getsockname()[1])
            phase, address = receive()
            assert phase == 'listen'
            client.connect(address)
            assert n3.feedback(client) == b'N3H\x01'
            client.sendall(video)
            phase, supervisor, child, watchdog = receive()
            assert phase == 'armed' and len({owner, supervisor, child, watchdog}) == 4
            fds = {}
            for pid in (owner, supervisor, child, watchdog):
                fds[pid] = os.pidfd_open(pid)
                cleanup.callback(os.close, fds[pid])
            assert not select.select(list(fds.values()), [], [], 0)[0]
            assert not running.value and not lease.acquire(False)
            if fault in DUAL_LOSS:
                with ThreadPoolExecutor(max_workers=1) as injector:
                    crash = injector.submit(_lose_both, fds, owner, supervisor, child, watchdog, fault,
                                            fallback == 'frozen')
                    if fallback:
                        _check_fallback(lease, running, frame_fd, fds, owner, supervisor, child, watchdog, fallback)
                    crash.result()
                _check_dual_exit(fds, owner, supervisor, child, watchdog, fault)
                assert (fallback or not running.value) and not lease.acquire(False)
                with pytest.raises(ConnectionRefusedError):
                    socket.create_connection(address, timeout=1).close()
                return
            if fault == 'frozen':
                signal.pidfd_send_signal(fds[watchdog], signal.SIGSTOP)
            signal.pidfd_send_signal(fds[owner], signal.SIGKILL)
            # Keep the video socket open. Neither a sender disconnect nor the five-second idle timer may help.
            assert receive(2) == ('restart', supervisor)
            assert len(select.select([fds[child], fds[watchdog]], [], [], 0)[0]) == 2
            if service:
                assert receive() == receive() == ('restart', supervisor)
            else:
                killed = signal.SIGKILL if fault == 'frozen' else signal.SIGTERM
                assert receive() == ('bounded exit', 'frame owner lost', -killed, 8)
            assert select.select([fds[supervisor]], [], [], 2)[0]
            assert os.waitstatus_to_exitcode(os.waitpid(supervisor, 0)[1]) == 1
            assert bool(running.value) == (service is None) and not lease.acquire(False)
            with pytest.raises(ConnectionRefusedError):
                socket.create_connection(address, timeout=1).close()
    finally:
        assert not _reap_adopted(), 'surviving playback process after owner loss'


@pytest.mark.parametrize('encoder', ['x264', 'nvenc'])
@pytest.mark.parametrize('fault', ['responsive', 'frozen', 'restart failed', *DUAL_LOSS])
def test_guard_frame_owner_loss(stream_receiver, encoder, fault, tmp_path):
    _check_owner_loss(stream_receiver, encoder, fault, tmp_path)


@pytest.mark.parametrize('encoder', ['x264', 'nvenc'])
@pytest.mark.parametrize('fault,fallback', [
    ('both idle', 'restart'), ('both header', 'retry'), ('both payload', 'restart'),
    ('both payload', 'frozen'), ('both payload', 'writer'), ('both payload', 'failed'),
    ('both payload', 'status lost'),
])
def test_guard_orphaned_display(stream_receiver, encoder, fault, fallback, tmp_path):
    with os.fdopen(os.memfd_create('n3-retained', os.MFD_CLOEXEC | os.MFD_ALLOW_SEALING), 'rb') as frames:
        packets = _check_owner_loss(stream_receiver, encoder, fault, tmp_path, fallback, frames.fileno())
        # Verify the original storage after all four exits, rollback and both refused retries.
        raw = reference_nv12(b''.join(packet[4:] for packet in packets[:8]))
        size = 1920 * 1620
        assert len(raw) == 8 * size
        for slot in range(8):
            padded = frames.read(BURST_BYTES)
            visible = b''.join(padded[row * 2048:row * 2048 + 1920] for row in range(1620))
            assert visible == raw[slot * size:(slot + 1) * size]
        if fallback not in ('frozen', 'writer'):
            with pytest.raises(PermissionError):
                os.pwrite(frames.fileno(), b'x', 0)


def _check_owner_loss(stream_receiver, encoder, fault, tmp_path, fallback=None, frame_fd=None):
    packets = video_packets(encoder, 9)
    video = b''.join(packets[:8]) + packets[8][:DUAL_LOSS.get(fault, 9)]
    ctx = multiprocessing.get_context('spawn')
    lease, running = ctx.Lock(), ctx.RawValue('b', True)
    root = session_tree(tmp_path)
    lab = network_lab() if os.getenv('N3_TEST_WATCHDOG_SESSION') == '1' else nullcontext()
    with lab as network:
        if network is not None:
            network.settimeout(5)
            assert lab_request(network, b'check') == b'active'
        retained = reduction.DupFd(frame_fd) if fallback else None
        observer = ctx.Process(target=_lose_frame_owner, args=(lease, running, stream_receiver, root, video,
                                                               fault, fallback, retained))
        observer.start()
        observer.join(20)
        if observer.is_alive():
            observer.kill()
            observer.join(2)
        assert observer.exitcode == 0
        observer.close()
        if network is not None:
            assert lab_request(network, b'check') == b'active'
    log = root / n3.video.DEVICE_LOG.lstrip('/')
    contents = log.read_bytes()
    assert b'vdec: started' in contents and b'mock plane 4 released' not in contents
    if fault in DUAL_LOSS:
        assert contents.endswith(b'supervision lost, release unconfirmed\n')
        assert b'client silent' not in contents
    # Test the surviving lock and leftover session directory independently.
    with recovery_process(ctx, lease, running, 'clean') as (_, _, retry):
        assert retry() == 'display busy'
    with recovery_process(ctx, ctx.Lock(), running, 'clean', root=root) as (_, _, retry):
        assert retry() == 'file preflight conflict: shramko-n3'
    assert log.read_bytes() == contents
    return packets


def check_burst_startup_failure(stream_receiver, root, fault, code, loss=None, service_fault=None):
    """No listener or sender. Require a service restart, rollback and a blocked retry."""
    ctx = multiprocessing.get_context('spawn')
    lease, running = ctx.Lock(), ctx.RawValue('b', True)
    log = root / n3.video.DEVICE_LOG.lstrip('/')
    with recovery_process(ctx, lease, running, fault, stream_receiver, root=root,
                          service_fault=service_fault) as (owner, control, receive), \
            ExitStack() as cleanup:
        network = None
        if service_fault and os.getenv('N3_TEST_WATCHDOG_SESSION') == '1':
            network = cleanup.enter_context(network_lab())
            network.settimeout(5)
            assert lab_request(network, b'check') == b'active'
        if loss:
            event, supervisor, receiver = receive()
            assert event == 'paused' and len({owner, supervisor, receiver}) == 3
            assert not running.value and not lease.acquire(False)
            child_fd = os.pidfd_open(receiver)
            cleanup.callback(os.close, child_fd)
            parent_fd = os.pidfd_open(supervisor)
            cleanup.callback(os.close, parent_fd)
            assert not select.select([child_fd, parent_fd], [], [], 0)[0]
            if loss != 'supervisor':
                signal.pidfd_send_signal(child_fd, signal.SIGKILL)
                assert select.select([child_fd], [], [], 1)[0]
            if loss == 'receiver':
                control.send('monitor')
            else:
                signal.pidfd_send_signal(parent_fd, signal.SIGSTOP if loss == 'frozen' else signal.SIGKILL)
        event, restored_by = receive()
        assert event == 'restart'
        if loss and loss != 'receiver':
            assert restored_by == owner and len(select.select([child_fd, parent_fd], [], [], 0)[0]) == 2
        else:
            assert restored_by != owner
            if loss == 'receiver':
                assert restored_by == supervisor
            assert receive() == ('bounded exit', 'receiver exited', code, 0), fault
        attempts = {'restart failed': 3, 'status lost': 3, 'retry': 2}.get(service_fault, 1)
        for _ in range(1, attempts):
            assert receive() == ('restart', owner)
        assert receive() == 'awaiting rollback' and not lease.acquire(False)
        assert bool(running.value) == (service_fault not in ('restart failed', 'late restart'))
        if service_fault:
            with recovery_process(ctx, lease, running, 'clean') as (_, _, competing):
                assert competing() == 'display busy'
        if network is not None:
            assert lab_request(network, b'check') == b'active'
            cleanup.close()  # Closing the lab verifies rollback before we acknowledge it.
        contents = log.read_bytes()
        log.unlink()
        log.parent.rmdir()
        control.send('restored')
        if service_fault in ('late restart', 'late status'):
            assert receive() == ('late reply', True) and running.value
        if service_fault in ('restart failed', 'status lost', 'late restart', 'late status'):
            assert receive() == 'display recovery unconfirmed'
        else:
            assert receive() == 'receiver release unconfirmed'
    with recovery_process(ctx, lease, running, 'clean') as (_, _, retry):
        assert retry() == 'display busy'
    return contents


@pytest.mark.parametrize('encoder', ['x264'])
@pytest.mark.parametrize('slot', range(1, 27))
def test_guard_burst_allocation_failure(stream_receiver, encoder, slot, tmp_path):
    contents = check_burst_startup_failure(stream_receiver, session_tree(tmp_path), f'burst-alloc-{slot}', 4)
    assert contents == f'burst reservation failed at slot {slot}, freed {slot - 1}\n'.encode()


@pytest.mark.parametrize('encoder', ['x264'])
@pytest.mark.parametrize('steps', [range(1, 8), range(8, 32), range(32, 56), range(56, 59), range(59, 67)],
                         ids=['display', 'input', 'output', 'decoder', 'priming'])
def test_guard_burst_pipeline_failure(stream_receiver, encoder, steps, tmp_path):
    root = session_tree(tmp_path)
    for step in steps:
        contents = check_burst_startup_failure(stream_receiver, root, f'burst-init-{step}', 3)
        assert contents.startswith(b'burst reserved 68337664 bytes\n')
        assert (b'VIDEO0 enabled' in contents) == (step > 7)
        assert b'vdec: started' not in contents
        assert contents.count(b'mock plane 4 released\n') == int(step > 5)
        assert contents.count(b'mock close status 0, instance cleared, driver 1\n') == int(step > 4)
        # After seven setup calls each slot needs allocation, mapping and a descriptor.
        descriptors = min(16, max(0, (step - 8) // 3))
        assert contents.endswith(
            f'burst startup failed at step {step}, joined {int(step >= 59)}, '
            f'freed 26 buffers and {descriptors} descriptors\n'.encode())


@pytest.mark.parametrize('encoder', ['x264'])
@pytest.mark.parametrize('loss', ['receiver', 'supervisor', 'both', 'frozen'])
def test_guard_burst_startup_death(stream_receiver, encoder, loss, tmp_path):
    root = session_tree(tmp_path)
    # Reservation, plane acquisition/blending/callback, both pools, decoder, worker and primes.
    steps = (0, 5, 6, 7, 9, 31, 33, 55, 56, 57, 58, 59, 65, 66)
    # Exercise the full three-second deadline after blending, worker creation and final priming.
    for step in (6, 58, 66) if loss == 'frozen' else steps:
        contents = check_burst_startup_failure(stream_receiver, root, f'burst-pause-{step}', -signal.SIGKILL, loss)
        assert contents.startswith(b'burst reserved 68337664 bytes\n')
        assert contents.endswith(f'paused after startup step {step}\n'.encode())
        assert (b'VIDEO0 enabled' in contents) == (step >= 7)
        assert (b'vdec: started' in contents) == (step == 66)


@pytest.mark.parametrize('encoder', ['x264'])
@pytest.mark.parametrize('service_fault', ['restart failed', 'status lost', 'lost reply', 'retry',
                                           'late restart', 'late status'])
def test_guard_burst_restart_failure(stream_receiver, encoder, service_fault, tmp_path):
    root = session_tree(tmp_path)
    for step in (6, 58, 66):  # Blending, worker creation and final priming.
        contents = check_burst_startup_failure(stream_receiver, root, f'burst-pause-{step}', -signal.SIGKILL,
                                               'both', service_fault)
        assert contents.endswith(f'paused after startup step {step}\n'.encode())


def check_burst_log(contents, pictures, fault):
    assert contents.startswith(b'burst reserved 68337664 bytes\nion: open+start ok\n')
    if BOUNDED_RESULTS.get(fault) == (0, 10):
        sums = [zlib.adler32(picture) for picture in pictures]
        assert len(set(sums)) == 10
        assert f'late NV12 shared {sums[0]} retained {sums[0]}\n'.encode() in contents
        assert [line for line in contents.splitlines() if line.startswith(b'burst picture')] == [
            f'burst picture {i} checksum {checksum}'.encode() for i, checksum in enumerate(sums, 1)]
    else:
        assert b'burst picture' not in contents
        if fault in ('burst-stall', 'burst-killed'):
            return  # Playback was interrupted before the release batch.
        assert {
            'burst-short': b'incomplete burst: 4 pictures',
            'burst-missing': b'burst release unconfirmed: 1',
            'burst-error': b'burst release unconfirmed: -1',
            'burst-blocked': b'pop reader still active',
            'burst-close-unverified': b'driver close unconfirmed',
        }[fault] in contents


def test_frame_owner_rejects_reuse_and_invalid_batches():
    with tempfile.TemporaryFile() as pixels:
        owner = FrameOwner(pixels.fileno(), burst=True)
        with owner.owner, owner.receiver:
            pixels.truncate(owner.size * owner.count)
            assert owner.submit(0, owner.layout)
            assert not owner.submit(2, owner.layout)
            for packet in (b'R', b'R\x00\x01', b'R' + bytes(7), b'\x01' + owner.layout + b'x'):
                owner.receiver.sendall(packet)
                assert not owner.respond() and owner.receiver.recv(1) == b'N'
                assert not owner.returns and len(owner.frames) == 1
            assert owner.pop(owner.frames[0].user_ctx)
            assert not owner.submit(0, owner.layout)
            assert owner.submit(1, owner.layout) and not owner.returned


@pytest.mark.parametrize('encoder', ['x264'])
def test_shared_receiver_before_connection(stream_receiver, encoder):
    import fcntl
    with ExitStack() as cleanup:
        listener = cleanup.enter_context(socket.socket())
        listener.bind(('127.0.0.1', 0))
        listener.listen(1)
        fd = os.memfd_create('n3-startup', os.MFD_ALLOW_SEALING | os.MFD_CLOEXEC)
        cleanup.callback(os.close, fd)
        os.ftruncate(fd, FRAME_BYTES)
        fcntl.fcntl(fd, F_ADD_SEALS, F_SEAL_GROW | F_SEAL_SHRINK)
        owner, receiver = [cleanup.enter_context(sock) for sock in socket.socketpair(type=socket.SOCK_SEQPACKET)]
        env = dict(os.environ, N3_WATCHDOG_PROGRESS='single', N3_TEST_FRAME_FD=str(fd),
                   N3_TEST_OWNER_FD=str(receiver.fileno()))
        fds = (fd, receiver.fileno())
        unconnected = cleanup.enter_context(socket.socket(socket.AF_UNIX))
        for invalid in ('', str(receiver.fileno()), str(owner.fileno()), str(listener.fileno()), str(unconnected.fileno())):
            env['N3_TEST_LIFETIME_FD'] = invalid
            inherited = (*fds, owner.fileno(), listener.fileno(), unconnected.fileno())
            result = subprocess.run([stream_receiver], env=env, pass_fds=inherited, capture_output=True, timeout=5)
            assert result.returncode == 4 and result.stderr.strip() == b'invalid supervision socket'

        monitor, first = [cleanup.enter_context(sock) for sock in socket.socketpair()]
        second = cleanup.enter_context(first.dup())
        env['N3_TEST_LIFETIME_FD'] = str(monitor.fileno())
        with subprocess.Popen([stream_receiver], stdin=listener, stderr=subprocess.PIPE, env=env,
                              pass_fds=(*fds, monitor.fileno())) as child:
            try:
                first.close()
                with pytest.raises(subprocess.TimeoutExpired):
                    child.wait(timeout=0.2)
                second.close()
                _, log = child.communicate(timeout=2)
                assert child.returncode == 4 and log.endswith(b'supervision lost before connection\n')
            finally:
                if child.poll() is None:
                    child.kill()


@pytest.mark.parametrize('encoder', ['x264'])
def test_reject_invalid_shared_frame_before_startup(stream_receiver, encoder):
    import fcntl
    fixed = F_SEAL_GROW | F_SEAL_SHRINK
    for size, seals, error in [(FRAME_BYTES - 1, fixed, b'invalid shared frame'),
                               (FRAME_BYTES, 0, b'invalid shared frame'),
                               (FRAME_BYTES, fixed, b'missing frame owner'),
                               (FRAME_BYTES, fixed | F_SEAL_WRITE, b'shared frame mapping failed')]:
        with os.fdopen(os.memfd_create('n3-invalid', os.MFD_ALLOW_SEALING | os.MFD_CLOEXEC), 'wb') as frame:
            fd = frame.fileno()
            os.ftruncate(fd, size)
            fcntl.fcntl(fd, F_ADD_SEALS, seals)
            env = dict(os.environ, N3_TEST_FRAME_FD=str(fd), N3_WATCHDOG_PROGRESS='single')
            env.pop('N3_TEST_OWNER_FD', None)
            result = subprocess.run([stream_receiver], env=env, pass_fds=(fd,), capture_output=True, timeout=5)
            assert result.returncode == 4 and result.stderr.strip() == error
            env['N3_WATCHDOG_PROGRESS'] = 'burst'
            result = subprocess.run([stream_receiver], env=env, pass_fds=(fd,), capture_output=True, timeout=5)
            assert result.returncode == 4 and result.stderr.strip() == b'invalid shared frame'


@pytest.mark.parametrize('encoder', ['x264', 'nvenc'])
@pytest.mark.parametrize('fault', RELEASE_CASES + BOUNDED_CASES)
def test_guard_requires_receiver_release(stream_receiver, encoder, fault, tmp_path):
    burst = fault.startswith('burst')
    packets = video_packets(encoder, 11 if burst else 5)
    if burst:
        count = {'burst-extra': 11, 'burst-short': 4, 'burst-stall': 8}.get(fault, 10)
        video = b''.join(packets[:count])
        if fault == 'burst-stall':
            video += packets[count][:9]
    else:
        video = packets[0] if fault in BOUNDED_CASES else b''.join(packets)
    if fault in ('single-partial', 'single-eof'):
        video = video[:len(video) // 2]
    if burst:
        submitted = 9 if fault == 'burst-killed' else min(count, 10)
        raw = reference_nv12(b''.join(packet[4:] for packet in packets[:submitted]))
        size = 1920 * 1620
        assert len(raw) == size * submitted
        pictures = [memoryview(raw)[i:i + size] for i in range(0, len(raw), size)]
        returns = list(reversed(range(8))) if submitted == 10 else []
        if submitted == 10 and fault != 'burst-error':
            returns.append(9)
            if fault not in ('burst-missing', 'burst-local-return'):
                returns.append(8)
    elif fault in SHARED_FRAME_CASES:
        # check_buffers fills output slot zero with 0x08 before decoding.
        expected = b'\x08' * (1920 * 1620) if fault == 'single-eof' else reference_nv12(packets[0][4:])
        assert len(expected) == 1920 * 1620
        pictures = [expected]
        submitted = int(fault not in ('single-eof', 'single-bad-handle'))
        returns = [0] if fault in ('single', 'single-close-unverified') else []
    confirmed = fault in ('late-reader', 'split-pop', 'drained-ok', 'guarded-stop', 'burst', 'burst-extra') or (
        fault not in COPY_LINK_LOSS and fault != 'single-local-return' and BOUNDED_RESULTS.get(fault) == (0, 1))
    ctx = multiprocessing.get_context('spawn')
    lease, running = ctx.Lock(), ctx.RawValue('b', True)
    lab = network_lab() if os.getenv('N3_TEST_WATCHDOG_SESSION') == '1' else nullcontext()
    root = session_tree(tmp_path)
    log = root / n3.video.DEVICE_LOG.lstrip('/')
    with recovery_process(ctx, lease, running, fault, stream_receiver, ctx.RawValue('i', 0),
                          root=root) as (owner, control, receive):
        with lab as network, socket.socket() as client:
            client.settimeout(3)
            client.bind(('127.0.0.1', 0))
            control.send(client.getsockname()[1])
            phase, address = receive()
            assert phase == 'listen'
            client.connect(address)
            assert n3.feedback(client) == b'N3H\x01'
            if fault in BOUNDED_CASES:
                startup = log.stat()
                assert startup.st_size > 0
            client.sendall(video)
            if fault == 'single-copy-reset':
                assert receive() == 'reading copy'
                client.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack('ii', 1, 0))
                client.close()
                control.send('reset')
            if fault in ('single-eof', 'burst-short'):
                client.shutdown(socket.SHUT_WR)
            if fault == 'burst-stall':
                assert receive() == 'eight returns'
            if fault in ('single-partial', 'burst-stall'):
                # No FIN or control message. The independent deadline must beat the 10 s read timeout.
                assert receive() == ('restart', owner)
                with pytest.raises(ConnectionRefusedError):
                    socket.create_connection(address, timeout=1).close()
            elif fault == 'single-frozen':
                phase, supervisor, receiver = receive()
                assert phase == 'frozen'
                with ExitStack() as cleanup:
                    fds = []
                    for pid in (supervisor, receiver):
                        fds.append(os.pidfd_open(pid))
                        cleanup.callback(os.close, fds[-1])
                    assert not select.select(fds, [], [], 0)[0]
                    assert receive() == ('restart', owner)
                    assert len(select.select(fds, [], [], 0)[0]) == 2
            else:
                assert receive()[0] == 'restart'
                if fault in BOUNDED_CASES:
                    reason = 'link lost' if fault in COPY_LINK_LOSS else 'receiver exited'
                    assert receive() == ('bounded exit', reason, *BOUNDED_RESULTS[fault])
                else:
                    assert receive() == ('receiver exit', 0 if confirmed or fault == 'lost confirmation' else 4)
            if fault in SHARED_FRAME_CASES:
                digests = [hashlib.sha256(picture).digest() for picture in pictures]
                assert len(set(digests)) == len(pictures)
                assert receive() == ('retained frames', owner, submitted, returns, digests)
            assert receive() == 'awaiting rollback' and running.value and not lease.acquire(False)
            if network is not None:
                network.settimeout(5)
                assert lab_request(network, b'check') == b'active'
        if fault in BOUNDED_CASES:
            assert os.path.samestat(startup, log.stat())
            contents = log.read_bytes()
            assert b'vdec: started' in contents
            if fault in BOUNDED_RESULTS and BOUNDED_RESULTS[fault][0] == 0:
                assert b'mock plane 4 released\nmock close status 0, instance cleared, driver 1\n' in contents
            if '-close-' in fault:
                status, error = CLOSE_FAILURES[fault[fault.index('close-'):]]
                assert f'mock plane 4 released\nmock close status {status}\n'.encode() in contents
                assert f'release unconfirmed: {error}\n'.encode() in contents
                assert b'retained NV12 checksum after close' not in contents
            if burst:
                check_burst_log(contents, pictures, fault)
            elif fault == 'guarded-error':
                assert b'release unconfirmed: push failed during read' in contents[startup.st_size:]
            elif fault == 'single-bad-handle':
                assert b'frame owner unconfirmed' in contents[startup.st_size:]
            elif fault in BOUNDED_RESULTS and fault not in ('single-eof', 'single-killed'):
                assert b'single NV12 checksum' in contents[startup.st_size:]
            if fault in COPY_LINK_LOSS:
                state = 'reset' if fault == 'single-copy-reset' else 'silent'
                assert f'control lost during copy read, video {state}'.encode() in contents
                if fault == 'single-copy-link-blocked':
                    assert b'release unconfirmed: pop reader still active' in contents
                else:
                    assert b'overlapping NV12 checksum' in contents
            if fault != 'single-leftover':
                log.unlink()
                log.parent.rmdir()
        if confirmed:
            check_recovery_video(stream_receiver, encoder, fault, lease, control, receive)
        else:
            control.send('restored')
        if fault == 'single-leftover':
            assert receive() == 'file cleanup conflict: shramko-n3'
            assert log.read_bytes() == contents
        else:
            assert receive() == ((0, {}) if confirmed else 'receiver release unconfirmed')
        if fault in SHARED_FRAME_CASES and not confirmed:
            assert not lease.acquire(False)
            control.send('end simulation')
    with recovery_process(ctx, lease, running, 'clean') as (_, _, retry):
        if confirmed and fault != 'single-leftover':
            assert retry()[0] == 'restart' and retry() == (0, {})
        else:
            assert retry() == 'display busy'


@pytest.mark.parametrize('encoder', ['x264', 'nvenc'])
@pytest.mark.parametrize('fault, completions, failure', [
    ('stop', b'DBC', None), ('link lost', b'DBC', None), ('late-reader', b'DBC', None),
    ('split-pop', b'DBC', None), ('split-blocked', b'DB', 'pop reader still active'),
    ('split-error', b'BCD', 'plane release failed after all frame returns'),
    ('incomplete', b'DB', 'frame 2 still held'), ('rewritten', b'DB', 'frame 2 still held'),
    ('release-error', b'', 'frame 1 still held'), ('oversized', b'', 'frame 1 still held'),
    ('drained-error', b'DBC', 'plane release failed after all frame returns'),
    ('drained-close', b'DBC', 'plane release missing after all frame returns'),
    ('drained-ok', b'DBC', None),
    ('close-only', b'', 'frame 1 still held'),
    ('blocked-reader', b'DBC', 'pop reader still active'),
    ('guarded-stop', b'DBC', None), ('guarded-blocked', b'DB', 'pop reader still active'),
    *((fault, b'DBC', error) for fault, (_, error) in CLOSE_FAILURES.items()),
])
def test_watchdog_h264_release(stream_receiver, encoder, fault, completions, failure, capfd):
    packets = video_packets(encoder)
    video = b''.join(packets)
    display = Display()
    with ExitStack() as pipes, ThreadPoolExecutor(1) as pool:
        late = None
        for attempt, event in enumerate((fault, 'stop'), 1):
            display.started.clear()
            progress = threading.Semaphore(0)
            with link() as (host, pc), socket.socket() as listener, socket.socket() as client:
                listener.bind(('127.0.0.1', 0))
                listener.listen(1)
                client.bind(('127.0.0.1', 0))
                client.settimeout(3)
                env = dict(os.environ, N3_FIRST=str(client.getsockname()[1]),
                           N3_WATCHDOG_PROGRESS='release' if event in ('stop', 'link lost') else event)
                env.pop('N3_AUTO_RECOVERY', None)

                def launch(spawn):
                    nonlocal late
                    child = spawn(stream_receiver, stdin=listener, env=env)
                    # Retain only the first pipe. The second release must also survive a closed reader.
                    if attempt == 1:
                        late = pipes.enter_context(os.fdopen(os.dup(child.stdout.fileno()), 'rb'))
                    return child

                pc.write(b'L')
                task = pool.submit(supervise, display, host, launch, startup=2, idle=1, monitor=process_monitor,
                                   on_progress=lambda count, proc: progress.release(count))
                assert display.started.wait(2)
                client.connect(listener.getsockname())
                assert n3.feedback(client) == b'N3H\x01'
                client.sendall(video)
                assert progress.acquire(timeout=2)
                if event == 'stop':
                    pc.write(b'S')
                else:
                    pc.close()  # Lose the host without a TCP FIN.
                assert task.result(timeout=4) == ('stop' if event == 'stop' else 'link lost')
                assert not progress.acquire(blocking=False)
                assert display.child.returncode == (4 if attempt == 1 and failure else 0)
                assert display.attempts == attempt and display.state == 'running'
        assert late.read() == completions
    log = capfd.readouterr().err
    if fault == 'guarded-stop':
        raw = reference_nv12(b''.join(packet[4:] for packet in packets))
        size = 1920 * 1080 * 3 // 2
        checksum = zlib.adler32(raw[2 * size:3 * size])
        assert log.count(f'late NV12 shared {checksum} retained {checksum}\n') == 1
    assert log.count('late pop read three handles') == int(fault in ('late-reader', 'split-pop', 'split-error'))
    assert log.count('display close returned zero') == int(fault in ('close-only', 'drained-close'))
    success = 'mock plane 4 released\nmock close status 0, instance cleared, driver 1\n'
    assert log.count('mock close status') == 1 + int(failure is None or fault in CLOSE_FAILURES)
    assert log.count(success) == 1 + int(failure is None or fault == 'close-ignored-join')
    if fault in CLOSE_FAILURES:
        assert f'mock plane 4 released\nmock close status {CLOSE_FAILURES[fault][0]}\n' in log
    assert log.count('release unconfirmed') == int(failure is not None)
    if failure:
        assert f'release unconfirmed: {failure}' in log


@pytest.mark.parametrize('encoder', ['x264', 'nvenc'])
@pytest.mark.parametrize('fault, expected', [
    ('before IDR', 'startup timeout'), ('partial frame', 'frames stalled'),
    ('frozen receiver', 'frames stalled'), ('lost host', 'link lost'),
    ('held display', 'frames stalled'), ('reconnect', 'stop'),
    ('no reconnect', 'frames stalled'), ('steady', 'stop'),
    ('one-slot', 'stop'), ('one-slot-held', 'callback timeout'),
    ('delayed', 'stop'), ('missing', 'callback timeout'), ('blocked', 'frames stalled'),
    ('stale', 'stop'), ('stale-only', 'callback timeout'), ('guarded-reuse', 'stop'),
])
def test_watchdog_h264(stream_receiver, encoder, fault, expected, capfd):
    packets = video_packets(encoder)
    display = Display()
    returned = threading.Semaphore(0)
    idle = 4 if fault in ('reconnect', 'no reconnect') else 0.8
    one_slot = fault in ('one-slot', 'one-slot-held')
    ownership = one_slot or fault in ('delayed', 'missing', 'blocked', 'stale', 'stale-only', 'guarded-reuse')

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
                   N3_WATCHDOG_PROGRESS=fault if ownership else '1')
        env.pop('N3_AUTO_RECOVERY', None)

        def launch(spawn):
            return spawn(stream_receiver, stdin=listener, env=env)

        with ThreadPoolExecutor(1) as pool:
            pc.write(b'L')
            options = dict(on_progress=returned.release)
            if ownership:
                options.update(monitor=process_monitor, on_progress=lambda count, proc: returned.release(count))
            task = pool.submit(supervise, display, host, launch, startup=1.5, idle=idle, **options)
            assert display.started.wait(2)
            listener.close()
            first.connect(address)
            assert n3.feedback(first) == b'N3H\x01'
            if one_slot:
                first.sendall(b''.join(packets))
                if fault == 'one-slot':
                    expect_frames(2)
                    pc.write(b'S')
            elif ownership:
                first.sendall(b''.join(packets))
                expect_frames(4 if fault in ('missing', 'guarded-reuse') else 5)
                # A second IDR starts another five pictures, crossing the eight-buffer boundary.
                first.sendall(b''.join(packets))
                if fault in ('delayed', 'stale', 'guarded-reuse'):
                    expect_frames(6 if fault == 'guarded-reuse' else 5)
                    pc.write(b'S')
                elif fault == 'stale-only':
                    expect_frames(4)  # Picture ten completes while nine stays outstanding.
                else:
                    expect_frames(3)
            elif fault == 'before IDR':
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
        if one_slot:
            log = capfd.readouterr().err
            assert 'dec=5 push=1 pop=0 reclaim=0 skip=3' in log
            raw = reference_nv12(b''.join(packet[4:] for packet in packets))
            size = 1920 * 1080 * 3 // 2
            assert len(raw) == 5 * size and raw[:size] != raw[-size:]
            checksums = [f'one-slot picture 1 checksum {zlib.adler32(raw[:size])}']
            if fault == 'one-slot':
                checksums.append(f'one-slot picture 5 checksum {zlib.adler32(raw[-size:])}')
            assert [line for line in log.splitlines() if line.startswith('one-slot picture')] == checksums
        if fault in ('held display', 'reconnect'):
            assert 'dec=10 push=9 pop=6' in capfd.readouterr().err
        if fault in ('stale', 'stale-only', 'guarded-reuse'):
            # Picture nine is picture four of the replayed five-packet sequence.
            raw = reference_nv12(b''.join(packet[4:] for packet in packets))
            y = 1920 * 1080
            size = y * 3 // 2
            assert len(raw) == 5 * size
            shared = zlib.adler32(raw[:y] + raw[3 * size + y:4 * size])
            retained = zlib.adler32(raw[:size])
            assert shared != retained
            if fault == 'guarded-reuse':
                shared = retained
            assert capfd.readouterr().err.count(f'late NV12 shared {shared} retained {retained}\n') == 1
        if fault in ('missing', 'blocked'):
            log = capfd.readouterr().err
            assert 'decoder waiting for frame 0' in log
            assert ('return worker blocked' in log) == (fault == 'blocked')
        assert display.child.returncode == (-signal.SIGKILL if fault == 'frozen receiver' else -signal.SIGTERM)
        assert display.state == 'running' and display.attempts == 1
        with pytest.raises(ConnectionRefusedError):
            socket.create_connection(address, timeout=1).close()


@pytest.mark.skipif(os.getenv('N3_TEST_PIPEWIRE') != '1', reason='requires isolated PipeWire and NVENC')
@pytest.mark.parametrize('encoder', ['pipewire'])
@pytest.mark.parametrize('freeze', [False, True], ids=['resets', 'freeze'])
def test_pipewire_requested_idr(tmp_path, stream_receiver, encoder, monkeypatch, freeze):
    from test_linux_n3_pipewire import generated_monitor

    with generated_monitor(monkeypatch, 'resets', *n3.SIZE) as portal:
        pauses = watched_idr_trial(tmp_path, stream_receiver, portal, freeze)
        if not freeze:
            assert len(pauses) >= 9, pauses


@pytest.mark.skipif(os.getenv('N3_TEST_SHARED_MONITOR') != '1', reason='requires explicit monitor sharing')
@pytest.mark.parametrize('encoder', ['pipewire'])
def test_shared_monitor_requested_idr(tmp_path, stream_receiver, encoder):
    """Opt-in 30-second local test. Never freeze the receiver during a real share."""
    with tempfile.TemporaryDirectory() as folder:
        portal = n3.capture.PortalCapture(n3.FPS, Path(folder) / 'token', wait_s=65)
        watched_idr_trial(tmp_path, stream_receiver, portal, False)
        n3.report_rate(portal)


def watched_idr_trial(tmp_path, stream_receiver, portal, freeze):
    frames = 30 * n3.FPS
    display = Display()
    returns = []
    frozen = False
    reason = None

    def progress(count):
        nonlocal frozen
        returns.extend([time.monotonic()] * count)
        if freeze and not frozen and len(returns) >= 4 * n3.FPS:
            display.child.send_signal(signal.SIGSTOP)
            frozen = True

    @contextmanager
    def watch(listener, env):
        nonlocal reason
        with link() as (host, pc), tempfile.TemporaryFile() as log, ThreadPoolExecutor(1) as pool:
            def launch(spawn):
                return spawn(stream_receiver, stdin=listener, env=dict(env, N3_WATCHDOG_PROGRESS='1'), stderr=log)

            pc.write(b'L')
            task = pool.submit(supervise, display, host, launch, startup=10, idle=4, on_progress=progress)
            assert display.started.wait(3)
            report = []
            try:
                yield report
            finally:
                reason = task.result(timeout=8)
            log.seek(0)
            assert reason == 'receiver exited' and display.child.returncode == 0
            report.extend(line for line in log if line[:1].isdigit())

    with pytest.raises((ConnectionError, TimeoutError)) if freeze else nullcontext():
        decoded = run_idr_trial(tmp_path, stream_receiver, 'h264_nvenc', True, frames, portal=portal, watch=watch)
    assert portal.proc.poll() is not None and portal.stdout.closed
    assert display.state == 'running' and display.attempts == 1 and not display.lock.locked()
    assert frozen == freeze
    if freeze:
        assert reason == 'frames stalled' and display.child.returncode == -signal.SIGKILL
        print(f'Watchdog restored the simulated display after a freeze at {len(returns)} frame returns')
        return
    assert len(returns) == decoded
    _, outputs, repeats, _ = portal.rate_counts
    assert outputs == frames and repeats < frames // 2
    source = [end for stage, _, end in portal.capture_gaps if stage == 'source']
    pauses = [(b - a) * 1000 for a, b in zip(returns, returns[1:])
              if b - a > .050 and any(a < end <= b for end in source)]
    print(f'{decoded} frame returns, {repeats} repeats, matched source pauses (ms) {[round(p) for p in pauses]}',
          f'of {sum(b - a > .050 for a, b in zip(returns, returns[1:]))} gaps over 50 ms')
    return pauses


@contextmanager
def network_lab():
    lab = n3.ROOT / 'tests/n3_network_namespace.sh'
    control, peer = socket.socketpair(type=socket.SOCK_SEQPACKET)
    with control, peer, subprocess.Popen(['bash', lab, 'watchdog'], stdin=peer) as proc:
        peer.close()
        try:
            yield control
        finally:
            control.close()
            assert proc.wait(timeout=15) == 0


def lab_request(control, command):
    try:
        control.sendall(command)
        reply = control.recv(8)
    except OSError as exc:
        raise ValueError('NetworkManager test channel failed') from exc
    assert reply, 'NetworkManager test channel closed'
    return reply


watchdog_session = pytest.mark.skipif(os.getenv('N3_TEST_WATCHDOG_SESSION') != '1',
                                      reason='requires private PipeWire, NVENC and NetworkManager namespaces')


@watchdog_session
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
            def launch(spawn):
                return spawn(stream_receiver, stdin=listener, env=dict(env, N3_WATCHDOG_PROGRESS='1'),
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
        with network_lab() as control:
            control.settimeout(10)

            def configured():
                return lab_request(control, b'check') == b'active'

            def maintain():
                nonlocal frozen
                reply = lab_request(control, b'frame')
                if reply != b'-':
                    timeouts.append(int(reply))
                if freeze and not frozen and returned >= (31 if long_run else 2) * n3.FPS:
                    frozen = True
                    display.child.send_signal(signal.SIGSTOP)

            try:
                yield 'n3lab0', configured, maintain
            finally:
                assert portal.proc.poll() is not None and configured()
                assert display.state == 'running' and display.attempts == 1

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


def isolated_sender(command, control, pc, client, address, renewal):
    frames = 45 * n3.FPS
    command.extend(['--rate-sample', str(frames + 1)])
    portal = n3.capture.PortalCapture(n3.FPS, 'unused', command=command)
    control.settimeout(10)

    @contextmanager
    def network():
        def maintain():
            reply = lab_request(control, b'frame')
            if reply != b'-':
                renewal.value = int(reply)

        yield 'n3lab0', lambda: lab_request(control, b'check') == b'active', maintain

    class ReceiverGone(Exception):
        pass

    def connect(timeout):
        if pc is None and client.fileno() == -1:
            # The dead supervisor owned the only authorized listener.
            raise ReceiverGone
        client.settimeout(timeout)
        client.connect(address)
        return client

    def receiver(stream):
        if pc is not None:
            pc.sendall(b'L')
        return stream()

    try:
        n3.run_offline_session(portal, frames, connect, network=network, receiver=receiver)
    except ReceiverGone:
        assert portal.proc.poll() is not None
        return
    raise AssertionError('The sender survived the crash test')


def sender_helpers(sender, cleanup):
    """Track only this sender's capture helper, timeout and FFmpeg across reparenting."""
    def children(pid):
        return Path(f'/proc/{pid}/task/{pid}/children').read_text().split()

    direct = children(sender.pid)
    encoder, = [child for pid in direct for child in children(pid)]
    assert len(direct) == 2 and Path(f'/proc/{encoder}/comm').read_text().strip() == 'ffmpeg'
    helpers = []
    for pid in [*direct, encoder]:
        fd = os.pidfd_open(int(pid))
        cleanup.callback(os.close, fd)
        helpers.append(fd)
    assert not select.select(helpers, [], [], 0)[0]
    return helpers


@watchdog_session
@pytest.mark.parametrize('encoder', ['pipewire'])
@pytest.mark.parametrize('frozen', [False, True], ids=['responsive', 'suspended'])
@pytest.mark.parametrize('both', [False, True], ids=['sender', 'both'])
def test_watchdog_session_sender_crash(stream_receiver, monkeypatch, frozen, both):
    from test_linux_n3_pipewire import generated_monitor

    after_renewal = os.getenv('N3_TEST_ENDURANCE') == '1'
    display = Display()
    ctx = multiprocessing.get_context('spawn')
    renewal = ctx.Value('i', 0, lock=False)
    returned = 0
    killed = None

    def progress(count, watchdog):
        nonlocal returned, killed
        returned += count
        if killed is not None or returned < n3.FPS or (after_renewal and not renewal.value):
            return
        helpers.extend(sender_helpers(sender, cleanup))
        assert display.state == 'stopped' and display.child.poll() is None
        if frozen:
            display.child.send_signal(signal.SIGSTOP)
            status = os.waitid(os.P_PID, display.child.pid, os.WSTOPPED | os.WEXITED | os.WNOWAIT)
            assert status.si_code == os.CLD_STOPPED
        killed = time.monotonic()
        if both:
            watchdog.kill()
        sender.kill()
        if both:
            assert watchdog.wait(timeout=1) == -signal.SIGKILL

    with generated_monitor(monkeypatch, 'resets', *n3.SIZE) as portal, network_lab() as control, ExitStack() as cleanup:
        helpers = []
        host, pc = socket.socketpair()
        with host, pc, socket.socket() as listener, socket.socket() as client:
            listener.bind(('127.0.0.1', 0))
            listener.listen(1)
            address = listener.getsockname()
            client.bind(('127.0.0.1', 0))
            env = dict(os.environ, N3_FIRST=str(client.getsockname()[1]), N3_SECOND='0', N3_WATCHDOG_PROGRESS='1')
            env.pop('N3_AUTO_RECOVERY', None)

            def launch(spawn):
                receiver = spawn(stream_receiver, stdin=listener, env=env)
                listener.close()
                return receiver

            sender = ctx.Process(target=isolated_sender, args=(portal.cmd, control, pc, client, address, renewal))
            sender.start()
            try:
                # Only the sender can keep the video, watchdog and network links alive.
                client.close()
                pc.close()
                control.close()
                reason = supervise(display, host, launch, startup=12, idle=4,
                                   on_progress=progress, monitor=process_monitor)
                assert killed is not None and reason == ('watchdog lost' if both else 'link lost')
                assert display.state == 'running' and display.attempts == 1
                assert display.child.returncode == (-signal.SIGKILL if frozen else -signal.SIGTERM)
                elapsed = time.monotonic() - killed
                assert elapsed < 4
                sender.join(3)
                assert sender.exitcode == -signal.SIGKILL
                for fd in helpers:
                    assert select.select([fd], [], [], 3)[0], 'capture or encoder survived sender death'
                with pytest.raises(ConnectionRefusedError):
                    socket.create_connection(address, timeout=1).close()
            finally:
                if sender.is_alive():
                    sender.kill()
                    sender.join(3)
                sender.close()
    assert abs(renewal.value - 120) <= 2 if after_renewal else renewal.value == 0
    print(f'{returned} returns, frozen={frozen}, {reason}, renewed timeout {renewal.value} s, '
          f'simulated recovery {elapsed:.3f} s')


@watchdog_session
@pytest.mark.parametrize('encoder', ['pipewire'])
@pytest.mark.parametrize('fault', ['responsive', 'suspended', 'frozen picture', *PROBE_FAILURES])
def test_watchdog_session_supervisor_loss(stream_receiver, monkeypatch, fault):
    from test_linux_n3_pipewire import generated_monitor

    ctx = multiprocessing.get_context('spawn')
    lease, running = ctx.Lock(), ctx.RawValue('b', True)
    renewal = ctx.RawValue('i', 0)
    after_renewal = os.getenv('N3_TEST_ENDURANCE') == '1'
    with generated_monitor(monkeypatch, 'resets', *n3.SIZE) as portal, \
            recovery_process(ctx, lease, running, fault, stream_receiver, renewal) as (owner, events, receive), \
            ExitStack() as cleanup:
        with network_lab() as control, socket.socket() as client:
            control.settimeout(5)
            client.bind(('127.0.0.1', 0))
            events.send(client.getsockname()[1])
            phase, address = receive()
            assert phase == 'listen'
            sender = ctx.Process(target=isolated_sender, args=(portal.cmd, control, None, client, address, renewal))
            sender.start()
            client.close()
            try:
                phase, supervisor, receiver, watchdog = receive(timeout=42 if after_renewal else 10)
                assert phase == 'armed' and len({owner, supervisor, receiver, watchdog}) == 4
                assert abs(renewal.value - 120) <= 2 if after_renewal else renewal.value == 0
                helpers = sender_helpers(sender, cleanup)
                assert not running.value
                events.send('crash')
                assert receive() == ('restart', owner)
                assert receive() == 'awaiting rollback' and running.value
                sender.join(6)
                assert sender.exitcode == 0
                for fd in helpers:
                    assert select.select([fd], [], [], 1)[0], 'capture or encoder survived supervisor death'
                with pytest.raises(ConnectionRefusedError):
                    socket.create_connection(address, timeout=1).close()
                assert lab_request(control, b'check') == b'active'
                assert not lease.acquire(False)
            finally:
                if sender.is_alive():
                    sender.kill()
                    sender.join(3)
                sender.close()
        # Only a successful namespace exit confirms the original snapshot and no checkpoint.
        check_recovery_video(stream_receiver, 'nvenc', fault, lease, events, receive)
        if fault in VIDEO_FAILURES:
            assert receive() == 'display recovery unconfirmed' and running.value
        else:
            status, exits = receive()
            assert status == -signal.SIGKILL and watchdog in exits
            assert exits[receiver] == (-signal.SIGKILL if fault == 'suspended' else -signal.SIGTERM)

    with recovery_process(ctx, lease, running, 'clean') as (_, _, retry):
        if fault in VIDEO_FAILURES:
            assert retry() == 'display busy'
        else:
            assert retry()[0] == 'restart' and retry() == (0, {})
    print(f'Supervisor lost, {fault}, renewed timeout {renewal.value} s, retry decision verified')
