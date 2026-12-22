#!/usr/bin/python3
"""Wayland screen capture for `--capture pipewire` (Linux): xdg-desktop-portal ScreenCast -> PipeWire -> raw NV12.

Runs as a child of the sender under the SYSTEM python3 (`/usr/bin/python3 -I`), because it needs PyGObject
(python3-gi), which the sender's venv does not have. It imports nothing from the repo.

    portal_capture.py --fps 60 --token-file ~/.config/shramko-goggles-link/pipewire-restore-token
    portal_capture.py --check          # name the missing packages, install nothing (linux/setup.sh calls this)

What it does:
  1. opens a ScreenCast session on the portal: one monitor, cursor drawn into the picture, persist_mode 2, so the
     desktop's "share your screen" dialog appears only on the first run; the restore token it hands back is kept
     in --token-file (mode 0600) for the next run;
  2. feeds the PipeWire stream to GStreamer: pipewiresrc ! videoconvert ! NV12 ! videorate (--fps) ! fdsink fd=1;
  3. before the first picture, writes ONE header line on stdout: `SGL-PIPEWIRE <W>x<H>\\n` (the negotiated size),
     then only raw NV12 pictures of that size. The sender gives this stdout to ffmpeg as its stdin.

When it stops on its own it writes one line on stderr, `portal_capture: <why>`, and exits with one of the EXIT_*
codes below. A stop by the sender (SIGTERM, or ffmpeg gone: broken pipe) exits 0 without a line.

Part of Shramko Goggles Link (AGPL-3.0-or-later).
"""
import argparse
import os
import re
import signal
import sys
import time
import warnings

PREFIX = 'portal_capture: '
HEADER = 'SGL-PIPEWIRE %dx%d\n'

EXIT_OK = 0              # stopped by the sender (SIGTERM or broken pipe)
EXIT_USAGE = 2
EXIT_MISSING = 3         # python3-gi, GStreamer or its PipeWire plugin missing
EXIT_NO_PORTAL = 4       # no D-Bus session, or no ScreenCast portal on it
EXIT_REFUSED = 5         # dialog cancelled, or the desktop refused the share
EXIT_STOPPED = 6         # the share was stopped from the desktop (tray, portal) or the stream ended
EXIT_SIZE = 7            # the screen size changed: start again with the new size
EXIT_FAILED = 8          # anything else (one line says what)
FATAL = (EXIT_MISSING, EXIT_NO_PORTAL, EXIT_REFUSED, EXIT_STOPPED)   # the sender ends the run on these

# portal Request.Response codes (org.freedesktop.portal.Request)
RESPONSE_OK, RESPONSE_CANCELLED = 0, 1
SOURCE_MONITOR, CURSOR_EMBEDDED, PERSIST_UNTIL_REVOKED = 1, 2, 2

TOKEN_RE = re.compile(r'[A-Za-z0-9._:/+=-]{1,512}')

TEXT = {
    'no_bus': 'no D-Bus session bus: run this inside your desktop session (not over ssh or from a system service)',
    'no_portal': 'no screen-share portal on the session bus: install xdg-desktop-portal and the backend of your '
                 'desktop (xdg-desktop-portal-kde, -gnome or -wlr); linux/setup.sh names what is missing',
    'cancelled': 'the screen-share dialog was cancelled: nothing is captured. Start again and pick a screen',
    'refused': 'the desktop refused the screen share (portal answer %d): nothing is captured',
    'no_stream': 'the portal shared no screen: start again and pick a screen',
    'stopped': 'the screen share was stopped from the desktop: the stream ends here',
    'ended': 'the PipeWire stream ended (%s)',
    'size': 'the screen size changed from %dx%d to %dx%d: the capture starts again',
    'failed': 'the screen-share portal failed: %s',
    'no_gi': 'python3-gi (PyGObject for the system python3) is missing; linux/setup.sh names what to install',
    'no_plugin': 'the GStreamer PipeWire plugin is missing; linux/setup.sh names what to install',
}


def say(text, err=None):
    """The one line of a stop, on stderr."""
    print(PREFIX + text, file=err or sys.stderr, flush=True)


# --- restore token --------------------------------------------------------------------------------------------

def read_token(path):
    """The saved restore token, or None (no file, unreadable, or not a plausible token)."""
    try:
        with open(path, encoding='ascii') as f:
            token = f.read(1024).strip()
    except (OSError, ValueError):
        return None
    return token if TOKEN_RE.fullmatch(token) else None


def save_token(path, token):
    """Keep the restore token for the next run: owner-only file (0600), replaced atomically. Errors are ignored
    (the dialog then simply appears again next time)."""
    if not isinstance(token, str) or not TOKEN_RE.fullmatch(token):
        return False
    tmp = '%s.%d.tmp' % (path, os.getpid())
    try:
        os.makedirs(os.path.dirname(path) or '.', mode=0o700, exist_ok=True)
        try:
            os.unlink(tmp)          # a leftover from a crashed run would keep its old mode: start from no file
        except FileNotFoundError:
            pass
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_NOFOLLOW', 0), 0o600)
        with os.fdopen(fd, 'w', encoding='ascii') as f:
            f.write(token)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
        return True
    except OSError:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        return False


# --- the capture, with the portal and the pipeline behind small interfaces (tests fake both) ------------------

class PortalMissing(Exception):
    """No D-Bus session or no ScreenCast portal; str() is the key of TEXT."""


def open_share(portal, token_file):
    """CreateSession, SelectSources, Start. Returns (exit code, why, (pw_fd, node)); exit code EXIT_OK on success.

    `portal` has create_session() -> (code, results), select_sources(session, options) -> (code, results),
    start(session) -> (code, results), open_remote(session) -> fd, settle(), close(), and raises PortalMissing."""
    try:
        code, res = portal.create_session()
        if code != RESPONSE_OK:
            return EXIT_REFUSED, TEXT['refused'] % code, None
        session = res['session_handle']
        options = {'types': SOURCE_MONITOR, 'multiple': False, 'cursor_mode': CURSOR_EMBEDDED,
                   'persist_mode': PERSIST_UNTIL_REVOKED}
        token = read_token(token_file)
        if token:
            options['restore_token'] = token
        code, _res = portal.select_sources(session, options)
        if code != RESPONSE_OK:
            return EXIT_REFUSED, TEXT['cancelled'] if code == RESPONSE_CANCELLED else TEXT['refused'] % code, None
        code, res = portal.start(session)
        if code == RESPONSE_CANCELLED:
            return EXIT_REFUSED, TEXT['cancelled'], None
        if code != RESPONSE_OK:
            return EXIT_REFUSED, TEXT['refused'] % code, None
        save_token(token_file, res.get('restore_token'))
        streams = res.get('streams') or []
        if not streams:
            return EXIT_STOPPED, TEXT['no_stream'], None
        return EXIT_OK, '', (portal.open_remote(session), int(streams[0][0]))
    except PortalMissing as e:
        return EXIT_NO_PORTAL, TEXT[str(e)], None
    except Exception as e:          # GLib.Error of a portal call: one line, never a traceback
        return EXIT_FAILED, TEXT['failed'] % (str(e).splitlines() or ['no message'])[0][:200], None


def stream(pipeline, portal, write_header):
    """Run the pipeline until it stops. Returns (exit code, why).

    `pipeline.run(on_size)` blocks and returns 'parent' (sender gone or stopped us), 'eos', ('error', text) or
    ('size', (w, h)); `on_size(w, h)` is called before the first picture of a size. `portal.closed` is True once
    the portal closed the session (the share was revoked from the desktop)."""
    first = []

    def on_size(w, h):
        if not first:
            first.append((w, h))
            write_header(HEADER % (w, h))
            return True
        return (w, h) == first[0]

    outcome = pipeline.run(on_size)
    if outcome == 'parent':
        return EXIT_OK, ''
    portal.settle()                 # a revoked share: the portal's Closed signal may come after the stream's end
    if getattr(portal, 'closed', False):
        return EXIT_STOPPED, TEXT['stopped']
    if isinstance(outcome, tuple) and outcome[0] == 'size':
        return EXIT_SIZE, TEXT['size'] % (first[0] + tuple(outcome[1]))
    if outcome == 'eos':
        return EXIT_STOPPED, TEXT['stopped']
    return EXIT_FAILED, TEXT['ended'] % (outcome[1] if isinstance(outcome, tuple) else outcome)


def capture(portal, make_pipeline, token_file, fps, write_header, err=None):
    """The whole run: share, stream, close. Returns the exit code; a stop of our own says one line."""
    code, why, remote = open_share(portal, token_file)
    if code == EXIT_OK:
        pw_fd, node = remote
        code, why = stream(make_pipeline(pw_fd, node, fps), portal, write_header)
    portal.close()
    if why:
        say(why, err)
    return code


# --- the real portal and pipeline (PyGObject) -----------------------------------------------------------------

def load_gi():
    """(Gio, GLib, Gst) or raise ImportError / ValueError."""
    import gi
    gi.require_version('Gst', '1.0')
    from gi.repository import Gio, GLib, Gst
    return Gio, GLib, Gst


class DBusPortal:
    """org.freedesktop.portal.ScreenCast over the session bus."""
    DEST, PATH = 'org.freedesktop.portal.Desktop', '/org/freedesktop/portal/desktop'
    IFACE = 'org.freedesktop.portal.ScreenCast'

    def __init__(self, Gio, GLib):
        self.Gio, self.GLib = Gio, GLib
        try:
            self.bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        except GLib.Error:
            raise PortalMissing('no_bus') from None
        self.sender = self.bus.get_unique_name()[1:].replace('.', '_')
        self.loop = GLib.MainLoop()
        self.n = 0
        self.session = None
        self.closed = False
        self._closed_sub = None

    def _call(self, method, params, fds=False):
        try:
            if fds:
                return self.bus.call_with_unix_fd_list_sync(self.DEST, self.PATH, self.IFACE, method, params, None,
                                                            self.Gio.DBusCallFlags.NONE, -1, None, None)
            return self.bus.call_sync(self.DEST, self.PATH, self.IFACE, method, params, None,
                                      self.Gio.DBusCallFlags.NONE, -1, None)
        except self.GLib.Error as e:
            if any(n in (e.message or '') for n in ('ServiceUnknown', 'UnknownMethod', 'UnknownInterface',
                                                     'UnknownObject', 'NameHasNoOwner')):
                raise PortalMissing('no_portal') from None
            raise

    def _request(self, method, build):
        """Call a method that answers through a Request object; wait for its Response (the dialog may be open)."""
        self.n += 1
        token = 'sgl_%d_%d' % (os.getpid(), self.n)
        path = '/org/freedesktop/portal/desktop/request/%s/%s' % (self.sender, token)
        got = {}

        def on_response(_c, _s, _p, _i, _sig, params):
            got['code'], got['res'] = params.unpack()
            self.loop.quit()
        sub = self.bus.signal_subscribe(self.DEST, 'org.freedesktop.portal.Request', 'Response', path, None,
                                        self.Gio.DBusSignalFlags.NO_MATCH_RULE, on_response)
        try:
            self._call(method, build(token))
            self.loop.run()
        finally:
            self.bus.signal_unsubscribe(sub)
        return got.get('code', 2), got.get('res', {})

    def create_session(self):
        V = self.GLib.Variant
        code, res = self._request('CreateSession', lambda tok: V('(a{sv})', ({
            'handle_token': V('s', tok), 'session_handle_token': V('s', tok + 's')},)))
        if code == RESPONSE_OK:
            self.session = res['session_handle']
            self._closed_sub = self.bus.signal_subscribe(
                self.DEST, 'org.freedesktop.portal.Session', 'Closed', self.session, None,
                self.Gio.DBusSignalFlags.NONE, self._on_closed)
        return code, res

    def settle(self, seconds=0.5):
        """Handle the signals already on their way (Session.Closed) for up to `seconds`."""
        ctx = self.GLib.MainContext.default()
        end = self.GLib.get_monotonic_time() + int(seconds * 1e6)
        while not self.closed and self.GLib.get_monotonic_time() < end:
            if not ctx.iteration(False):
                self.GLib.usleep(20000)

    def _on_closed(self, *_):
        self.closed = True
        self.session = None          # closed by the portal: nothing to close at the end

    def select_sources(self, session, options):
        V = self.GLib.Variant
        kinds = {'types': 'u', 'multiple': 'b', 'cursor_mode': 'u', 'persist_mode': 'u', 'restore_token': 's'}
        return self._request('SelectSources', lambda tok: V('(oa{sv})', (session, dict(
            {k: V(kinds[k], v) for k, v in options.items()}, handle_token=V('s', tok)))))

    def start(self, session):
        V = self.GLib.Variant
        return self._request('Start', lambda tok: V('(osa{sv})', (session, '', {'handle_token': V('s', tok)})))

    def open_remote(self, session):
        reply, fds = self._call('OpenPipeWireRemote', self.GLib.Variant('(oa{sv})', (session, {})), fds=True)
        return fds.get(reply.unpack()[0])

    def close(self):
        if self.session:
            try:
                self.bus.call_sync(self.DEST, self.session, 'org.freedesktop.portal.Session', 'Close', None, None,
                                   self.Gio.DBusCallFlags.NONE, 2000, None)
            except self.GLib.Error:
                pass
            self.session = None


class GstPipeline:
    """pipewiresrc ! videoconvert ! NV12 ! videorate ! fdsink fd=1, run on the portal's main loop."""

    def __init__(self, Gst, GLib, pw_fd, node, fps, out_fd=1, rate_sample=0):
        Gst.init(None)
        self.Gst, self.GLib = Gst, GLib
        self.pipe = Gst.parse_launch(
            'pipewiresrc name=src fd=%d path=%d do-timestamp=true keepalive-time=1000 ! videoconvert ! '
            'video/x-raw,format=NV12 ! videorate name=rate ! video/x-raw,framerate=%d/1 ! '
            'fdsink name=out fd=%d sync=false' % (pw_fd, node, fps, out_fd))
        self.rate_sample = rate_sample

    def run(self, on_size):
        Gst, GLib = self.Gst, self.GLib
        loop = GLib.MainLoop()
        result = ['eos']
        size = [None]

        def stop(outcome):
            result[0] = outcome
            loop.quit()

        def on_buffer(pad, _info):
            if self.rate_sample:
                self.rate_sample -= 1
                if self.rate_sample == 0:
                    rate = self.pipe.get_by_name('rate')
                    print('SGL-RATE', *rate.get_properties('in', 'out', 'duplicate', 'drop'),
                          file=sys.stderr, flush=True)
            caps = pad.get_current_caps()
            s = caps.get_structure(0) if caps else None
            wh = (s.get_value('width'), s.get_value('height')) if s else None
            if wh and wh != size[0]:
                if on_size(*wh):
                    size[0] = wh
                else:
                    GLib.idle_add(stop, ('size', wh))
                    return Gst.PadProbeReturn.DROP
            return Gst.PadProbeReturn.OK

        def on_message(_bus, msg):
            if msg.type == Gst.MessageType.EOS:
                stop('eos')
            elif msg.type == Gst.MessageType.ERROR:
                err, _dbg = msg.parse_error()
                gone = msg.src.get_name() == 'out'      # fdsink could not write: the sender closed the pipe
                stop('parent' if gone else ('error', err.message))

        if self.rate_sample:
            last = {}

            def trace_gap(pad, info, stage):
                now = time.monotonic_ns()
                previous = last.get(stage)
                last[stage] = now
                if previous is not None and now - previous > 50_000_000:
                    print('SGL-GAP', stage, previous, now, file=sys.stderr, flush=True)
                return Gst.PadProbeReturn.OK

            for stage, element, port in [('source', 'src', 'src'), ('before', 'rate', 'sink'), ('after', 'rate', 'src')]:
                pad = self.pipe.get_by_name(element).get_static_pad(port)
                pad.add_probe(Gst.PadProbeType.BUFFER, trace_gap, stage)

        self.pipe.get_by_name('out').get_static_pad('sink').add_probe(Gst.PadProbeType.BUFFER, on_buffer)
        bus = self.pipe.get_bus()
        bus.add_signal_watch()
        bus.connect('message', on_message)
        with warnings.catch_warnings():         # GLib.unix_signal_add: deprecated for GLibUnix in new PyGObject
            warnings.simplefilter('ignore', DeprecationWarning)
            for sig in (signal.SIGTERM, signal.SIGINT):
                GLib.unix_signal_add(GLib.PRIORITY_HIGH, sig, lambda: stop('parent') or False)
        self.pipe.set_state(Gst.State.PLAYING)
        loop.run()
        if result[0] == 'parent':
            # the sender stopped us: leave now. Going to NULL could wait forever on fdsink blocked writing to a pipe
            # nobody reads any more, and dropping a PLAYING pipeline crashes; the portal closes the session itself
            # when our D-Bus connection goes away.
            sys.stderr.flush()
            os._exit(EXIT_OK)
        self.pipe.set_state(Gst.State.NULL)
        return result[0]


def write_all(fd, text):
    data = text.encode('ascii')
    while data:
        data = data[os.write(fd, data):]


def write_header(text, fd=1):
    """The header line, from GStreamer's streaming thread. SIGPIPE stays ignored (Python's default) for the whole
    run, so a sender gone shows up as an error, never as a kill by SIGPIPE: here as BrokenPipeError, which ends the
    helper with exit 0 at once, and later as fdsink's write error, which is the 'parent' outcome (exit 0 too)."""
    try:
        write_all(fd, text)
    except BrokenPipeError:
        sys.stderr.flush()
        os._exit(EXIT_OK)


# --- --check: what is missing, by package name ----------------------------------------------------------------

PACKAGES = {   # piece -> package per distro family
    'debian': {'gi': 'python3-gi', 'gst': 'gir1.2-gstreamer-1.0', 'base': 'gstreamer1.0-plugins-base',
               'pipewire': 'gstreamer1.0-pipewire', 'portal': 'xdg-desktop-portal'},
    'fedora': {'gi': 'python3-gobject', 'gst': 'gstreamer1', 'base': 'gstreamer1-plugins-base',
               'pipewire': 'pipewire-gstreamer', 'portal': 'xdg-desktop-portal'},
    'arch': {'gi': 'python-gobject', 'gst': 'gstreamer', 'base': 'gst-plugins-base',
             'pipewire': 'gst-plugin-pipewire', 'portal': 'xdg-desktop-portal'},
}
INSTALL = {'debian': 'sudo apt install', 'fedora': 'sudo dnf install', 'arch': 'sudo pacman -S'}


def distro_family(os_release_text):
    """'debian', 'fedora', 'arch' or None, from the text of /etc/os-release."""
    ids = []
    for line in os_release_text.splitlines():
        key, _, value = line.partition('=')
        if key in ('ID', 'ID_LIKE'):
            ids += value.strip().strip('"\'').lower().split()
    for family, names in (('debian', ('debian', 'ubuntu')), ('fedora', ('fedora', 'rhel', 'centos')),
                          ('arch', ('arch', 'manjaro', 'endeavouros'))):
        if any(i in names for i in ids):
            return family
    return None


def portal_backend(desktop):
    """The portal backend package for XDG_CURRENT_DESKTOP."""
    d = (desktop or '').upper()
    if 'HYPRLAND' in d:
        return 'xdg-desktop-portal-hyprland'
    if 'KDE' in d:
        return 'xdg-desktop-portal-kde'
    if 'GNOME' in d or 'UNITY' in d:
        return 'xdg-desktop-portal-gnome'
    return 'xdg-desktop-portal-wlr (or the portal backend of your desktop)'


def missing_line(missing, family, desktop):
    """One line naming the missing packages, or '' when nothing is missing."""
    if not missing:
        return ''
    names = PACKAGES.get(family) or PACKAGES['debian']
    pkgs = []
    for piece in missing:
        pkgs.append(names[piece])
        if piece == 'portal':
            pkgs.append(portal_backend(desktop))
    how = ('install with: %s %s' % (INSTALL[family], ' '.join(p.split(' ')[0] for p in pkgs))
           if family in INSTALL else 'install them with your package manager')
    if 'gi' in missing:
        how += ', then run this check again (the other parts can only be checked with it)'
    return 'missing for --capture pipewire: %s; %s' % (', '.join(pkgs), how)


def find_missing(load=load_gi):
    """The missing pieces, in install order: 'gi', 'gst', 'base', 'pipewire', 'portal'."""
    try:
        Gio, GLib, Gst = load()
    except ImportError:
        return ['gi']
    except ValueError:            # gi is there, the GStreamer typelib is not
        return ['gst']
    missing = []
    Gst.init(None)
    if Gst.ElementFactory.find('videoconvert') is None or Gst.ElementFactory.find('videorate') is None:
        missing.append('base')
    if Gst.ElementFactory.find('pipewiresrc') is None:
        missing.append('pipewire')
    try:
        bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        bus.call_sync(DBusPortal.DEST, DBusPortal.PATH, 'org.freedesktop.DBus.Properties', 'Get',
                      GLib.Variant('(ss)', (DBusPortal.IFACE, 'version')), None, Gio.DBusCallFlags.NONE, 5000, None)
    except GLib.Error:
        missing.append('portal')
    return missing


def check(out=None, load=load_gi, os_release='/etc/os-release', desktop=None):
    """--check: print what is missing (or that all is there). Installs nothing. Returns the exit code."""
    out = out or sys.stdout
    try:
        with open(os_release, encoding='utf-8') as f:
            family = distro_family(f.read())
    except OSError:
        family = None
    line = missing_line(find_missing(load), family,
                        os.environ.get('XDG_CURRENT_DESKTOP', '') if desktop is None else desktop)
    print(line or 'everything --capture pipewire needs is installed', file=out, flush=True)
    return EXIT_MISSING if line else EXIT_OK


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    p.add_argument('--check', action='store_true', help='name what is missing for --capture pipewire, install nothing')
    p.add_argument('--fps', type=int, default=60)
    p.add_argument('--rate-sample', type=int, default=0, help='report videorate counters at this output frame')
    p.add_argument('--token-file')
    args = p.parse_args(argv)
    if args.check:
        return check()
    if not args.token_file or not 1 <= args.fps <= 240:
        say('--token-file and an --fps of 1 to 240 are needed')
        return EXIT_USAGE
    try:
        Gio, GLib, Gst = load_gi()
    except (ImportError, ValueError):
        say(TEXT['no_gi'])
        return EXIT_MISSING
    Gst.init(None)
    if Gst.ElementFactory.find('pipewiresrc') is None:
        say(TEXT['no_plugin'])
        return EXIT_MISSING
    try:
        portal = DBusPortal(Gio, GLib)
    except PortalMissing as e:
        say(TEXT[str(e)])
        return EXIT_NO_PORTAL
    code = capture(portal, lambda fd, node, fps: GstPipeline(Gst, GLib, fd, node, fps, rate_sample=args.rate_sample),
                   args.token_file, args.fps, write_header)
    sys.stderr.flush()
    os._exit(code)      # no interpreter teardown: GStreamer's threads may still be blocked on the pipe


if __name__ == '__main__':
    sys.exit(main())
