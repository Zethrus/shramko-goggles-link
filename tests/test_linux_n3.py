"""N3 Linux tests use synthetic frames and a temporary USB device tree."""
import io
import struct

import pytest

from linux import n3_linux as n3


def test_local_test_uses_n3_profile_without_desktop(monkeypatch):
    cmd = n3.command()
    assert 'testsrc2=size=1920x1080:rate=60,format=nv12' in cmd
    assert 'h264_nvenc' in cmd and '12M' in cmd and 'pipe:0' not in cmd
    monkeypatch.setattr(n3.capture, 'PortalCapture', lambda *a: pytest.fail('unexpected capture'))
    monkeypatch.setattr(n3, 'loopback', lambda portal, frames: b'video')
    monkeypatch.setattr(n3, 'decode', lambda data, frames: None)
    assert n3.main(['--selftest']) == 0


@pytest.mark.parametrize('options', [[], ['--desk'], ['--selftest', '--desktop'], ['--host', 'example.org']])
def test_no_implicit_capture_or_remote_destination(options):
    with pytest.raises(SystemExit, match='2'):
        n3.main(options)


def test_portal_input():
    portal = n3.capture.PortalCapture(60, 'unused')
    portal.size = (1920, 1080)
    cmd = n3.command(portal)
    assert 'pipe:0' in cmd and 'nv12' in cmd and '-vf' not in cmd
    portal.size = (2560, 1600)
    cmd = n3.command(portal)
    assert '2560x1600' in cmd and 'pad=1920:1080' in cmd[cmd.index('-vf') + 1]


def test_cancel_stops_helper(monkeypatch):
    portal = n3.capture.PortalCapture(60, 'unused')
    stopped = []

    def cancel():
        raise n3.capture.PortalError('cancelled')

    monkeypatch.setattr(n3.capture, 'PortalCapture', lambda *a, **kw: portal)
    monkeypatch.setattr(portal, 'start', cancel)
    monkeypatch.setattr(portal, 'stop', lambda: stopped.append(True))
    assert n3.main(['--desktop']) == 1
    assert stopped == [True]


def test_desktop_reports_input_size_and_stops_before_decode(monkeypatch, capsys):
    portal = n3.capture.PortalCapture(60, 'unused')
    events = []
    monkeypatch.setattr(n3.capture, 'PortalCapture', lambda *a, **kw: portal)
    monkeypatch.setattr(portal, 'start', lambda: (2560, 1440))
    monkeypatch.setattr(portal, 'stop', lambda: events.append('stop'))
    monkeypatch.setattr(n3, 'loopback', lambda source, frames: events.append(source))
    monkeypatch.setattr(n3, 'decode', lambda data, frames: events.append('decode'))
    assert n3.main(['--desktop']) == 0
    assert '2560x1440' in capsys.readouterr().out
    assert events == [portal, 'stop', 'decode']


def test_receiver_checks_framing_and_first_keyframe():
    frame = n3.video.AUD + b'\xf0\x00\x00\x01\x65\x80'
    packet = n3.video.frame_au(frame)
    assert n3.receive(io.BytesIO(packet), 1) == frame
    for bad in (b'', packet[:2], packet[:-1], packet + b'x', struct.pack('<I', 0xffffffff),
                n3.video.frame_au(b'bad'), packet.replace(b'\x65', b'\x41')):
        with pytest.raises(ValueError):
            n3.receive(io.BytesIO(bad), 1)


def test_benchmark_preserves_capture_choice(monkeypatch):
    calls = []
    monkeypatch.setattr(n3, 'loopback', lambda portal, frames: calls.append((portal, frames)))
    monkeypatch.setattr(n3, 'decode', lambda data, frames: calls.append(frames))
    assert n3.main(['--selftest', '--benchmark']) == 0
    assert calls == [(None, 1800), 1800]
    with pytest.raises(SystemExit):
        n3.main(['--check', '--benchmark'])


def test_benchmark_reports_stall_and_gpu_samples(capsys):
    n3.report_timing([0, .016, .032, .16, .36], 240000)
    n3.report_gpu('99, 8.0\n[N/A], 6\n97, 9\n')
    output = capsys.readouterr().out
    assert 'max 128.00 before frame 4  over 50 ms 1' in output
    assert 'shutdown 200.00 ms' in output
    assert '2 samples' in output and 'average 98.0%' in output and 'NVENC average 8.5%' in output


@pytest.fixture
def n3_usb(tmp_path):
    if n3.sys.platform == 'win32':
        pytest.skip('The Linux driver fixture uses a directory symlink')
    dev = tmp_path / '3-4'
    dev.mkdir()
    for key, value in dict(idVendor='2ca3', idProduct='0020', product='Goggles_N3 -PRIVATE',
                           speed='480', bNumInterfaces='8', busnum='3', devnum='14').items():
        (dev / key).write_text(value + '\n')
    interface = dev / '3-4:1.0'
    nic = interface / 'net' / 'enp9s0f3u4'
    nic.mkdir(parents=True)
    (nic / 'carrier').write_text('1\n')
    driver = tmp_path / 'rndis_host'
    driver.mkdir()
    (interface / 'driver').symlink_to(driver, target_is_directory=True)
    return dev


@pytest.mark.parametrize('address, code', [(None, 1), ('169.254.5.6', 1), ('192.168.60.1', 0)])
def test_hardware_reads_only_the_n3_adapter(n3_usb, monkeypatch, capsys, address, code):
    def local_address(cmd, **kwargs):
        assert cmd == ['ip', '-j', '-4', 'address', 'show', 'dev', 'enp9s0f3u4']
        rows = [{'ifname': 'enp9s0f3u4', 'addr_info': [
            {'family': 'inet', 'local': address, 'prefixlen': 24}]}] if address else []
        return n3.subprocess.CompletedProcess(cmd, 0, stdout=n3.json.dumps(rows))

    monkeypatch.setattr(n3.subprocess, 'run', local_address)
    assert n3.hardware(n3_usb.parent, n3_usb.parent / 'nodes') == code
    out = capsys.readouterr().out
    assert 'PRIVATE' not in out and 'carrier up' in out and 'rndis_host' in out
    assert ('manual addressing' in out) == bool(code)
    assert (address or 'none') in out


def test_hardware_refuses_missing_other_and_multiple_devices(n3_usb, tmp_path, monkeypatch):
    monkeypatch.setattr(n3.subprocess, 'run', lambda *a, **k: pytest.fail('unexpected query'))
    with pytest.raises(ValueError, match='No DJI'):
        n3.hardware(tmp_path / 'empty')
    (n3_usb / 'product').write_text('Goggles3 -OTHER')
    with pytest.raises(ValueError, match='product name'):
        n3.hardware(tmp_path)
    other = tmp_path / '1-2'
    other.mkdir()
    (other / 'idVendor').write_text('2ca3')
    with pytest.raises(ValueError, match='Multiple DJI'):
        n3.hardware(tmp_path)


def test_hardware_restricted_host_is_not_missing_address(n3_usb, monkeypatch, capsys):
    def denied(*args, **kwargs):
        raise PermissionError

    monkeypatch.setattr(n3.subprocess, 'run', denied)
    with pytest.raises(ValueError, match='host permissions'):
        n3.hardware(n3_usb.parent, n3_usb.parent / 'nodes')
    assert 'manual addressing' not in capsys.readouterr().out


def test_hardware_cli_is_separate_from_video(monkeypatch):
    monkeypatch.setattr(n3, 'hardware', lambda: 0)
    monkeypatch.setattr(n3, 'loopback', lambda *a: pytest.fail('unexpected video'))
    assert n3.main(['--hardware']) == 0
    for option in ('--benchmark', '--desktop', '--selftest', '--check'):
        with pytest.raises(SystemExit):
            n3.main(['--hardware', option])


def test_hardware_down_link_does_not_suggest_manual_address(n3_usb, monkeypatch, capsys):
    (n3_usb / '3-4:1.0/net/enp9s0f3u4/carrier').write_text('0')
    monkeypatch.setattr(n3.subprocess, 'run', lambda *a, **kw: n3.subprocess.CompletedProcess([], 0, stdout='[]'))
    with pytest.raises(ValueError, match='link'):
        n3.hardware(n3_usb.parent, n3_usb.parent / 'nodes')
    assert 'manual addressing' not in capsys.readouterr().out
