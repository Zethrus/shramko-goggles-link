"""N3 Linux video tests use synthetic bytes only, even on a real desktop."""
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
