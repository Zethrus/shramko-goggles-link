# SPDX-License-Identifier: AGPL-3.0-or-later
"""Run only inside the private filesystem and network created by n3_network_namespace.sh."""
import os
import socket
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

if (__file__ != '/src/check.py' or os.environ.get('DBUS_SYSTEM_BUS_ADDRESS') != 'unix:path=/run/n3-test-bus'
        or {p.name for p in Path('/sys/class/net').iterdir()} != {'lo', 'n3lab0', 'n3peer0'}):
    sys.exit('Use bash tests/n3_network_namespace.sh renew|expire')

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
    return profiles.splitlines(), state, [a for row in addresses for a in row['addr_info']], net.routes('n3lab0')


def run_video(maintain):
    frames = 105 * n3.FPS
    arrivals = []
    timeouts = []
    longest = 0

    def check_session():
        nonlocal longest
        tick = time.monotonic()
        maintain()
        longest = max(longest, time.monotonic() - tick)
        # Read back NetworkManager's creation-relative timeout just after each renewal.
        if tick - start >= 32 + 30 * len(timeouts):
            timeouts.append(deadline())

    # No graphics devices are exposed in the namespace.
    n3.video.nvenc_output = lambda: ['-c:v', 'libx264', '-preset', 'ultrafast', '-tune', 'zerolatency',
                                    '-x264-params', 'aud=1:keyint=120:scenecut=0']

    def receive(peer):
        with peer, peer.makefile('rb') as stream:
            peer.settimeout(8)
            peer.sendall(b'N3H\x01')
            n3.verify_live(stream, frames, arrivals)

    with socket.socket() as listener, ThreadPoolExecutor(1) as pool:
        listener.bind(('127.0.0.1', 0))
        listener.listen(1)
        listener.settimeout(3)
        with socket.create_connection(listener.getsockname(), timeout=2) as sender:
            peer, address = listener.accept()
            assert address == sender.getsockname()
            result = pool.submit(receive, peer)
            assert n3.send_recovering(lambda: sender, frames, endurance=True, check_session=check_session) == frames
            result.result(timeout=12)
    assert len(arrivals) == frames and arrivals[-1] - arrivals[0] > 90
    assert len(timeouts) == 3 and all(abs(t - target) <= 2 for t, target in zip(timeouts, (120, 150, 180)))
    gap = max(b - a for a, b in zip(arrivals, arrivals[1:]))
    print(f'Rollback timeouts {timeouts} s, longest maintenance call {longest * 1000:.1f} ms')
    print(f'{frames} decoded frames, largest arrival gap {gap * 1000:.1f} ms')


# Only the USB identity and topology are synthetic. Read the kernel's actual ifindex.
dev = Path('/tmp/usb')
nic = dev / 'interface/net/n3lab0'
nic.parent.mkdir(parents=True)
nic.symlink_to('/sys/class/net/n3lab0')
(dev / 'devnum').write_text('1')
n3.inspect_adapter = lambda: (nic, [], 1, 'Goggles N3', '0020')
before = snapshot()
assert before[1].startswith(b'30 ') and not before[2] and not checkpoints()
start = time.monotonic()
expired = False
try:
    with net.temporary_address(dbus) as (name, configured, maintain):
        assert name == 'n3lab0' and configured() and deadline() == 90
        assert any(a['local'] == str(net.HOST.ip) and a['prefixlen'] == 24 for a in snapshot()[2])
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
net.wait_for(lambda: not checkpoints() and snapshot() == before, 'Namespace was not restored')
print('PASS  Original profiles, device state, IPv4 addresses and routes verified. No checkpoint remains.')
