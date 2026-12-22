"""NetworkManager and kernel snapshots are faked. No live changes, even on Linux."""
import subprocess
from types import SimpleNamespace

import pytest

from linux import n3_network as net


class BusError(Exception):
    def get_dbus_name(self):
        return net.NM + '.InvalidArguments'


@pytest.fixture
def nm(tmp_path, monkeypatch):
    dev = tmp_path / '3-4'
    nic = dev / '3-4:1.0' / 'net' / 'usb0'
    nic.mkdir(parents=True)
    (dev / 'devnum').write_text('14')
    (nic / 'ifindex').write_text('20')
    monkeypatch.setattr(net.n3, 'inspect_adapter', lambda: (nic, [], 14, 'Goggles_N3 -PRIVATE', '0020'))
    state = SimpleNamespace(active=False, events=[], messages=[], routes=[], addresses=[], rollback=0,
                            seconds=0, deadline=None, renewals=[], pending={},
                            route={'dev': 'usb0', 'prefsrc': '192.168.60.1'})
    state.now = lambda: state.seconds
    monkeypatch.setattr(net, 'time', SimpleNamespace(sleep=lambda _: None, CLOCK_BOOTTIME=7,
                                                    clock_gettime=lambda clock: state.now()))
    path = '/Devices/3'

    def expire():
        if state.deadline is not None and state.now() >= state.deadline:
            state.events.append('expired')
            state.active = False
            state.deadline = None

    def ip(*args):
        if args == ('address', 'show'):
            return state.addresses
        if args == ('-4', 'route', 'get', '192.168.60.2', 'oif', 'usb0'):
            assert state.active
            return [state.route]
        if args == ('-4', 'neigh', 'show', 'to', '192.168.60.2', 'dev', 'usb0'):
            assert state.active
            return [{'state': ['FAILED']}]
        if args[0] == '-6':
            return []
        assert args == ('-4', 'route', 'show', 'table', 'all')
        if state.active:
            return [{'dev': 'usb0', 'dst': '192.168.60.0/24', 'prefsrc': '192.168.60.1'}] + state.routes
        return state.routes

    def checkpoint(devices, seconds, flags, timeout):
        assert devices == [path] and seconds == 90 and flags == 0
        state.events.append('checkpoint')
        state.deadline = state.now() + seconds
        return '/checkpoint'

    def adjust(checkpoint, seconds, timeout):
        assert checkpoint == '/checkpoint' and seconds == 90 and 0 < timeout < 30
        expire()
        if state.deadline is None:
            raise ValueError('Missing checkpoint')
        state.renewals.append(state.now())
        state.deadline = state.renewals[-1] + seconds

    def activate(settings, device, specific, options):
        assert device == path and settings['connection']['interface-name'] == 'usb0'
        assert settings['connection']['autoconnect'] is False
        assert options == {'persist': 'volatile', 'bind-activation': 'dbus-client'}
        assert settings['ipv4'] == {'method': 'manual', 'never-default': True,
                                   'address-data': [{'address': '192.168.60.1', 'prefix': 24}]}
        state.events.append('activate')
        state.active = True
        return '/test', '/active', {}

    def rollback(checkpoint, timeout):
        assert checkpoint == '/checkpoint'
        expire()
        state.events.append('rollback')
        if state.deadline is None:
            raise ValueError('Missing checkpoint')
        state.deadline = None
        state.active = False
        return {path: state.rollback}

    def get(interface, key):
        expire()
        return {'State': 100 if state.active else 30, 'ActiveConnection': '/active'}[key]

    monkeypatch.setattr(net, 'ip', ip)
    # Keep the network fake isolated so the loopback test can run FFmpeg.
    monkeypatch.setattr(net, 'subprocess', SimpleNamespace(
        DEVNULL=subprocess.DEVNULL, run=lambda *a, **kw: pytest.fail('unexpected network subprocess')))
    state.Get = get
    state.GetDeviceByIpIface = lambda name: path
    state.CheckpointCreate = checkpoint
    state.CheckpointAdjustRollbackTimeout = adjust
    state.AddAndActivateConnection2 = activate
    state.CheckpointRollback = rollback
    state.CheckpointDestroy = lambda path, timeout: state.events.append('discard')
    root = SimpleNamespace(Get=lambda interface, key, timeout: list(state.pending))
    state.get_object = lambda service, path: (
        root if path == '/org/freedesktop/NetworkManager' else state.pending.get(path, state))
    state.SystemBus = lambda: state
    state.Interface = lambda obj, kind: state if kind == net.NM else obj
    state.DBusException = BusError
    state.Array = lambda rows, signature: rows
    state.UInt32 = int
    return state


def test_network_test_uses_one_volatile_profile_then_rolls_back(nm):
    net.run(nm)
    assert nm.events == ['checkpoint', 'activate', 'rollback']
    assert not nm.renewals


def pending_checkpoint(devices, timeout=90):
    return SimpleNamespace(GetAll=lambda *a, **kw: {
        'Devices': devices, 'Created': 100_000, 'RollbackTimeout': timeout})


@pytest.mark.parametrize('run', [
    net.run, lambda nm: net.run(nm, ping=True), net.run_endurance, lambda nm: net.run_endurance(nm, flight=True)])
def test_matching_checkpoint_blocks_before_authorization(nm, capsys, run):
    nm.seconds = 151.7
    nm.pending['/other'] = pending_checkpoint(['/Devices/30'])
    nm.pending['/prior'] = pending_checkpoint(['/Devices/4', '/Devices/3'], timeout=120)
    with pytest.raises(ValueError, match='checkpoint on usb0.*Retry in about 69 s'):
        run(nm)
    assert not nm.events and not capsys.readouterr().out


@pytest.mark.parametrize('timeout', [0, 90])
def test_untimed_or_overdue_checkpoint_never_promises_a_retry_time(nm, timeout):
    nm.seconds = 191
    nm.pending['/prior'] = pending_checkpoint(['/Devices/3'], timeout)
    with pytest.raises(ValueError, match='Retry after the checkpoint clears'):
        net.run(nm)
    assert not nm.events


def test_unrelated_checkpoint_is_untouched(nm):
    nm.pending['/other'] = pending_checkpoint(['/Devices/30'])
    net.run(nm)
    assert nm.events == ['checkpoint', 'activate', 'rollback']
    assert list(nm.pending) == ['/other']


@pytest.mark.parametrize('expired', [False, True])
def test_checkpoint_read_error_only_ignored_after_expiry(nm, expired):
    def read(*args, **kwargs):
        if expired:
            nm.pending.clear()
        raise BusError('read failed')

    nm.pending['/prior'] = SimpleNamespace(GetAll=read)
    if expired:
        net.run(nm)
        assert nm.events == ['checkpoint', 'activate', 'rollback']
    else:
        with pytest.raises(BusError, match='read failed'):
            net.run(nm)
        assert not nm.events


@pytest.mark.parametrize('conflict', [True, False])
def test_checkpoint_appears_during_authorization(nm, conflict):
    def race(*args, **kwargs):
        if conflict:
            nm.pending['/prior'] = pending_checkpoint(['/Devices/3'])
        raise BusError('creation failed')

    nm.CheckpointCreate = race
    with pytest.raises(ValueError if conflict else BusError,
                       match='checkpoint on usb0' if conflict else 'creation failed'):
        net.run(nm)
    assert not nm.events


@pytest.mark.parametrize('fault', [None, 'video', 'link', 'rollback', 'no progress'])
def test_network_endurance_requires_progress_and_verified_rollback(nm, monkeypatch, capsys, fault):
    def stream(portal, frames, *, endurance, check_session):
        assert nm.active and portal is None and frames == 18000 and endurance
        if fault != 'no progress':
            for nm.seconds in range(300):
                check_session()
        if fault == 'video':
            raise ValueError('decode failed')
        if fault == 'link':
            nm.Get = lambda iface, key: 30
        return SimpleNamespace(arrivals=[0, 300])

    monkeypatch.setattr(net.n3, 'recovery_stream', stream)
    nm.rollback = int(fault == 'rollback')
    if fault:
        with pytest.raises((ValueError, RuntimeError), match='unconfirmed|decode failed'):
            net.run_endurance(nm)
        assert 'PASS' not in capsys.readouterr().out
    else:
        net.run_endurance(nm)
        assert nm.renewals == list(range(30, 300, 30))
        assert 'Original connection and routes verified.\nPASS' in capsys.readouterr().out
    assert nm.events == ['checkpoint', 'activate', 'rollback'] and not nm.active


@pytest.mark.parametrize('fault', [None, 'first', 'during', 'last', 'cancel', 'route', 'interrupt', 'rollback'])
def test_flight_checks_n3_and_stops_sharing_before_rollback(nm, monkeypatch, capsys, fault):
    portal = net.n3.capture.PortalCapture(60, 'unused')

    def ping(cmd, timeout):
        assert nm.active and timeout <= 8
        assert cmd == ['ping', '-4', '-n', '-I', 'usb0', '-c', '1', '-W', '1', '192.168.60.2']
        stage = 'last' if 'stop' in nm.events else 'during' if 'share' in nm.events else 'first'
        nm.events.append(stage)
        return subprocess.CompletedProcess(cmd, int(stage == fault))

    def start():
        nm.events.append('share')
        if fault == 'cancel':
            raise net.n3.capture.PortalError('cancelled')
        return 1920, 1080

    def stream(source, frames, *, endurance, check_session):
        assert source is portal and frames == 18000 and endurance
        assert portal.cmd[-2:] == ['--rate-sample', '18000']
        if fault == 'interrupt':
            raise KeyboardInterrupt
        if fault == 'route':
            nm.route['dev'] = 'eth0'
        for nm.seconds in range(300):
            check_session()
        return SimpleNamespace(arrivals=[0, 300], report=lambda gaps: nm.events.append('report'))

    monkeypatch.setattr(net.subprocess, 'run', ping)
    monkeypatch.setattr(net.n3.capture, 'PortalCapture', lambda *args, **kw: portal)
    monkeypatch.setattr(portal, 'start', start)
    monkeypatch.setattr(portal, 'stop', lambda: nm.events.append('stop'))
    monkeypatch.setattr(net.n3, 'recovery_stream', stream)
    nm.rollback = int(fault == 'rollback')
    if fault:
        error = {'cancel': net.n3.capture.PortalError, 'interrupt': KeyboardInterrupt,
                 'rollback': RuntimeError}.get(fault, ValueError)
        with pytest.raises(error):
            net.run_endurance(nm, flight=True)
        assert 'PASS' not in capsys.readouterr().out
        assert nm.events[-1] == 'rollback'
        assert nm.events.count('share') == nm.events.count('stop') == int(fault != 'first')
        assert ('report' in nm.events) == (fault == 'rollback')
        if fault == 'route':
            assert 'during' not in nm.events
    else:
        net.run_endurance(nm, flight=True)
        assert nm.events == (['checkpoint', 'activate', 'first', 'share'] + ['during'] * 9
                             + ['stop', 'last', 'report', 'rollback'])
        assert 'all 11 checks' in capsys.readouterr().out
    assert not nm.active


def test_checkpoint_expires_without_progress(nm):
    with pytest.raises(RuntimeError, match='Original connection and routes verified.*Missing checkpoint'):
        with net.temporary_address(nm) as (_, configured, _):
            nm.seconds = 89
            assert configured()
            nm.seconds = 90
            assert not configured()
    assert nm.events == ['checkpoint', 'activate', 'expired', 'rollback']
    assert not nm.active and not nm.renewals


@pytest.mark.parametrize('expired', [False, True])
@pytest.mark.parametrize('leftover', ['address', 'route', 'checkpoint', 'changed device'])
def test_rollback_requires_independent_verification(nm, capsys, expired, leftover):
    with pytest.raises(RuntimeError, match='Restoration unconfirmed'):
        with net.temporary_address(nm):
            if expired:
                nm.seconds = 90
            if leftover == 'address':
                nm.addresses.append({'ifname': 'usb0', 'addr_info': [{'local': '192.168.60.1', 'prefixlen': 24}]})
            elif leftover == 'route':
                nm.routes.append({'dev': 'usb0', 'dst': '192.168.60.0/24'})
            elif leftover == 'checkpoint':
                nm.pending['/checkpoint'] = pending_checkpoint(['/Devices/3'])
            else:
                nm.GetDeviceByIpIface = lambda name: '/Devices/4'
    assert 'Original connection and routes verified.' not in capsys.readouterr().out


def test_rollback_checkpoint_list_unavailable(nm, capsys):
    def unavailable(*args, **kwargs):
        raise BusError('cannot confirm checkpoint removal')

    with pytest.raises(RuntimeError, match='Restoration unconfirmed.*cannot confirm checkpoint removal'):
        with net.temporary_address(nm):
            nm.get_object(net.NM, '/org/freedesktop/NetworkManager').Get = unavailable
    assert nm.events == ['checkpoint', 'activate', 'rollback']
    assert 'Original connection and routes verified.' not in capsys.readouterr().out


def test_checkpoint_renewal_is_bounded_over_two_hours(nm):
    with net.temporary_address(nm) as (_, configured, maintain):
        for nm.seconds in range(7201):
            maintain()
            assert nm.seconds < nm.deadline <= nm.seconds + 90
        assert configured()
        assert nm.renewals == list(range(30, 7201, 30))
    assert nm.events == ['checkpoint', 'activate', 'rollback']
    assert not nm.active and nm.deadline is None


@pytest.mark.parametrize('fault', ['route', 'replacement', 'profile'])
def test_checkpoint_does_not_renew_a_changed_link(nm, fault):
    with pytest.raises(ValueError, match='Could not renew'):
        with net.temporary_address(nm) as (_, _, maintain):
            nm.seconds = 30
            if fault == 'route':
                nm.routes.append({'dev': 'wlan0', 'dst': 'default'})
            elif fault == 'replacement':
                nm.GetDeviceByIpIface = lambda name: '/Devices/4' if nm.active else '/Devices/3'
            else:
                nm.Get = lambda interface, key: 30
            try:
                maintain()
            finally:
                nm.routes.clear()
    assert not nm.renewals and nm.events[-1] == 'rollback'


@pytest.mark.parametrize('outcome', [0, 1, 2, 'timeout'])
def test_ping_is_bound_to_n3_and_always_rolls_back(nm, monkeypatch, outcome):
    def ping(cmd, timeout):
        assert nm.active and timeout <= 10
        assert cmd == ['ping', '-4', '-n', '-I', 'usb0', '-c', '3', '-W', '1', '192.168.60.2']
        nm.events.append('ping')
        if outcome == 'timeout':
            raise subprocess.TimeoutExpired(cmd, timeout)
        return subprocess.CompletedProcess(cmd, outcome)

    monkeypatch.setattr(net.subprocess, 'run', ping)
    if outcome == 0:
        net.run(nm, ping=True)
    elif outcome == 1:
        with pytest.raises(ValueError, match='No ICMP reply.*FAILED'):
            net.run(nm, ping=True)
    else:
        with pytest.raises(subprocess.SubprocessError):
            net.run(nm, ping=True)
    assert nm.events == ['checkpoint', 'activate', 'ping', 'rollback']
    assert not nm.renewals


@pytest.mark.parametrize('change', [{'dev': 'eth0'}, {'gateway': '192.168.60.4'}, {'prefsrc': '10.0.0.1'}])
def test_ping_requires_direct_route_on_n3(nm, change):
    nm.route.update(change)
    with pytest.raises(ValueError, match='direct route'):
        net.run(nm, ping=True)
    assert nm.events == ['checkpoint', 'activate', 'rollback']


@pytest.mark.parametrize('route', [
    {'dev': 'eth0', 'dst': '192.168.0.0/16'},
    {'dev': 'wlan0', 'dst': '192.168.60.9'},
    {'dev': 'usb0', 'dst': 'default'},
])
def test_conflicting_routes_refused_before_checkpoint(nm, route):
    nm.routes.append(route)
    with pytest.raises(ValueError, match='route'):
        net.run(nm)
    assert not nm.events


def test_address_conflict_without_route(nm):
    nm.addresses.append({'ifname': 'eth0', 'addr_info': [{'local': '192.168.60.8', 'prefixlen': 24}]})
    with pytest.raises(ValueError, match='conflict'):
        net.run(nm)
    assert not nm.events


@pytest.mark.parametrize('failure', [KeyboardInterrupt, PermissionError])
def test_rollback_even_if_interrupted_during_activation(nm, failure):
    def fail(*args):
        raise failure
    nm.AddAndActivateConnection2 = fail
    with pytest.raises(failure):
        net.run(nm)
    assert nm.events == ['checkpoint', 'rollback']


def test_rollback_failure_is_visible(nm):
    nm.rollback = 1
    with pytest.raises(RuntimeError, match='unconfirmed'):
        net.run(nm)


def test_adapter_replaced_before_activation(nm):
    paths = iter(['/Devices/3', '/Devices/4'] + ['/Devices/4'] * 60)
    nm.GetDeviceByIpIface = lambda name: next(paths)
    with pytest.raises(ValueError, match='changed'):
        net.run(nm)
    assert nm.events == ['checkpoint', 'discard']


def test_existing_address_never_changes_network(monkeypatch):
    monkeypatch.setattr(net.n3, 'inspect_adapter', lambda: (None, [net.HOST], 14, 'Goggles_N3', '0020'))
    net.run(None)
    with pytest.raises(ValueError, match='skipped'):
        net.run(None, ping=True)
    with pytest.raises(ValueError, match='skipped'):
        net.run_endurance(None)
    with pytest.raises(ValueError, match='skipped'):
        net.run_endurance(None, flight=True)


def test_network_flag_is_exclusive():
    for mode in ('--network-test', '--network-endurance', '--flight-test'):
        for flag in ('--hardware', '--check', '--benchmark', '--desktop', '--selftest', '--ping-test'):
            with pytest.raises(SystemExit):
                net.n3.main([mode, flag])


@pytest.mark.parametrize('mode', ['--network-test', '--ping-test', '--network-endurance', '--flight-test'])
def test_network_helper_only_pings_on_explicit_request(monkeypatch, mode):
    calls = []
    monkeypatch.setattr(net.subprocess, 'run', lambda cmd: calls.append(cmd) or SimpleNamespace(returncode=1))
    assert net.n3.main([mode]) == 1
    assert calls == [[net.n3.capture.system_python(), '-I', str(net.n3.ROOT / 'linux/n3_network.py'), mode]]


@pytest.mark.parametrize('restored', ['same', 'different', 'manual'])
def test_dhcp_retry_restores_same_profile(nm, capsys, restored):
    original_get = nm.Get

    def get(interface, key):
        if nm.active:
            return original_get(interface, key)
        return {'State': 70, 'ActiveConnection': '/auto', 'Connection': '/saved'}[key]

    def settings():
        after = 'rollback' in nm.events
        return {'connection': {'uuid': 'other' if after and restored == 'different' else 'prior'},
                'ipv4': {'method': 'manual' if after and restored == 'manual' else 'auto'}}

    nm.Get = get
    nm.GetSettings = settings
    if restored == 'same':
        net.run(nm)
    else:
        with pytest.raises(RuntimeError, match='Restoration unconfirmed'):
            net.run(nm)
    assert ('Original connection and routes verified.' in capsys.readouterr().out) == (restored == 'same')
    assert nm.events == ['checkpoint', 'activate', 'rollback']


@pytest.mark.parametrize('outcome', ['settled', 'timeout', 'route', 'manual', 'activated', 'replaced'])
def test_disconnected_adapter_retries_dhcp_after_rollback(nm, monkeypatch, capsys, outcome):
    get = nm.Get

    def retry(interface, key):
        if 'rollback' not in nm.events or (outcome == 'settled' and nm.seconds >= 180):
            return get(interface, key)
        return {'State': 100 if outcome == 'activated' else 70,
                'ActiveConnection': '/auto', 'Connection': '/saved'}[key]

    def sleep(seconds):
        nm.seconds += seconds
        if nm.seconds == 20:
            if outcome == 'route':
                nm.routes.append({'dev': 'eth0', 'dst': 'default'})
            if outcome == 'replaced':
                nm.GetDeviceByIpIface = lambda name: '/Devices/4'

    nm.Get = retry
    nm.GetSettings = lambda: {'connection': {'uuid': 'auto'},
                              'ipv4': {'method': 'manual' if outcome == 'manual' else 'auto'}}
    monkeypatch.setattr(net.time, 'sleep', sleep)
    if outcome == 'settled':
        net.run(nm)
        assert nm.seconds == 180
        assert 'Original connection and routes verified.' in capsys.readouterr().out
    else:
        with pytest.raises(RuntimeError, match='Restoration unconfirmed'):
            net.run(nm)
        assert nm.seconds == {'timeout': 210, 'route': 20, 'replaced': 20}.get(outcome, 12)
        assert 'Original connection and routes verified.' not in capsys.readouterr().out
    assert nm.events == ['checkpoint', 'activate', 'rollback']


def test_checkpoint_timeout_never_touches_adapter(nm):
    def timeout(*args, **kwargs):
        raise TimeoutError
    nm.CheckpointCreate = timeout
    with pytest.raises(TimeoutError):
        net.run(nm)
    assert not nm.events


def test_no_route_rolls_back(nm, monkeypatch):
    monkeypatch.setattr(net, 'routes', lambda name: (set(), []))
    with pytest.raises(ValueError, match='expected connected route'):
        net.run(nm)
    assert nm.events == ['checkpoint', 'activate', 'rollback']


def test_temporary_dhcp_fallback_only_modifies_current_device(monkeypatch, nm):
    get = nm.Get
    nm.Get = lambda iface, key: 70 if nm.active and key == 'State' else get(iface, key)
    calls = []
    routes = net.routes
    monkeypatch.setattr(net, 'routes', lambda name: routes(name) if calls else (set(), []))
    monkeypatch.setattr(net.subprocess, 'run', lambda args, **kw: calls.append(args))
    net.run(nm)
    assert calls == [['nmcli', '-w', '5', 'device', 'modify', 'usb0', 'ipv4.method', 'manual',
                      'ipv4.addresses', '192.168.60.1/24', 'ipv4.never-default', 'yes']]
    assert nm.events[-1] == 'rollback'


def test_dhcp_lease_arriving_during_authorization_is_left_alone(nm):
    checkpoint = nm.CheckpointCreate

    def grant(*args, **kwargs):
        nm.addresses.append({'ifname': 'usb0', 'addr_info': [{'local': '10.0.0.6', 'prefixlen': 24}]})
        return checkpoint(*args, **kwargs)

    nm.CheckpointCreate = grant
    with pytest.raises(ValueError, match='address'):
        net.run(nm)
    assert nm.events == ['checkpoint', 'discard']


def test_usb_identity_must_be_specific_to_the_n3(monkeypatch):
    monkeypatch.setattr(net.n3, 'inspect_adapter', lambda: (None, [], 14, 'OtherDJIN3', '0020'))
    with pytest.raises(ValueError, match='identity'):
        net.run(None)
