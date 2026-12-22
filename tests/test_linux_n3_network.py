"""NetworkManager and kernel snapshots are faked. No live changes, even on Linux."""
import subprocess
from types import SimpleNamespace

import pytest

from linux import n3_network as net


@pytest.fixture
def nm(tmp_path, monkeypatch):
    dev = tmp_path / '3-4'
    nic = dev / '3-4:1.0' / 'net' / 'usb0'
    nic.mkdir(parents=True)
    (dev / 'devnum').write_text('14')
    (nic / 'ifindex').write_text('20')
    monkeypatch.setattr(net.n3, 'inspect_adapter', lambda: (nic, [], 14, 'Goggles_N3 -PRIVATE', '0020'))
    monkeypatch.setattr(net, 'time', SimpleNamespace(sleep=lambda _: None))
    state = SimpleNamespace(active=False, events=[], messages=[], routes=[], addresses=[], rollback=0,
                            route={'dev': 'usb0', 'prefsrc': '192.168.60.1'})
    path = '/Devices/3'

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
        assert devices == [path] and 0 < seconds <= 90 and flags == 0
        state.events.append('checkpoint')
        return '/checkpoint'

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
        state.events.append('rollback')
        state.active = False
        return {path: state.rollback}

    def get(interface, key):
        return {'State': 100 if state.active else 30, 'ActiveConnection': '/active'}[key]

    monkeypatch.setattr(net, 'ip', ip)
    # Keep the network fake isolated so the loopback test can run FFmpeg.
    monkeypatch.setattr(net, 'subprocess', SimpleNamespace(
        DEVNULL=subprocess.DEVNULL, run=lambda *a, **kw: pytest.fail('unexpected network subprocess')))
    state.Get = get
    state.GetDeviceByIpIface = lambda name: path
    state.CheckpointCreate = checkpoint
    state.AddAndActivateConnection2 = activate
    state.CheckpointRollback = rollback
    state.CheckpointDestroy = lambda path, timeout: state.events.append('discard')
    state.get_object = lambda *args: state
    state.SystemBus = lambda: state
    state.Interface = lambda obj, kind: obj
    state.Array = lambda rows, signature: rows
    state.UInt32 = int
    return state


def test_network_test_uses_one_volatile_profile_then_rolls_back(nm):
    net.run(nm)
    assert nm.events == ['checkpoint', 'activate', 'rollback']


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


def test_network_flag_is_exclusive():
    for flag in ('--hardware', '--check', '--benchmark', '--desktop', '--selftest', '--ping-test'):
        with pytest.raises(SystemExit):
            net.n3.main(['--network-test', flag])


@pytest.mark.parametrize('mode', ['--network-test', '--ping-test'])
def test_network_helper_only_pings_on_explicit_request(monkeypatch, mode):
    calls = []
    monkeypatch.setattr(net.subprocess, 'run', lambda cmd: calls.append(cmd) or SimpleNamespace(returncode=1))
    assert net.n3.main([mode]) == 1
    assert calls == [[net.n3.capture.system_python(), '-I', str(net.n3.ROOT / 'linux/n3_network.py'), mode]]


def test_dhcp_retry_restores_same_profile(nm):
    original_get = nm.Get

    def get(interface, key):
        if nm.active:
            return original_get(interface, key)
        return {'State': 70, 'ActiveConnection': '/auto', 'Connection': '/saved'}[key]

    nm.Get = get
    nm.GetSettings = lambda: {'connection': {'uuid': 'prior'}, 'ipv4': {'method': 'auto'}}
    net.run(nm)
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
