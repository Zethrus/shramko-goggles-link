"""N3 Linux tests use synthetic frames and a temporary USB device tree."""
import io
import struct

import pytest

from linux import n3_linux as n3


def test_local_test_uses_n3_profile_without_desktop(monkeypatch):
    cmd = n3.command()
    assert 'testsrc2=size=1920x1080:rate=60,format=nv12' in cmd
    assert 'h264_nvenc' in cmd and '12M' in cmd and 'pipe:0' not in cmd
    assert cmd[-3:] == ['-f', 'h264', 'pipe:1']
    assert n3.command(recovery=True)[-5:] == ['-f', 'flv', '-flvflags', 'no_duration_filesize+no_sequence_end', 'pipe:1']
    monkeypatch.setattr(n3.capture, 'PortalCapture', lambda *a: pytest.fail('unexpected capture'))
    monkeypatch.setattr(n3, 'loopback', lambda portal, frames: b'video')
    monkeypatch.setattr(n3, 'decode', lambda data, frames: None)
    assert n3.main(['--selftest']) == 0


@pytest.mark.parametrize('options', [[], ['--desk'], ['--selftest', '--desktop'], ['--host', 'example.org']])
def test_no_implicit_capture_or_remote_destination(options):
    with pytest.raises(SystemExit, match='2'):
        n3.main(options)


@pytest.mark.parametrize('options', [
    ['--menu', '--desktop'], ['--menu', '--benchmark'], ['--report', '--network-test'],
    ['--hardware', '--n3-firmware', '01.00.0600'], ['--report', '--n3-firmware', 'unknown'],
    ['--recovery-test', '--desktop'], ['--recovery-test', '--network-test'], ['--recovery-test', '--benchmark'],
    ['--desktop-recovery', '--selftest'], ['--desktop-recovery', '--network-test'],
    ['--desktop-recovery', '--desktop'], ['--desktop-recovery', '--benchmark'],
    ['--desktop-endurance', '--benchmark'], ['--desktop-endurance', '--desktop-recovery'],
    ['--desktop-endurance', '--ping-test'], ['--desktop-clip', '--desktop'], ['--desktop-clip', '--benchmark'],
    ['--desktop-clip', '--album-clip'], ['--recovery-clip', '--desktop-clip'],
    ['--recovery-clip', '--network-test'], ['--recovery-clip', '--benchmark'],
])
def test_launcher_rejects_mixed_actions_and_invalid_firmware(options):
    with pytest.raises(SystemExit, match='2'):
        n3.main(options)


def test_menu_opens_without_running_checks_and_cancels_address_change(monkeypatch, capsys):
    answers = iter(['', 'invalid', '8', '', '8', 'yes', '9', '', 'Q'])
    monkeypatch.setattr('builtins.input', lambda _: next(answers))
    monkeypatch.setattr(n3, 'main', lambda *a: pytest.fail('unexpected action'))
    assert n3.menu('01.00.0600') == 0
    output = capsys.readouterr().out
    assert 'Owner-reported firmware 01.00.0600' in output and 'partial' in output
    assert 'blocks experimental video' in output and '192.168.60.1/24' in output
    assert 'three ICMP echo requests to 192.168.60.2' in output


def test_menu_dispatch_and_recovery(monkeypatch, capsys):
    answers = iter(['1', '2', '3', '4', '5', '6', '7', '8', 'TEST', '9', 'TEST', '10', '11', '12', 'q'])
    calls = []

    def run(options):
        calls.append(options)
        if options == ['--desktop']:
            raise KeyboardInterrupt
        return 1

    monkeypatch.setattr('builtins.input', lambda _: next(answers))
    monkeypatch.setattr(n3, 'main', run)
    assert n3.menu('01.00.0600') == 0
    assert calls == [
        ['--report', '--n3-firmware', '01.00.0600'], ['--check'], ['--hardware'], ['--selftest'],
        ['--desktop'], ['--desktop', '--benchmark'], ['--compare-codecs'], ['--network-test'], ['--ping-test'],
        ['--recovery-test'], ['--desktop-recovery'], ['--desktop-endurance'],
    ]
    output = capsys.readouterr().out
    assert 'notifications' in output and 'Interrupted' in output and 'Check incomplete' in output


@pytest.mark.parametrize('pc, adapter, version', [
    (0, 0, '01.00.0600'), (1, 0, '01.00.0900'), (0, 1, None), (1, 1, '01.00.9999'),
])
def test_report_runs_both_host_checks_only(monkeypatch, capsys, pc, adapter, version):
    calls = []

    def run(cmd, **kwargs):
        calls.append(cmd)
        if pc:
            raise FileNotFoundError('missing video tool')

    monkeypatch.setattr(n3.subprocess, 'run', run)
    monkeypatch.setattr(n3, 'hardware', lambda: calls.append('hardware') or adapter)
    monkeypatch.setattr(n3.capture, 'PortalCapture', lambda *a, **kw: pytest.fail('unexpected capture'))
    args = ['--report', '--n3-firmware', version] if version else ['--report']
    assert n3.main(args) == (pc or adapter)
    assert calls[0] == [n3.capture.system_python(), '-I', str(n3.capture.HELPER), '--check']
    assert calls[-1] == 'hardware'
    assert len(calls) == (2 if pc else 4)
    output = capsys.readouterr().out
    assert 'limited to localhost' in output
    assert ('FAILED' in output) == bool(pc)
    assert ('INCOMPLETE' in output) == bool(adapter)
    assert ('blocks experimental video' in output) == bool(version and version != '01.00.0900')
    assert (version or 'Firmware unknown') in output


def test_portal_input():
    portal = n3.capture.PortalCapture(60, 'unused')
    portal.size = (1920, 1080)
    cmd = n3.command(portal)
    assert 'pipe:0' in cmd and 'nv12' in cmd and '-vf' not in cmd
    portal.size = (2560, 1600)
    cmd = n3.command(portal)
    assert '2560x1600' in cmd and 'pad=1920:1080' in cmd[cmd.index('-vf') + 1]


@pytest.mark.parametrize('mode', ['--desktop', '--desktop-recovery', '--desktop-endurance', '--desktop-clip'])
def test_cancel_stops_helper(monkeypatch, mode, tmp_path):
    monkeypatch.setattr(n3, 'ROOT', tmp_path)
    portal = n3.capture.PortalCapture(60, 'unused')
    stopped = []

    def cancel():
        raise n3.capture.PortalError('cancelled')

    monkeypatch.setattr(n3.capture, 'PortalCapture', lambda *a, **kw: portal)
    monkeypatch.setattr(portal, 'start', cancel)
    monkeypatch.setattr(portal, 'stop', lambda: stopped.append(True))
    assert n3.main([mode]) == 1
    assert stopped == [True]
    assert not (tmp_path / 'work').exists()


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


@pytest.mark.parametrize('interrupted', [False, True])
def test_desktop_recovery_uses_one_share_and_stops_before_decode(monkeypatch, interrupted, capsys):
    portal = n3.capture.PortalCapture(60, 'unused')
    events = []
    monkeypatch.setattr(n3.capture, 'PortalCapture', lambda *a, **kw: portal)
    monkeypatch.setattr(portal, 'start', lambda: events.append('start') or (2560, 1440))
    monkeypatch.setattr(portal, 'stop', lambda: events.append('stop'))
    monkeypatch.setattr(n3, 'decode', lambda data, frames: events.append((data, frames)))

    def send(source, frames, *, endurance):
        assert not endurance
        assert source is portal and frames == 1800
        assert source.cmd[-2:] == ['--rate-sample', '1800']
        if interrupted:
            raise KeyboardInterrupt
        source.rate_counts = (900, 1800, 900, 0)
        return frames, [(b'first', 13), (b'second', frames - 13)], None

    monkeypatch.setattr(n3, 'recovery_stream', send)
    if interrupted:
        with pytest.raises(KeyboardInterrupt):
            n3.main(['--desktop-recovery'])
        assert events == ['start', 'stop']
    else:
        assert n3.main(['--desktop-recovery']) == 0
        assert 'At least half the output frames were repeats' in capsys.readouterr().out
        assert events == ['start', 'stop', (b'first', 13), (b'second', 1787)]


def test_endurance_uses_one_share_and_reports_after_cleanup(monkeypatch):
    portal = n3.capture.PortalCapture(60, 'unused')
    events = []
    profile = n3.RecoveryProfile()
    monkeypatch.setattr(n3.capture, 'PortalCapture', lambda *a, **kw: portal)
    monkeypatch.setattr(portal, 'start', lambda: events.append('start') or (1920, 1080))
    monkeypatch.setattr(portal, 'stop', lambda: events.append('stop'))
    monkeypatch.setattr(profile, 'report', lambda gaps: events.append('report'))

    def send(source, frames, *, endurance):
        assert source is portal and frames == 18000 and endurance
        assert source.cmd[-2:] == ['--rate-sample', '18000']
        events.append('send')
        return profile

    monkeypatch.setattr(n3, 'recovery_stream', send)
    assert n3.main(['--desktop-endurance']) == 0
    assert events == ['start', 'send', 'stop', 'report']


def test_profile_counts_real_stalls_but_separates_restart_gaps(capsys):
    profile = n3.RecoveryProfile()
    for t in (0, .02, .1, 1, 1.02):
        profile.record(t in (0, 1), t, t + .002, t + .005, t + .009, .078 if t == .1 else 0)
        profile.arrivals.append(t + .010)
    profile.report([('source', 0, .019), ('before', .01, .097), ('after', .01, .099),
                    ('source', .021, .101), ('after', .12, .98)])
    lines = capsys.readouterr().out.splitlines()
    assert '1.020 s  3.92 fps' in lines[0]  # Four intervals include the 900 ms recovery.
    for label in ('PipeWire input gaps', 'Receiver gaps'):
        row = next(line for line in lines if line.startswith(label))
        assert '25.00 fps  over 50 ms 1' in row and '80.00' in row
    for line, ms in zip(lines[4:9], (2, 3, 4, 7, 1), strict=True):
        assert line.split()[-3:] == [f'{ms:.2f}'] * 3
    assert '1 of 1 frames' in lines[9]
    assert lines[11].split() == ['3', '3', '78.00'] + ['80.00'] * 5
    assert lines[-1].split() == ['3', '-', '87.00', '89.00']
    profile.arrivals.pop()
    with pytest.raises(ValueError, match='Incomplete'):
        profile.report()
    profile.arrivals.append(profile.arrivals[0])
    with pytest.raises(ValueError, match='Invalid desktop timing'):
        profile.report()


def test_gap_report_distinguishes_transfer_and_receiver_pauses(capsys):
    profile = n3.RecoveryProfile()
    for first, start, end, tag, send, received in (
        (True, 0, .002, .005, .006, .007),
        (True, 1, 1.002, 1.100, 1.101, 1.102),
        (False, 1.010, 1.099, 1.110, 1.111, 1.112),
        (False, 1.100, 1.102, 1.120, 1.121, 1.122),
        (False, 1.110, 1.112, 1.130, 1.131, 1.220),
    ):
        profile.record(first, start, end, tag, send, 0)
        profile.arrivals.append(received)
    profile.report_gaps()
    assert [row.split() for row in capsys.readouterr().out.splitlines()[2:]] == [
        ['3', '2', '0.00', '10.00', '97.00', '10.00', '10.00', '10.00'],
        ['4', '3', '0.00', '90.00', '3.00', '10.00', '10.00', '10.00'],
        ['5', '4', '0.00', '10.00', '10.00', '10.00', '10.00', '98.00'],
    ]


def test_gap_report_keeps_twenty_largest_receiver_gaps(capsys):
    profile = n3.RecoveryProfile()
    for i in range(2):
        t = i * .016
        profile.record(i == 0, t, t, t, t, 0)
        profile.arrivals.append(t)
    profile.report_gaps()
    assert not capsys.readouterr().out
    for i in range(21):
        t = .1 + i * .1
        profile.record(False, t, t, t, t, 0)
        profile.arrivals.append(t)
    profile.report_gaps()
    lines = capsys.readouterr().out.splitlines()
    assert '20 of 21 frames' in lines[0]
    assert [int(line.split()[0]) for line in lines[2:]] == list(range(4, 24))


def test_receiver_checks_framing_and_first_keyframe():
    frame = n3.video.AUD + b'\xf0\x00\x00\x01\x65\x80'
    packet = n3.video.frame_au(frame)
    assert n3.receive(io.BytesIO(packet), 1) == frame
    consumed = []
    assert n3.receive(io.BytesIO(packet * 3), 3, sink=consumed.append) == b''
    assert consumed == [frame] * 3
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
@pytest.mark.parametrize('storage', [False, True])
def test_hardware_reads_only_the_n3_adapter(n3_usb, monkeypatch, capsys, address, code, storage):
    (n3_usb / '3-4:1.0/bInterfaceClass').write_text('e0\n')
    interface = n3_usb / '3-4:1.2' if storage else n3_usb.parent / '1-2:1.2'
    interface.mkdir()
    (interface / 'bInterfaceClass').write_text('08\n')

    def local_address(cmd, **kwargs):
        assert cmd == ['ip', '-j', '-4', 'address', 'show', 'dev', 'enp9s0f3u4']
        rows = [{'ifname': 'enp9s0f3u4', 'addr_info': [
            {'family': 'inet', 'local': address, 'prefixlen': 24}]}] if address else []
        return n3.subprocess.CompletedProcess(cmd, 0, stdout=n3.json.dumps(rows))

    monkeypatch.setattr(n3.subprocess, 'run', local_address)
    assert n3.hardware(n3_usb.parent, n3_usb.parent / 'nodes') == code
    out = capsys.readouterr().out
    assert 'PRIVATE' not in out and 'carrier up' in out and 'rndis_host' in out
    assert 'Check the DJI screen to confirm normal startup' in out
    assert 'USB configuration information unavailable' in out
    assert ('Unmount any mounted N3 storage' in out) == storage
    assert ('mount status unknown' in out) == storage
    assert ('--network-test' in out) == bool(code)
    assert ('ping tests will skip' in out) == (code == 0)
    assert (address or 'none') in out


@pytest.mark.parametrize('count, active', [(1, 1), (2, 5)])
def test_n3_usb_configuration_value_is_not_an_index(n3_usb, monkeypatch, capsys, count, active):
    (n3_usb / 'bNumConfigurations').write_text(f'{count}\n')
    (n3_usb / 'bConfigurationValue').write_text(f'{active}\n')
    monkeypatch.setattr(n3.subprocess, 'run', lambda *a, **kw: n3.subprocess.CompletedProcess([], 0, stdout='[]'))
    assert n3.hardware(n3_usb.parent, n3_usb.parent / 'nodes') == 1
    assert f'{count} advertised, active value {active}' in capsys.readouterr().out


def test_n3_storage_checks_direct_disk_and_partition_mounts(n3_usb, tmp_path):
    disk = n3_usb / '3-4:1.2/host6/target6:0:0/6:0:0:0/block/sda'
    part = disk / 'sda1'
    part.mkdir(parents=True)
    (disk / 'dev').write_text('8:0\n')
    (part / 'partition').write_text('1\n')
    (part / 'dev').write_text('8:1\n')
    table = tmp_path / 'mountinfo'
    assert n3.storage_status(n3_usb, table) == 'mount status unknown'
    unrelated = b'29 1 8:16 / /other rw - exfat /dev/sdb rw\n'
    table.write_bytes(unrelated)
    assert n3.storage_status(n3_usb, table) == 'no direct mount visible here'
    table.write_bytes(unrelated + b'30 1 8:1 / /private ro,nosuid - exfat /dev/sda1 ro\n')
    assert n3.storage_status(n3_usb, table) == 'mounted read-only'
    table.write_bytes(unrelated + b'31 1 8:0 / /private rw,nosuid - exfat /dev/sda rw\n')
    assert n3.storage_status(n3_usb, table) == 'mounted read/write'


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
