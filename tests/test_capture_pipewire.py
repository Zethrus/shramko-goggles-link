"""L5 (#111): `--capture pipewire`, the Wayland screen share through the desktop's ScreenCast portal (Linux, opt-in).

No desktop session, no portal, no GStreamer and no goggles are needed: the portal and the pipeline of
linux/portal_capture.py are faked, the sender's side runs a fake helper (a python -c child), and setup.sh's check
runs under a python without PyGObject. What these tests hold:
- encoder_command: the exact input arguments of the pipewire branch, and the same stamp + fit chain and the same
  encoder part as x11grab (zoom, pan crop, VAAPI upload, FLV stamp);
- the Wayland stop: a Wayland session with the default grabber stops in one line before anything starts (also in
  the Linux launcher, before adb); an explicit --capture x11grab still runs;
- the helper's one-line reasons: dialog cancelled or refused, share revoked, portal missing;
- setup.sh names the missing packages and installs nothing.
"""
import importlib.util
import io
import os
import re
import shutil
import stat
import subprocess
import sys
import textwrap
import types
from pathlib import Path

import pytest

import capture_pipewire as cp
import eyepiece_pc as ep_pc

REPO = Path(__file__).resolve().parents[1]
INPUT = ['-f', 'rawvideo', '-pix_fmt', 'nv12', '-video_size', '2560x1440', '-framerate', '60', '-i', 'pipe:0']
POSIX_ONLY = pytest.mark.skipif(sys.platform == 'win32', reason='the helper and its pipes are Linux only')


def _helper_module():
    spec = importlib.util.spec_from_file_location('portal_capture', REPO / 'linux' / 'portal_capture.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


pc = _helper_module()


# --- encoder_command ------------------------------------------------------------------------------------------

def _pair(**kw):
    """(x11grab command, pipewire command) with the same options."""
    x11 = ep_pc.encoder_command('ffmpeg', 'desktop', 60, 30, 0, 1, capture='x11grab', **kw)
    pw = ep_pc.encoder_command('ffmpeg', 'desktop', 60, 30, 0, 1, capture='pipewire',
                               pipe_input=cp.input_args(2560, 1440, 60), **kw)
    return x11, pw


def test_pipewire_input_arguments_are_exact():
    assert cp.input_args(2560, 1440, 60) == INPUT
    _x11, pw = _pair(encoder='h264_nvenc')
    start = pw.index('-f')
    assert pw[start:start + len(INPUT)] == INPUT
    assert pw[start + len(INPUT)] == '-vf'
    assert 'x11grab' not in pw


@pytest.mark.parametrize('kw', [
    dict(encoder='h264_nvenc'),
    dict(encoder='libx264', zoom=1.5),
    dict(encoder='h264_vaapi'),
    dict(encoder='h264_vaapi', pan_port=5555),
    dict(encoder='h264_nvenc', framing='flv', stamp_epoch=1700000000),
    dict(encoder='h264_qsv', qsv_low_power=False),
])
def test_pipewire_has_the_x11grab_chain_and_encoder(monkeypatch, kw):
    monkeypatch.setenv('DISPLAY', ':0')
    x11, pw = _pair(**kw)
    xi, pi = x11.index('-vf'), pw.index('-vf')
    assert pw[pi + 1] == x11[xi + 1]                 # the same stamp + fit chain
    assert pw[pi:] == x11[xi:]                       # and everything after it: encoder, VBV, framing, output
    assert pw[:pw.index('-f')] == x11[:x11.index('-f')]


def test_pipewire_pan_crops_like_x11grab():
    _x11, pw = _pair(encoder='libx264', pan_port=5555)
    assert pw[pw.index('-vf') + 1].startswith('zmq=bind_address=tcp\\\\://127.0.0.1\\\\:5555,crop@pan=1920:1080:')


def test_pipewire_without_the_helper_input_is_a_bug():
    with pytest.raises(ValueError, match='portal helper'):
        ep_pc.encoder_command('ffmpeg', 'desktop', 60, 30, 0, 1, capture='pipewire')


def test_pipewire_probe_tries_the_encoder_on_the_test_picture(monkeypatch):
    seen = []
    monkeypatch.setattr(ep_pc, '_probe_run', lambda cmd: seen.append(cmd) or (True, ''))
    assert ep_pc.probe('ffmpeg', 'desktop', 'pipewire', 'libx264', 50, 0) == (True, '')
    text = ' '.join(seen[0])
    assert 'testsrc2' in text and 'pipe:0' not in text      # no portal, no share dialog during the probe


def test_module_name_matches():
    assert ep_pc.PIPEWIRE == cp.PIPEWIRE == 'pipewire'
    assert cp.FATAL == pc.FATAL


# --- options and the Wayland stop -----------------------------------------------------------------------------

@pytest.fixture
def wayland(monkeypatch):
    monkeypatch.setattr(ep_pc, 'IS_LINUX', True)
    monkeypatch.setenv('XDG_SESSION_TYPE', 'wayland')
    monkeypatch.delenv('SHRAMKO_CAPTURE', raising=False)
    monkeypatch.setattr(cp, 'missing_text', lambda *a, **k: '')


def test_wayland_with_the_default_grabber_stops_in_one_line(wayland, capsys):
    with pytest.raises(SystemExit) as stop:
        ep_pc.parse_args([])
    assert stop.value.code == 2
    last = capsys.readouterr().err.strip().splitlines()[-1]
    assert 'Wayland' in last and 'black picture' in last and '--capture pipewire' in last
    assert '--capture x11grab' in last


def test_wayland_world_has_its_own_line(wayland, capsys):
    with pytest.raises(SystemExit) as stop:
        ep_pc.parse_args(['--world'])
    assert stop.value.code == 2
    last = capsys.readouterr().err.strip().splitlines()[-1]
    assert '--world is not available on Wayland yet' in last and '--capture x11grab' in last
    assert '--capture pipewire' not in last                 # --world refuses it: do not point there


def test_wayland_world_runs_with_an_explicit_x11grab(wayland, monkeypatch):
    monkeypatch.setitem(sys.modules, 'world_screen', types.SimpleNamespace(WorldScreen=lambda **k: 'world'))
    assert ep_pc.parse_args(['--world', '--capture', 'x11grab']).world_screen == 'world'


def test_wayland_stop_names_what_is_missing(wayland, monkeypatch, capsys):
    monkeypatch.setattr(cp, 'missing_text', lambda *a, **k: 'missing for --capture pipewire: python3-gi')
    with pytest.raises(SystemExit):
        ep_pc.parse_args([])
    assert capsys.readouterr().err.strip().endswith('missing for --capture pipewire: python3-gi')


@pytest.mark.parametrize('argv', [['--capture', 'x11grab'], ['--capture', 'pipewire'], ['--source', 'test'],
                                  ['--play360', 'film.mp4']])
def test_wayland_runs_an_explicit_choice_and_what_grabs_no_screen(wayland, argv):
    ep_pc.parse_args(argv)


def test_wayland_runs_x11grab_given_through_the_environment(wayland, monkeypatch):
    monkeypatch.setenv('SHRAMKO_CAPTURE', 'x11grab')
    assert ep_pc.parse_args([]).capture == 'x11grab'


@pytest.mark.parametrize('session', [None, 'x11', 'tty'])
def test_no_stop_outside_wayland(monkeypatch, session):
    monkeypatch.setattr(ep_pc, 'IS_LINUX', True)
    if session:
        monkeypatch.setenv('XDG_SESSION_TYPE', session)
    assert ep_pc.parse_args([]).capture is None


def test_no_stop_off_linux(monkeypatch):
    monkeypatch.setattr(ep_pc, 'IS_LINUX', False)
    monkeypatch.setenv('XDG_SESSION_TYPE', 'wayland')
    assert ep_pc.parse_args([]).capture is None


def test_pipewire_refused_off_linux(monkeypatch, capsys):
    monkeypatch.setattr(ep_pc, 'IS_LINUX', False)
    with pytest.raises(SystemExit):
        ep_pc.parse_args(['--capture', 'pipewire'])
    assert '--capture pipewire is only available on Linux' in capsys.readouterr().err


@pytest.mark.parametrize('argv, text', [
    (['--capture', 'pipewire', '--region', '1920x1080+0+0'], '--region does not apply'),
    (['--capture', 'pipewire', '--world'], '--world cannot be used with --capture pipewire'),
])
def test_pipewire_refuses_what_does_not_apply(monkeypatch, capsys, argv, text):
    monkeypatch.setattr(ep_pc, 'IS_LINUX', True)
    with pytest.raises(SystemExit):
        ep_pc.parse_args(argv)
    assert text in capsys.readouterr().err


def test_linux_launcher_stops_before_adb_on_wayland(wayland, monkeypatch, capsys):
    from test_platform_cleanup import _rig
    module, calls = _rig(monkeypatch, 'linux/goggles_link_linux.py', [])
    with pytest.raises(SystemExit) as stop:
        module.main()
    assert stop.value.code == 2 and calls == []          # no adb, no USB, nothing on the goggles
    out = capsys.readouterr().out
    assert 'Wayland' in out and 'nothing was started' in out


def test_linux_launcher_streams_an_explicit_x11grab_on_wayland(wayland, monkeypatch):
    from test_platform_cleanup import _rig
    module, calls = _rig(monkeypatch, 'linux/goggles_link_linux.py', ['--capture', 'x11grab'])
    module.main()
    assert ('stream',) in calls


def test_linux_launcher_says_a_stopped_share_in_one_line(monkeypatch):
    from test_platform_cleanup import _rig
    module, calls = _rig(monkeypatch, 'linux/goggles_link_linux.py', ['--capture', 'pipewire'],
                         stream=ep_pc.StreamError('screen share (PipeWire): the screen share was stopped'))
    monkeypatch.setattr(ep_pc, 'IS_LINUX', True)
    with pytest.raises(SystemExit, match='Stream stopped: screen share'):
        module.main()
    assert calls[-1] == ('stop_receiver',)                # the goggles are still given back


# --- the helper with a fake portal ----------------------------------------------------------------------------

class FakePortal:
    def __init__(self, create=0, select=0, start=0, streams=((42, {'size': (2560, 1440)}),), token='tok-2',
                 missing=None, error=None):
        self.codes = dict(create=create, select=select, start=start)
        self.streams, self.token, self.missing, self.error = streams, token, missing, error
        self.closed = False
        self.close_calls = 0
        self.options = None

    def create_session(self):
        if self.missing:
            raise pc.PortalMissing(self.missing)
        if self.error:
            raise self.error
        return self.codes['create'], {'session_handle': '/org/freedesktop/portal/desktop/session/1_1/s'}

    def select_sources(self, session, options):
        self.options = options
        return self.codes['select'], {}

    def start(self, session):
        return self.codes['start'], {'streams': list(self.streams), 'restore_token': self.token}

    def open_remote(self, session):
        return 7

    def settle(self):
        pass

    def close(self):
        self.close_calls += 1


class FakePipeline:
    def __init__(self, outcome, sizes=((2560, 1440),), revoke=None):
        self.outcome, self.sizes, self.revoke = outcome, sizes, revoke

    def run(self, on_size):
        for wh in self.sizes:
            if not on_size(*wh):
                return ('size', wh)
        if self.revoke is not None:
            self.revoke.closed = True
        return self.outcome


def _capture(portal, pipeline, tmp_path):
    headers, err = [], io.StringIO()
    made = []

    def make(fd, node, fps):
        made.append((fd, node, fps))
        return pipeline
    code = pc.capture(portal, make, str(tmp_path / 'token'), 60, headers.append, err)
    return code, err.getvalue().strip(), headers, made


def test_helper_streams_and_writes_the_header_once(tmp_path):
    portal = FakePortal()
    code, line, headers, made = _capture(portal, FakePipeline('parent', sizes=((2560, 1440), (2560, 1440))), tmp_path)
    assert (code, line) == (pc.EXIT_OK, '')                 # stopped by the sender: no line
    assert headers == ['SGL-PIPEWIRE 2560x1440\n']
    assert made == [(7, 42, 60)]
    assert portal.options == {'types': 1, 'multiple': False, 'cursor_mode': 2, 'persist_mode': 2}
    assert portal.close_calls == 1


@pytest.mark.parametrize('portal, code, words', [
    (FakePortal(missing='no_portal'), pc.EXIT_NO_PORTAL, 'xdg-desktop-portal'),
    (FakePortal(missing='no_bus'), pc.EXIT_NO_PORTAL, 'D-Bus'),
    (FakePortal(start=1), pc.EXIT_REFUSED, 'dialog was cancelled'),
    (FakePortal(select=1), pc.EXIT_REFUSED, 'dialog was cancelled'),
    (FakePortal(start=2), pc.EXIT_REFUSED, 'refused the screen share (portal answer 2)'),
    (FakePortal(create=2), pc.EXIT_REFUSED, 'refused'),
    (FakePortal(streams=()), pc.EXIT_STOPPED, 'shared no screen'),
    (FakePortal(error=RuntimeError('GDBus.Error:org.freedesktop.DBus.Error.AccessDenied: no\nsecond line')),
     pc.EXIT_FAILED, 'portal failed: GDBus.Error'),
])
def test_helper_says_why_the_share_did_not_start(tmp_path, portal, code, words):
    got, line, headers, made = _capture(portal, FakePipeline('parent'), tmp_path)
    assert got == code and headers == [] and made == []
    assert len(line.splitlines()) == 1 and line.startswith(pc.PREFIX) and words in line
    assert (got in pc.FATAL) == (code != pc.EXIT_FAILED)


@pytest.mark.parametrize('outcome', ['eos', ('error', 'stream error: node removed')])
def test_helper_says_a_revoked_share_in_one_line(tmp_path, outcome):
    portal = FakePortal()
    code, line, _h, _m = _capture(portal, FakePipeline(outcome, revoke=portal), tmp_path)
    assert code == pc.EXIT_STOPPED and code in pc.FATAL
    assert line == pc.PREFIX + 'the screen share was stopped from the desktop: the stream ends here'


def test_helper_restarts_on_a_new_screen_size(tmp_path):
    code, line, headers, _m = _capture(FakePortal(), FakePipeline('parent', sizes=((2560, 1440), (1920, 1080))),
                                       tmp_path)
    assert code == pc.EXIT_SIZE and code not in pc.FATAL
    assert '2560x1440 to 1920x1080' in line and headers == ['SGL-PIPEWIRE 2560x1440\n']


def test_helper_names_a_pipeline_error(tmp_path):
    code, line, _h, _m = _capture(FakePortal(), FakePipeline(('error', 'Internal data stream error')), tmp_path)
    assert code == pc.EXIT_FAILED and 'Internal data stream error' in line


def test_restore_token_is_kept_private_and_used_next_time(tmp_path):
    _capture(FakePortal(token='4a6f-11ee'), FakePipeline('parent'), tmp_path)
    token = tmp_path / 'token'
    assert token.read_text() == '4a6f-11ee'
    if sys.platform != 'win32':
        assert stat.S_IMODE(token.stat().st_mode) == 0o600
    portal = FakePortal()
    _capture(portal, FakePipeline('parent'), tmp_path)
    assert portal.options['restore_token'] == '4a6f-11ee'


@pytest.mark.parametrize('content', ['', 'two words', 'x' * 600, 'bad;token', '\x00\x01'])
def test_a_strange_token_file_is_not_sent(tmp_path, content):
    (tmp_path / 'token').write_text(content)
    portal = FakePortal(token=None)
    _capture(portal, FakePipeline('parent'), tmp_path)
    assert 'restore_token' not in portal.options


def test_a_strange_token_from_the_portal_is_not_saved(tmp_path):
    assert pc.save_token(str(tmp_path / 'token'), 'a b\nc') is False
    assert not (tmp_path / 'token').exists()


@POSIX_ONLY
def test_a_leftover_temp_file_does_not_keep_its_mode(tmp_path):
    token = tmp_path / 'token'
    left = Path('%s.%d.tmp' % (token, os.getpid()))
    left.write_text('old')
    left.chmod(0o644)                                       # a crashed run's leftover, readable by others
    assert pc.save_token(str(token), '4a6f-11ee') is True
    assert token.read_text() == '4a6f-11ee' and stat.S_IMODE(token.stat().st_mode) == 0o600
    assert not left.exists()


@POSIX_ONLY
def test_header_to_a_sender_gone_exits_0_not_by_sigpipe():
    # SIGPIPE is ignored for the whole run: a closed pipe is an error the helper turns into exit 0, never a kill
    # by SIGPIPE (exit -13), which the sender would print in front of the encoder's own error
    code = ('import os, sys; sys.path.insert(0, %r); import portal_capture as pc; r, w = os.pipe(); os.close(r); '
            'pc.write_header(pc.HEADER %% (1920, 1080), fd=w); sys.exit(9)' % str(REPO / 'linux'))
    r = subprocess.run([sys.executable, '-I', '-c', code], capture_output=True, timeout=30)
    assert r.returncode == 0, r.stderr


# --- --check: missing packages, by name -----------------------------------------------------------------------

@pytest.mark.parametrize('release, family', [
    ('ID=ubuntu\nID_LIKE=debian\n', 'debian'), ('ID=neon\nID_LIKE="ubuntu debian"\n', 'debian'),
    ('ID=fedora\n', 'fedora'), ('ID="rocky"\nID_LIKE="rhel centos fedora"\n', 'fedora'),
    ('ID=arch\n', 'arch'), ('ID=manjaro\nID_LIKE=arch\n', 'arch'), ('ID=gentoo\n', None),
])
def test_distro_family(release, family):
    assert pc.distro_family(release) == family


@pytest.mark.parametrize('family, names, how', [
    ('debian', ['python3-gi', 'gstreamer1.0-pipewire', 'xdg-desktop-portal', 'xdg-desktop-portal-kde'],
     'sudo apt install'),
    ('fedora', ['python3-gobject', 'pipewire-gstreamer', 'xdg-desktop-portal-kde'], 'sudo dnf install'),
    ('arch', ['python-gobject', 'gst-plugin-pipewire', 'xdg-desktop-portal-kde'], 'sudo pacman -S'),
    (None, ['python3-gi'], 'your package manager'),
])
def test_missing_line_names_the_packages(family, names, how):
    line = pc.missing_line(['gi', 'pipewire', 'portal'], family, 'KDE')
    assert all(n in line for n in names) and how in line and len(line.splitlines()) == 1
    assert pc.missing_line([], family, 'KDE') == ''


@pytest.mark.parametrize('desktop, backend', [('KDE', '-kde'), ('ubuntu:GNOME', '-gnome'), ('sway', '-wlr'),
                                             ('Hyprland', '-hyprland')])
def test_portal_backend_follows_the_desktop(desktop, backend):
    assert pc.portal_backend(desktop).startswith('xdg-desktop-portal' + backend)


def _fake_gi(have=('videoconvert', 'videorate', 'pipewiresrc'), portal=True):
    class GLibError(Exception):
        pass

    class Bus:
        def call_sync(self, *a):
            if not portal:
                raise GLibError('org.freedesktop.DBus.Error.ServiceUnknown')

    Gio = types.SimpleNamespace(bus_get_sync=lambda *a: Bus(), BusType=types.SimpleNamespace(SESSION=0),
                                DBusCallFlags=types.SimpleNamespace(NONE=0))
    GLib = types.SimpleNamespace(Error=GLibError, Variant=lambda *a: a)
    Gst = types.SimpleNamespace(init=lambda _a: None,
                                ElementFactory=types.SimpleNamespace(find=lambda n: n if n in have else None))
    return lambda: (Gio, GLib, Gst)


def _raise(kind):
    def load():
        raise kind('no')
    return load


@pytest.mark.parametrize('load, missing', [
    (_raise(ImportError), ['gi']), (_raise(ValueError), ['gst']),
    (_fake_gi(), []), (_fake_gi(have=('videoconvert', 'videorate')), ['pipewire']),
    (_fake_gi(have=('pipewiresrc',), portal=False), ['base', 'portal']),
])
def test_find_missing(load, missing):
    assert pc.find_missing(load) == missing


def test_check_prints_one_line_and_installs_nothing(tmp_path):
    (tmp_path / 'os-release').write_text('ID=ubuntu\nID_LIKE=debian\n')
    out = io.StringIO()
    code = pc.check(out, load=_fake_gi(have=()), os_release=str(tmp_path / 'os-release'), desktop='KDE')
    assert code == pc.EXIT_MISSING
    assert out.getvalue().strip() == ('missing for --capture pipewire: gstreamer1.0-plugins-base, gstreamer1.0-pipewire;'
                                      ' install with: sudo apt install gstreamer1.0-plugins-base gstreamer1.0-pipewire')
    out = io.StringIO()
    assert pc.check(out, load=_fake_gi(), os_release=str(tmp_path / 'none')) == pc.EXIT_OK
    assert 'installed' in out.getvalue()


@pytest.mark.skipif(not sys.platform.startswith('linux') or not shutil.which('bash'), reason='setup.sh: Linux')
def test_setup_sh_names_the_missing_packages_and_installs_nothing(tmp_path):
    """setup.sh --check-wayland under a python without PyGObject (-S: no site-packages), with every installer faked:
    it names the missing packages and none of the fakes is called."""
    bin_dir = tmp_path / 'bin'
    bin_dir.mkdir()
    marker = tmp_path / 'installed'
    for tool in ('sudo', 'apt', 'apt-get', 'dnf', 'pacman', 'pip', 'pip3'):
        fake = bin_dir / tool
        fake.write_text('#!/bin/sh\necho "%s $*" >> "%s"\n' % (tool, marker))
        fake.chmod(0o755)
    python = bin_dir / 'system-python3'
    python.write_text('#!/bin/sh\nexec "%s" -S "$@"\n' % sys.executable)
    python.chmod(0o755)
    env = dict(os.environ, PATH='%s:%s' % (bin_dir, os.environ.get('PATH', '')), SHRAMKO_SYSTEM_PYTHON=str(python))
    r = subprocess.run(['bash', str(REPO / 'linux' / 'setup.sh'), '--check-wayland'], env=env, cwd=str(tmp_path),
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    assert any(n in r.stdout for n in ('python3-gi', 'python3-gobject', 'python-gobject')), r.stdout
    assert 'missing for --capture pipewire' in r.stdout
    assert not marker.exists(), marker.read_text()


def test_setup_sh_checks_after_its_own_installs_and_never_installs_the_wayland_parts():
    text = (REPO / 'linux' / 'setup.sh').read_text()
    body = text[text.index('if [ "${1:-}" = "--check-wayland" ]'):]
    assert body.rstrip().splitlines()[-2].strip() == 'check_wayland'
    installs = [x for x in text.splitlines()
                if re.search(r'\b(apt-get|apt|dnf|pacman|pip)\b.*(\binstall\b|\s-S\b)', x)
                and not x.lstrip().startswith(('#', 'echo'))]
    assert installs                                   # its own installs are still there
    for pkg in ('gi', 'gstreamer', 'pipewire', 'portal', 'gobject'):
        assert not any(pkg in x for x in installs), pkg


# --- the sender's side with a fake helper ---------------------------------------------------------------------

def _portal(script, **kw):
    kw.setdefault('log', lambda _line: None)
    return cp.PortalCapture(60, '/nonexistent/token', command=[sys.executable, '-c', textwrap.dedent(script)], **kw)


@POSIX_ONLY
def test_helper_rate_sample_keeps_diagnostics_separate():
    cap = _portal("""
        import sys
        print('portal_capture: share stopped', file=sys.stderr)
        print('SGL-RATE 2001 1800 12 212', file=sys.stderr)
        print('SGL-RATE 1 2 3 broken', file=sys.stderr)
        print('SGL-GAP source 1000000000 1300000000', file=sys.stderr)
        print('SGL-GAP before 1100000000 1300000000', file=sys.stderr)
        print('SGL-GAP after 1300000000 1200000000', file=sys.stderr)
        print('SGL-GAP other 0 1300000000', file=sys.stderr)
        print('SGL-GAP source 0 bad', file=sys.stderr)
        print('SGL-GAP after 0 50000000', file=sys.stderr)
        print('SGL-PIPEWIRE 64x32')
    """)
    try:
        assert cap.start() == (64, 32)
        assert cap.wait(3) == 0
        assert cap.rate_counts == (2001, 1800, 12, 212)
        assert cap.capture_gaps == [('source', 1, 1.3), ('before', 1.1, 1.3)]
        assert cap.reason() == 'share stopped'
    finally:
        cap.stop()
    assert cap.stdout.closed and cap.proc.stderr.closed


@POSIX_ONLY
def test_sender_reads_the_size_and_hands_the_pictures_to_ffmpeg():
    cap = _portal("""
        import os, time
        os.write(1, b'SGL-PIPEWIRE 64x32\\n' + bytes(range(256)) * 12)
        time.sleep(30)
    """)
    try:
        assert cap.start() == (64, 32)
        assert cap.input_args() == ['-f', 'rawvideo', '-pix_fmt', 'nv12', '-video_size', '64x32',
                                    '-framerate', '60', '-i', 'pipe:0']
        data = b''
        while len(data) < 3072:                      # one 64x32 NV12 picture: the header is not in it
            data += os.read(cap.stdout.fileno(), 3072 - len(data))
        assert data == bytes(range(256)) * 12
        assert cap.ended(timeout=0.1) is None        # still running
    finally:
        cap.stop()
    assert cap.proc.returncode is not None
    assert cap.stdout.closed and cap.proc.stderr.closed


@POSIX_ONLY
@pytest.mark.parametrize('code, fatal', [(pc.EXIT_REFUSED, True), (pc.EXIT_NO_PORTAL, True), (pc.EXIT_MISSING, True),
                                         (pc.EXIT_FAILED, False)])
def test_sender_turns_the_helper_line_into_one_error(code, fatal):
    cap = _portal("""
        import sys
        sys.stderr.write('(python3:1): some library noise\\n')
        sys.stderr.write('portal_capture: the screen-share dialog was cancelled: nothing is captured\\n')
        sys.exit(%d)
    """ % code)
    with pytest.raises(cp.PortalError) as e:
        cap.start()
    assert str(e.value) == 'the screen-share dialog was cancelled: nothing is captured'
    assert e.value.fatal is fatal


@POSIX_ONLY
@pytest.mark.parametrize('code, fatal', [(pc.EXIT_STOPPED, True), (pc.EXIT_SIZE, False)])
def test_sender_hears_why_the_stream_ended(code, fatal):
    cap = _portal("""
        import os, sys
        os.write(1, b'SGL-PIPEWIRE 64x32\\n')
        sys.stderr.write('portal_capture: why\\n')
        sys.exit(%d)
    """ % code)
    cap.start()
    while os.read(cap.stdout.fileno(), 4096):
        pass
    gone = cap.ended()
    cap.stop()
    assert str(gone) == 'why' and gone.fatal is fatal


@POSIX_ONLY
def test_sender_times_out_waiting_for_first_frame():
    cap = _portal('import time; time.sleep(30)', wait_s=0.3)
    with pytest.raises(cp.PortalError, match='no screen capture frame arrived within 0[.]3 s') as e:
        cap.start()
    assert e.value.fatal and cap.proc.returncode is not None


@POSIX_ONLY
@pytest.mark.parametrize('first', [b'hello\n', b'SGL-PIPEWIRE 63x32\n', b'SGL-PIPEWIRE 0x0\n', b'x' * 100])
def test_sender_refuses_a_wrong_header(first):
    cap = _portal('import os, time; os.write(1, %r); time.sleep(30)' % first, wait_s=3)
    with pytest.raises(cp.PortalError):
        cap.start()
    assert cap.proc.returncode is not None


def test_helper_command_runs_the_system_python_isolated(tmp_path):
    cmd = cp.helper_command(100, tmp_path / 'token', python='/usr/bin/python3')
    assert cmd == ['/usr/bin/python3', '-I', str(REPO / 'linux' / 'portal_capture.py'), '--fps', '100',
                   '--token-file', str(tmp_path / 'token')]


def test_token_lives_next_to_the_settings(monkeypatch, tmp_path):
    import settings
    monkeypatch.setattr(settings, 'settings_dir', lambda: tmp_path)
    assert cp.token_path() == tmp_path / 'pipewire-restore-token'


def test_missing_text_is_the_check_line_or_nothing():
    def run(out, code):
        return lambda *a, **k: types.SimpleNamespace(stdout=out, returncode=code)
    py = sys.executable
    assert cp.missing_text(run('missing for --capture pipewire: python3-gi\n', 3), python=py) == \
        'missing for --capture pipewire: python3-gi'
    assert cp.missing_text(run('everything --capture pipewire needs is installed\n', 0), python=py) == ''

    def broken(*a, **k):
        raise OSError('no python3')
    assert cp.missing_text(broken, python=py) == ''


def test_no_system_python_is_said_plainly_never_looked_up_on_path(monkeypatch, tmp_path):
    gone = str(tmp_path / 'no-python3')
    monkeypatch.setattr(cp, 'SYSTEM_PYTHON', gone)
    assert cp.system_python() == gone                       # no PATH lookup: a venv's python3 has no PyGObject

    def never(*a, **k):
        raise AssertionError('the check must not run')
    assert cp.missing_text(never) == 'no system python3 at %s: install python3 to use --capture pipewire' % gone
    cap = cp.PortalCapture(60, tmp_path / 'token', log=None)
    with pytest.raises(cp.PortalError, match='no system python3 at') as e:
        cap.start()
    assert e.value.fatal
