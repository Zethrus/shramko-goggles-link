"""`--capture pipewire` (Linux, Wayland): the sender's side of linux/portal_capture.py.

The helper runs under the SYSTEM python3 (it needs PyGObject, which the venv does not have). It opens the
desktop's ScreenCast portal, writes one header line `SGL-PIPEWIRE <W>x<H>` on its stdout and then raw NV12
pictures of that size. Its stdout becomes ffmpeg's stdin directly (no copy through this process); ffmpeg reads it
with `input_args` and applies the same `stamp + fit` chain as x11grab (eyepiece_pc.encoder_command).

When the helper stops on its own it says why in one line on stderr (`portal_capture: ...`) and its exit code says
whether the run ends (`FATAL`: dialog cancelled or refused, share revoked, portal or packages missing) or the
capture just starts again (the screen size changed).

Part of Shramko Goggles Link (AGPL-3.0-or-later).
"""
import os
import selectors
import subprocess
import threading
import time
from pathlib import Path

PIPEWIRE = 'pipewire'
HELPER = Path(__file__).resolve().parent.parent / 'linux' / 'portal_capture.py'
SYSTEM_PYTHON = '/usr/bin/python3'      # not sys.executable: the venv's python has no PyGObject
NO_PYTHON_TEXT = 'no system python3 at %s: install python3 to use --capture pipewire'    # as linux/setup.sh
TOKEN_NAME = 'pipewire-restore-token'
HEADER = b'SGL-PIPEWIRE '
HEADER_MAX = 64
REASON_PREFIX = 'portal_capture: '
# The first run waits for the desktop's "share your screen" dialog. 30 s keeps it a quiet step like an encoder
# probe (deadman.PROGRESS_S is 45 s); later runs use the restore token and answer in well under a second.
WAIT_S = 30.0
EXIT_MISSING, EXIT_NO_PORTAL, EXIT_REFUSED, EXIT_STOPPED = 3, 4, 5, 6      # as linux/portal_capture.py
FATAL = (EXIT_MISSING, EXIT_NO_PORTAL, EXIT_REFUSED, EXIT_STOPPED)
CHECK_TIMEOUT_S = 10.0

WAYLAND_TEXT = ('this is a Wayland session: x11grab would send a black picture to the goggles. Start with '
                '--capture pipewire (the screen is picked in the desktop\'s share dialog), or give --capture x11grab '
                'to use it anyway')


class PortalError(RuntimeError):
    """The capture could not start, or stopped; str() is one line. `fatal`: the run should end."""

    def __init__(self, text, fatal=True):
        super().__init__(text)
        self.fatal = fatal


def system_python():
    """Always /usr/bin/python3, never a PATH lookup: with a venv active that would find the venv's python, which
    has no PyGObject, and the check would then name python3-gi as missing when it is installed."""
    return SYSTEM_PYTHON


def token_path():
    """The portal's restore token, next to settings.json (~/.config/shramko-goggles-link/)."""
    import settings
    return settings.settings_dir() / TOKEN_NAME


def helper_command(fps, token_file, python=None):
    return [python or system_python(), '-I', str(HELPER), '--fps', str(int(fps)), '--token-file', str(token_file)]


def input_args(width, height, fps):
    """ffmpeg's input for the helper's pictures on stdin."""
    return ['-f', 'rawvideo', '-pix_fmt', 'nv12', '-video_size', '%dx%d' % (width, height),
            '-framerate', str(int(fps)), '-i', 'pipe:0']


def is_wayland(env=None):
    env = os.environ if env is None else env
    return (env.get('XDG_SESSION_TYPE') or '').strip().lower() == 'wayland'


def missing_text(run=subprocess.run, python=None):
    """What the helper's --check says is missing ('' when nothing is, or when the check itself cannot run)."""
    python = python or system_python()
    if not os.path.exists(python):
        return NO_PYTHON_TEXT % python
    try:
        r = run([python, '-I', str(HELPER), '--check'], capture_output=True, text=True,
                timeout=CHECK_TIMEOUT_S)
    except (OSError, subprocess.SubprocessError):
        return ''
    lines = [x.strip() for x in (r.stdout or '').splitlines() if x.strip()]
    return lines[-1] if r.returncode != 0 and lines else ''


def wayland_stop_line(missing=''):
    """The one line when a Wayland session would stream x11grab by default."""
    return WAYLAND_TEXT + ('. ' + missing if missing else '')


def parse_header(line):
    """(w, h) from b'SGL-PIPEWIRE 2560x1440', or None."""
    if not line.startswith(HEADER):
        return None
    w, sep, h = line[len(HEADER):].decode('ascii', 'replace').strip().partition('x')
    if not sep or not (w.isdigit() and h.isdigit()):
        return None
    w, h = int(w), int(h)
    return (w, h) if 16 <= w <= 16384 and 16 <= h <= 16384 and w % 2 == 0 and h % 2 == 0 else None


class PortalCapture:
    """One run of the helper: start() -> (w, h); `stdout` goes to ffmpeg as stdin; stop() ends it."""

    def __init__(self, fps, token_file, python=None, wait_s=WAIT_S, log=print, popen=subprocess.Popen,
                 command=None):
        self.fps = int(fps)
        self.cmd = command or helper_command(fps, token_file, python)
        self.wait_s, self.log, self.popen = wait_s, log, popen
        self.proc = None
        self.size = None
        self.rate_counts = None
        self.capture_gaps = []
        self._lines = []
        self._drain = None

    def _read_stderr(self):
        for raw in iter(self.proc.stderr.readline, b''):
            line = raw.decode('utf-8', 'replace').strip()
            if line.startswith('SGL-GAP '):
                fields = line.split()[1:]
                if (len(fields) == 3 and fields[0] in ('source', 'before', 'after')
                        and all(s.isdecimal() and len(s) <= 20 for s in fields[1:])):
                    start, end = map(int, fields[1:])
                    if end - start > 50_000_000 and len(self.capture_gaps) < 2048:
                        self.capture_gaps.append((fields[0], start / 1e9, end / 1e9))
                continue
            if line.startswith('SGL-RATE '):
                fields = line.split()[1:]
                if len(fields) == 4 and all(s.isdecimal() and len(s) <= 20 for s in fields):
                    self.rate_counts = tuple(map(int, fields))
                continue
            if line:
                self._lines.append(line)
                del self._lines[:-20]

    def reason(self):
        """The helper's own line about why it stopped, without its prefix; else its last stderr line or ''."""
        own = [x for x in self._lines if x.startswith(REASON_PREFIX)]
        if own:
            return own[-1][len(REASON_PREFIX):]
        return self._lines[-1] if self._lines else ''

    def _read_header(self):
        """Read the header byte by byte (nothing of the first picture is taken). None on EOF or time-out."""
        fd = self.proc.stdout.fileno()
        sel = selectors.DefaultSelector()
        sel.register(fd, selectors.EVENT_READ)
        line, end = b'', time.monotonic() + self.wait_s
        told = False
        try:
            while len(line) < HEADER_MAX:
                left = end - time.monotonic()
                if left <= 0:
                    return None, 'timeout'
                if not sel.select(min(left, 2.0)):
                    if not told and self.log:
                        self.log('Waiting for the first frame. If the share dialog is open, choose a screen.')
                        told = True
                    continue
                b = os.read(fd, 1)
                if not b:
                    return None, 'eof'
                if b == b'\n':
                    return line, ''
                line += b
            return None, 'bad'
        finally:
            sel.close()

    def start(self):
        try:
            self.proc = self.popen(self.cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                   stderr=subprocess.PIPE, bufsize=0)
        except FileNotFoundError:
            raise PortalError(NO_PYTHON_TEXT % self.cmd[0]) from None
        self._drain = threading.Thread(target=self._read_stderr, name='portal-capture-stderr', daemon=True)
        self._drain.start()
        line, why = self._read_header()
        size = parse_header(line) if line is not None else None
        if size is None:
            if why == 'timeout':
                self.stop()
                raise PortalError('no screen capture frame arrived within %g s. Retry screen sharing.' % self.wait_s)
            code = self.wait(3.0)
            self.stop()
            text = self.reason() or ('the screen capture helper stopped (exit %s)' % code if why == 'eof'
                                     else 'the screen capture helper sent no size')
            raise PortalError(text, fatal=code in FATAL or why != 'eof')
        self.size = size
        return size

    @property
    def stdout(self):
        return self.proc.stdout

    def handed_over(self):
        """ffmpeg has its own copy of the pipe: close ours, so ffmpeg sees the end when the helper stops."""
        try:
            self.proc.stdout.close()
        except OSError:
            pass

    def input_args(self):
        return input_args(self.size[0], self.size[1], self.fps)

    def wait(self, timeout):
        try:
            code = self.proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            return None
        if self._drain is not None:
            self._drain.join(1.0)
        return code

    def ended(self, timeout=2.0):
        """After ffmpeg's input ended: None if the helper still runs, else PortalError (fatal or not)."""
        code = self.wait(timeout)
        if code is None:
            return None
        text = self.reason() or 'the screen capture helper stopped (exit %s)' % code
        return PortalError(text, fatal=code in FATAL)

    def stop(self):
        p = self.proc
        if p is None or p.poll() is not None:
            return
        p.terminate()
        try:
            p.wait(timeout=3)
        except subprocess.TimeoutExpired:
            p.kill()
            try:
                p.wait(timeout=2)
            except subprocess.TimeoutExpired:
                pass
