"""Temporary N3 address check on NetworkManager with optional ICMP. AGPL-3.0-or-later."""
import ipaddress
import json
import math
import re
import subprocess
import sys
import time
from contextlib import contextmanager, nullcontext
from pathlib import Path

if __package__:
    from . import n3_linux as n3
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import n3_linux as n3

HOST = ipaddress.IPv4Interface('192.168.60.1/24')
NM = 'org.freedesktop.NetworkManager'
CHECKPOINT_SECONDS = 90
DHCP_RETRY_SECONDS = 210


def ip(*args):
    return json.loads(subprocess.check_output(['ip', '-j', *args], timeout=4))


def routes(nic):
    defaults = set()
    overlaps = []
    for family in ('-4', '-6'):
        for row in ip(family, 'route', 'show', 'table', 'all'):
            dst = row.get('dst', 'default')
            if dst == 'default':
                if row.get('dev') == nic:
                    raise ValueError('The N3 adapter carries a default route.')
                defaults.add((family, row.get('table'), row.get('dev'), row.get('gateway'), row.get('metric')))
            elif family == '-4' and ipaddress.ip_network(dst, strict=False).overlaps(HOST.network):
                overlaps.append(row)
    return defaults, overlaps


def check_addresses(nic):
    for row in ip('address', 'show'):
        for addr in row['addr_info']:
            a = ipaddress.ip_interface(f"{addr['local']}/{addr['prefixlen']}")
            if (row['ifname'] == nic and not a.ip.is_link_local) or (
                    a.version == 4 and a.network.overlaps(HOST.network)):
                raise ValueError('Existing adapter address or subnet conflict.')


def wait_for(condition, message):
    for _ in range(60):
        if condition():
            return
        time.sleep(.2)
    raise ValueError(message)


def check_checkpoints(dbus, bus, checkpoints, path, nic):
    props = 'org.freedesktop.DBus.Properties'
    for checkpoint in checkpoints():
        try:
            obj = bus.get_object(NM, checkpoint)
            info = dbus.Interface(obj, props).GetAll(NM + '.Checkpoint', timeout=5)
        except dbus.DBusException:
            # The checkpoint may have expired between listing and reading it.
            if checkpoint not in checkpoints():
                continue
            raise
        if path not in info['Devices']:
            continue
        message = f'NetworkManager already has a checkpoint on {nic}. Leave it in place. '
        timeout = info['RollbackTimeout']
        if timeout:
            remaining = math.ceil(info['Created'] / 1000 + timeout - time.clock_gettime(time.CLOCK_BOOTTIME))
            if remaining > 0:
                raise ValueError(message + f'Retry in about {remaining} s unless another session renews it.')
        raise ValueError(message + 'Retry after the checkpoint clears.')


@contextmanager
def temporary(manager, device, path, settings, nic, before, profile, saved, same_device, create_checkpoint, checkpoints):
    """NetworkManager keeps the checkpoint if the process dies mid-test."""
    renew_at = time.clock_gettime(time.CLOCK_BOOTTIME) + CHECKPOINT_SECONDS / 3
    checkpoint = create_checkpoint()
    try:
        if not same_device() or profile() != saved or routes(nic) != (before, []):
            raise ValueError('The adapter or routes changed before the test.')
        check_addresses(nic)
    except BaseException:
        manager.CheckpointDestroy(checkpoint, timeout=60)
        raise
    try:
        print(f'Testing temporary host address on {nic}...', flush=True)
        _, active, _ = manager.AddAndActivateConnection2(
            settings, path, '/', {'persist': 'volatile', 'bind-activation': 'dbus-client'})

        def active_on_target():
            if not same_device():
                raise ValueError('The N3 was disconnected or replaced.')
            return (device.Get(NM + '.Device', 'ActiveConnection') == active
                    and device.Get(NM + '.Device', 'State') in (70, 100))

        wait_for(active_on_target, 'Temporary profile did not activate.')
        # Some RNDIS connections start DHCP even when the new profile requests manual IPv4.
        if device.Get(NM + '.Device', 'State') == 70 and not routes(nic)[1]:
            check_addresses(nic)
            if not active_on_target():
                raise ValueError('Temporary profile changed during activation.')
            subprocess.run(['nmcli', '-w', '5', 'device', 'modify', nic, 'ipv4.method', 'manual',
                            'ipv4.addresses', str(HOST), 'ipv4.never-default', 'yes'],
                           check=True, timeout=8, stdout=subprocess.DEVNULL)

        def configured():
            if not active_on_target():
                return False
            defaults, links = routes(nic)
            if defaults != before or any(r.get('dev') != nic for r in links):
                raise ValueError('A conflicting network route appeared.')
            return any(r['dst'] == str(HOST.network) and r.get('prefsrc') == str(HOST.ip) for r in links)

        wait_for(configured, 'NetworkManager did not install the expected connected route.')
        print(f'Verified {HOST} and the local route on {nic}. Default routes unchanged.', flush=True)

        def maintain():
            """Called on frame progress only. A stalled sender must lose its temporary address."""
            nonlocal renew_at
            now = time.clock_gettime(time.CLOCK_BOOTTIME)
            if now < renew_at:
                return
            try:
                if not configured():
                    raise ValueError('Temporary address or connection lost.')
                manager.CheckpointAdjustRollbackTimeout(checkpoint, CHECKPOINT_SECONDS, timeout=5)
            except Exception as exc:
                # A checkpoint timeout must stop the session, even if the sender retries TCP timeouts.
                raise ValueError(f'Could not renew the N3 network checkpoint. {exc}') from exc
            renew_at = now + CHECKPOINT_SECONDS / 3
            return True

        yield nic, configured, maintain
    finally:
        # NetworkManager removes an expired checkpoint before the client can roll it back.
        rollback_error = None
        try:
            result = manager.CheckpointRollback(checkpoint, timeout=60)
        except Exception as exc:
            rollback_error = exc
        try:
            if rollback_error is None and result.get(path) != 0:
                raise ValueError('NetworkManager reported a checkpoint rollback failure.')
            # A previously disconnected RNDIS adapter can retry DHCP for about three minutes.
            for second in range(DHCP_RETRY_SECONDS + 1):
                if not same_device():
                    raise ValueError('Original connection could not be verified. The N3 was disconnected or replaced.')
                current = profile()
                if current == saved and routes(nic) == (before, []):
                    break
                if second >= 12:
                    state = device.Get(NM + '.Device', 'State')
                    if (second == DHCP_RETRY_SECONDS or saved is not None or current in (None, 'manual')
                            or routes(nic) != (before, []) or state == 100 or (second == 12 and state != 70)):
                        raise ValueError('Original connection or routes could not be verified.')
                    if second == 12:
                        print('Waiting for NetworkManager DHCP retries to finish. Keep the N3 connected.', flush=True)
                time.sleep(1)
            # A matching profile and route table can still hide an address without a prefix route.
            check_addresses(nic)
            if checkpoint in checkpoints():
                raise ValueError('The temporary NetworkManager checkpoint still exists.')
        except Exception as exc:
            raise RuntimeError(f'Restoration unconfirmed. Check the N3 adapter in NetworkManager. {exc}') from exc
        if rollback_error is not None:
            raise RuntimeError('Checkpoint rollback request failed. Original connection and routes verified. '
                               f'{rollback_error}') from rollback_error
        print('Original connection and routes verified.', flush=True)


def temporary_address(dbus):
    """Return a bounded address check. An existing address never authorizes traffic."""
    nic, addresses, number, product, pid = n3.inspect_adapter()
    if pid != f'{n3.duml.PID:04x}' or not re.fullmatch(r'(?:DJI[ _]*)?Goggles[ _]*N3(?:[ _-].*)?', product, re.I):
        raise ValueError('Unrecognized N3 USB identity. No changes made.')
    if any(not a.ip.is_link_local for a in addresses):
        return nullcontext()
    name = nic.name
    idx = (nic / 'ifindex').read_text()
    dev = nic.parents[2]
    bus = dbus.SystemBus()
    root = bus.get_object(NM, '/org/freedesktop/NetworkManager')
    manager = dbus.Interface(root, NM)
    path = manager.GetDeviceByIpIface(name)
    obj = bus.get_object(NM, path)
    props = dbus.Interface(obj, 'org.freedesktop.DBus.Properties')

    def checkpoints():
        return dbus.Interface(root, 'org.freedesktop.DBus.Properties').Get(NM, 'Checkpoints', timeout=5)

    def create_checkpoint():
        check_checkpoints(dbus, bus, checkpoints, path, name)
        print('Requesting a NetworkManager checkpoint. Approve the desktop prompt if shown.', flush=True)
        try:
            return manager.CheckpointCreate([path], CHECKPOINT_SECONDS, 0, timeout=120)
        except dbus.DBusException as exc:
            if exc.get_dbus_name() == NM + '.InvalidArguments':
                # A competing session can start while authorization is pending.
                check_checkpoints(dbus, bus, checkpoints, path, name)
            raise

    def profile():
        state = props.Get(NM + '.Device', 'State')
        if state == 30:  # disconnected
            return None
        if state not in (70, 100):  # acquiring an address or activated
            return 'pending'
        active = props.Get(NM + '.Device', 'ActiveConnection')
        current = dbus.Interface(bus.get_object(NM, active), 'org.freedesktop.DBus.Properties')
        conn = current.Get(NM + '.Connection.Active', 'Connection')
        config = dbus.Interface(bus.get_object(NM, conn), NM + '.Settings.Connection').GetSettings()
        if config['ipv4']['method'] != 'auto' or config['ipv4'].get('address-data'):
            return 'manual'
        return config['connection']['uuid']

    saved = profile()
    if saved in ('pending', 'manual'):
        raise ValueError('Wait for a stable, automatic NetworkManager profile. No changes made.')

    def same_device():
        return (nic.exists() and (nic / 'ifindex').read_text() == idx
                and int((dev / 'devnum').read_text()) == number and manager.GetDeviceByIpIface(name) == path)

    defaults, conflicts = routes(name)
    if conflicts:
        raise ValueError(f'An existing route overlaps {HOST.network}. No changes made.')
    check_addresses(name)

    settings = {
        'connection': {'id': 'N3 temporary host test', 'type': '802-3-ethernet',
                       'interface-name': name, 'autoconnect': False},
        '802-3-ethernet': {'cloned-mac-address': 'preserve'},
        'ipv4': {'method': 'manual', 'never-default': True,
                 'address-data': dbus.Array([{'address': str(HOST.ip), 'prefix': dbus.UInt32(HOST.network.prefixlen)}],
                                            signature='a{sv}')},
        'ipv6': {'method': 'disabled'},
    }

    return temporary(manager, props, path, settings, name, defaults, profile, saved, same_device,
                     create_checkpoint, checkpoints)


def ping_peer(nic, configured, count):
    peer = n3.video.RX_HOST
    route = ip('-4', 'route', 'get', peer, 'oif', nic)
    if (len(route) != 1 or route[0].get('dev') != nic or route[0].get('gateway')
            or route[0].get('prefsrc') != str(HOST.ip) or not configured()):
        raise ValueError('No direct route to the N3 through the temporary address. Skipping ping.')
    result = subprocess.run(['ping', '-4', '-n', '-I', nic, '-c', str(count), '-W', '1', peer], timeout=8)
    if not configured():
        raise ValueError('The N3 connection changed during ping.')
    if result.returncode == 1:
        neighbors = ip('-4', 'neigh', 'show', 'to', peer, 'dev', nic)
        states = [state for row in neighbors for state in row.get('state', [])]
        raise ValueError('No ICMP reply. Neighbor state: ' + (', '.join(states) or 'unknown'))
    result.check_returncode()


def run_endurance(dbus, *, flight=False):
    renewals = 0
    with temporary_address(dbus) as link:
        if link is None:
            raise ValueError('Existing IPv4 configuration left unchanged. Endurance test skipped.')
        nic, configured, maintain = link

        def check_session():
            nonlocal renewals
            if maintain():
                if flight:
                    ping_peer(nic, configured, 1)
                renewals += 1
                print(f'Checkpoint renewal {renewals} confirmed.', flush=True)

        frames = n3.ENDURANCE_FRAMES
        if flight:
            ping_peer(nic, configured, 1)
            with n3.share_monitor(frames) as portal:
                profile = n3.recovery_stream(portal, frames, endurance=True, check_session=check_session)
            ping_peer(nic, configured, 1)
            n3.report_rate(portal)
            profile.report(portal.capture_gaps)
            print(f'N3 connectivity confirmed at all {renewals + 2} checks.', flush=True)
        else:
            print('Generating five minutes of 1080p60 video on localhost only.', flush=True)
            profile = n3.recovery_stream(None, frames, endurance=True, check_session=check_session)
        if not configured() or not renewals:
            raise ValueError('Temporary N3 connection or checkpoint renewal unconfirmed.')
    arrivals = profile.arrivals
    gap = max(b - a for a, b in zip(arrivals, arrivals[1:]))
    print(f'PASS  {frames} frames decoded locally in {arrivals[-1] - arrivals[0]:.2f} s, '
          f'longest gap {gap * 1000:.2f} ms, {renewals} checkpoint renewals.')


def run(dbus, ping=False):
    with temporary_address(dbus) as link:
        if link is None:
            if ping:
                raise ValueError('Existing IPv4 configuration left unchanged. Temporary ping test skipped.')
            print('Existing IPv4 configuration left unchanged.')
            return
        if not ping:
            return
        nic, configured, _ = link
        ping_peer(nic, configured, 3)
        print('Received an ICMP reply. Video support is untested.', flush=True)


if __name__ == '__main__':
    if sys.argv[1:] not in (['--network-test'], ['--ping-test'], ['--network-endurance'], ['--flight-test']):
        sys.exit('Use linux/n3_linux.py --network-test, --ping-test, --network-endurance or --flight-test.')
    try:
        import dbus
    except ImportError:
        sys.exit('Install python-dbus for the system Python to run the NetworkManager test.')
    try:
        if sys.argv[1] in ('--network-endurance', '--flight-test'):
            run_endurance(dbus, flight=sys.argv[1] == '--flight-test')
        else:
            run(dbus, ping=sys.argv[1] == '--ping-test')
    except KeyboardInterrupt:
        sys.exit('Interrupted. Check the adapter if restoration was not confirmed.')
    except (OSError, ValueError, RuntimeError, KeyError, subprocess.SubprocessError, dbus.DBusException) as error:
        sys.exit(f'FAIL  {error}')
