# SPDX-License-Identifier: AGPL-3.0-or-later
"""Run only inside the private filesystem and network created by n3_network_namespace.sh."""
import os
import re
import signal
import socket
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path

if (__file__ != '/src/check.py' or os.environ.get('DBUS_SYSTEM_BUS_ADDRESS') != 'unix:path=/run/n3-test-bus'
        or {p.name for p in Path('/sys/class/net').iterdir()} != {'lo', 'n3lab0', 'n3peer0'}):
    sys.exit('Use bash tests/n3_network_namespace.sh renew|expire|session|crash|crash-renewed|profile')

import dbus  # noqa: E402

sys.path.insert(0, '/src')
from linux import n3_network as net  # noqa: E402

n3 = net.n3
bus = dbus.SystemBus()
manager = bus.get_object(net.NM, '/org/freedesktop/NetworkManager')
props = 'org.freedesktop.DBus.Properties'


def checkpoints():
    return dbus.Interface(manager, props).Get(net.NM, 'Checkpoints')


def deadline():
    checkpoint, = checkpoints()
    obj = bus.get_object(net.NM, checkpoint)
    return int(dbus.Interface(obj, props).Get(net.NM + '.Checkpoint', 'RollbackTimeout'))


def snapshot():
    profiles = subprocess.check_output(['nmcli', '-t', '-f', 'UUID,DEVICE', 'connection', 'show'])
    state = subprocess.check_output(['nmcli', '-g', 'GENERAL.STATE', 'device', 'show', 'n3lab0'])
    addresses = net.ip('-4', 'address', 'show', 'dev', 'n3lab0')
    saved = {f.name: f.read_bytes() for f in Path('/etc/NetworkManager/system-connections').glob('*.nmconnection')}
    return profiles.splitlines(), state, [a for row in addresses for a in row['addr_info']], net.routes('n3lab0'), saved


@contextmanager
def address():
    with net.temporary_address(dbus) as (name, configured, maintain):
        assert name == 'n3lab0' and configured() and deadline() == 90
        assert any(a['local'] == str(net.HOST.ip) and a['prefixlen'] == 24 for a in snapshot()[2])
        yield name, configured, maintain


def run_video(maintain):
    frames = 105 * n3.FPS
    timeouts = []
    longest = 0

    def check_session():
        nonlocal longest
        tick = time.monotonic()
        renewed = maintain()
        longest = max(longest, time.monotonic() - tick)
        # Read back NetworkManager's creation-relative timeout just after each renewal.
        if renewed:
            timeouts.append(deadline())

    arrivals = n3.recovery_stream(None, frames, endurance=True, check_session=check_session).arrivals
    assert len(arrivals) == frames and arrivals[-1] - arrivals[0] > 90
    assert len(timeouts) == 3 and all(abs(t - target) <= 2 for t, target in zip(timeouts, (120, 150, 180)))
    gap = max(b - a for a, b in zip(arrivals, arrivals[1:]))
    print(f'Rollback timeouts {timeouts} s, longest maintenance call {longest * 1000:.1f} ms')
    print(f'{frames} decoded frames, largest arrival gap {gap * 1000:.1f} ms')


def run_session():
    from n3_loopback import run_recovery

    frames = 105 * n3.FPS
    timeouts = []

    # Use the capture helper's header and raw picture format without a desktop or GPU.
    source = ['bash', '-c', r'printf "SGL-PIPEWIRE 1920x1080\n"; exec "$@"', 'capture',
              'ffmpeg', '-v', 'error', '-nostdin', '-re', '-readrate_initial_burst', '0.001',
              *n3.synthetic_input(), '-f', 'rawvideo', 'pipe:1']

    def session(connect, run_reader):
        portal = n3.capture.PortalCapture(n3.FPS, 'unused', command=source)
        display = 'running'
        checked = False

        @contextmanager
        def network():
            with address() as (name, configured, maintain):
                def progress():
                    if maintain():
                        timeouts.append(deadline())

                try:
                    yield name, configured, progress
                finally:
                    assert checked and portal.proc.poll() is not None and configured()

        def reply(command):
            # Replies only. No device command is executed.
            nonlocal display, checked
            if 'setprop dji.glasses_service 0' in command:
                display = 'stopped'
            elif 'setprop dji.glasses_service 1' in command:
                assert display == 'stopped'
                display = 'running'
            elif 'getprop init.svc.dji_glasses' in command and display == 'running':
                checked = True
            return display

        def receiver(stream):
            assert n3.video.stop_stock_ui(reply)
            try:
                if run_reader is None:
                    portal.stop()  # Share revoked after the display was stopped.
                    return stream()
                return run_reader(stream)
            finally:
                assert n3.video.restore_stock_ui(reply)

        result = n3.run_offline_session(portal, frames, connect, network=network, receiver=receiver)
        assert result

    try:
        session(None, None)
    except ValueError as error:
        assert 'unavailable at receiver startup' in str(error)
    else:
        raise AssertionError('Revoked capture reached the sender')
    verify_rollback()

    start = time.monotonic()
    run_recovery('/tmp/receiver', frames, session)
    assert time.monotonic() - start > 90
    assert len(timeouts) == 3 and all(abs(t - target) <= 2 for t, target in zip(timeouts, (120, 150, 180)))
    print(f'Rollback timeouts {timeouts} s')


def verify_rollback():
    net.wait_for(lambda: not checkpoints() and snapshot() == before, 'Namespace was not restored')
    print('PASS  Original profiles, device state, IPv4 addresses and routes verified. No checkpoint remains.')


def watchdog_network():
    # The video test owns the other end. EOF rolls back even if its sender disappears.
    with socket.socket(fileno=0) as control:
        assert control.family == socket.AF_UNIX and control.type == socket.SOCK_SEQPACKET
        control.settimeout(15)
        with address() as (_, configured, maintain):
            while command := control.recv(8):
                if command == b'check':
                    assert configured()
                    control.sendall(b'active')
                elif command == b'frame':
                    control.sendall(str(deadline()).encode() if maintain() else b'-')
                else:
                    raise ValueError('Unknown network test message')
    verify_rollback()


def crash_sender(mode, ready_fd):
    with address() as (_, configured, maintain):
        frames = 0

        def progress():
            nonlocal frames
            if maintain() or (mode == 'crash' and frames == n3.FPS):
                assert configured()
                print(f'Sender ready after {frames} frames')
                os.write(ready_fd, b'1')
                signal.pause()
            frames += 1

        n3.recovery_stream(None, 45 * n3.FPS, endurance=True, check_session=progress)
        raise AssertionError('Sender was never interrupted')


def crash_test(mode):
    # Give the sender its own D-Bus connection. Only this observer survives the crash.
    observer, sender = socket.socketpair()
    cmd = [sys.executable, '-IBu', __file__, mode, str(sender.fileno())]
    with observer, sender, subprocess.Popen(cmd, pass_fds=(sender.fileno(),)) as child:
        sender.close()
        observer.settimeout(45)
        try:
            assert observer.recv(1) == b'1'
            timeout = deadline()
            assert abs(timeout - (90 if mode == 'crash' else 120)) <= 2
            print(f'Interrupting sender with rollback timeout {timeout} s')
        finally:
            start = time.monotonic()
            child.kill()
        assert child.wait(timeout=5) == -signal.SIGKILL

    # bind-activation releases the profile independently of checkpoint expiry.
    net.wait_for(lambda: snapshot() == before, 'Temporary profile outlived its D-Bus client')
    print(f'Original network state observed {time.monotonic() - start:.2f} s after SIGKILL')
    pending = checkpoints()
    if pending:
        for delay in (0, 5):
            time.sleep(delay)
            try:
                net.run(dbus)
            except ValueError as error:
                print(f'Early retry refused: {error}')
                match = re.search(r'checkpoint on n3lab0.*Retry in about (\d+) s', str(error))
                assert match and abs(int(match[1]) + time.monotonic() - start - 90) <= 3
                assert checkpoints() == pending and snapshot() == before
            else:
                raise AssertionError('Overlapping checkpoint allowed')
    while checkpoints() and time.monotonic() - start < net.CHECKPOINT_SECONDS + 10:
        time.sleep(.2)
    assert not checkpoints(), 'Checkpoint survived past the last renewal window'
    print(f'Checkpoint gone {time.monotonic() - start:.2f} s after SIGKILL')
    verify_rollback()
    with address():
        print('Temporary address activated again after expiry')
    verify_rollback()


# Only the USB identity and topology are synthetic. Read the kernel's actual ifindex.
dev = Path('/tmp/usb')
nic = dev / 'interface/net/n3lab0'
if len(sys.argv) == 2:
    nic.parent.mkdir(parents=True)
    nic.symlink_to('/sys/class/net/n3lab0')
    (dev / 'devnum').write_text('1')
n3.inspect_adapter = lambda: (nic, [], 1, 'Goggles N3', '0020')
if sys.argv[1] == 'profile':
    net.wait_for(lambda: snapshot()[1].startswith(b'70 '), 'Automatic profile did not start DHCP')
before = snapshot()
assert not before[2] and not checkpoints()
if sys.argv[1] == 'profile':
    uuid = subprocess.check_output(['nmcli', '-g', 'connection.uuid', 'connection', 'show', 'n3-auto']).strip()
    assert uuid + b':n3lab0' in before[0] and before[4]
else:
    assert before[1].startswith(b'30 ')
# No graphics devices are exposed in the namespace.
n3.video.nvenc_output = lambda: ['-c:v', 'libx264', '-preset', 'ultrafast', '-tune', 'zerolatency',
                                '-x264-params', 'aud=1:keyint=120:scenecut=0']

if sys.argv[1] in ('crash', 'crash-renewed', 'profile'):
    if len(sys.argv) == 2:
        if sys.argv[1] == 'profile':
            with address():
                print('Stopping normally with a saved DHCP profile')
            verify_rollback()
            try:
                with address():
                    print('Interrupting the temporary address test')
                    signal.raise_signal(signal.SIGINT)
            except KeyboardInterrupt:
                verify_rollback()
            else:
                raise AssertionError('Interrupt was not delivered')
        crash_test(sys.argv[1])
    else:
        crash_sender(sys.argv[1], int(sys.argv[2]))
    sys.exit(0)
if sys.argv[1] == 'watchdog':
    watchdog_network()
    sys.exit(0)
if sys.argv[1] == 'session':
    run_session()
    verify_rollback()
    sys.exit(0)

start = time.monotonic()
expired = False
try:
    with address() as (_, configured, maintain):
        if sys.argv[1] == 'expire':
            while checkpoints() and time.monotonic() - start < 100:
                time.sleep(.2)
            elapsed = time.monotonic() - start
            assert 89 <= elapsed < 100 and not checkpoints()
            expired = True
            print(f'Automatic expiry after {elapsed:.2f} s')
        else:
            run_video(maintain)
            assert configured() and deadline() >= 175
except RuntimeError as error:
    if not expired or not isinstance(error.__cause__, dbus.DBusException):
        raise
    assert error.__cause__.get_dbus_name() == net.NM + '.InvalidArguments'
    assert 'Original connection and routes verified.' in str(error)
    print(error)
verify_rollback()
