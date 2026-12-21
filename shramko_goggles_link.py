"""Shramko Goggles Link - one launcher: plug in the goggles, see your monitor.

Run it and it does the rest, whatever the PC looks like:

  1. waits for DJI Goggles 3 on USB (no need to start it in any particular order);
  2. reaches the goggles through whichever USB driver the PC already has - DJI Assistant 2
     old or new - and on a PC with no DJI software at all it binds Windows' own WinUSB
     driver by itself (one Windows confirmation, first run only);
  3. does nothing on the goggles while DJI Assistant 2 is open (it also updates their firmware): it asks
     whether to close it, and never ends its window by force;
  4. turns on the goggles' service mode (temporary, gone after a power cycle), installs the
     receiver and starts streaming the desktop;
  5. picks an encoder that works on this PC (NVIDIA, AMD, Intel or the processor) and only
     says "ready" once the goggles report frames on their display;
  6. keeps a log of every run in %LOCALAPPDATA%\\ShramkoGogglesLink\\logs.

    python shramko_goggles_link.py            # the normal run
    python shramko_goggles_link.py --selfcheck
    python shramko_goggles_link.py --goggles <name>   # several DJI devices on USB; name as --selfcheck prints it

AGPL-3.0-or-later.
"""
import math
import os
import platform
import subprocess
import sys
import time
from pathlib import Path

if __name__ == '__main__' and sys.argv[1:2] == ['--analog-run']:
    # 1.7.1 Analog FPV panel: this exe in its hidden mode runs one verb of a checked analog package
    # (gui/analog_runner.py). Before anything else: no window, no console, no log, no adb, no instance guard, and
    # nothing at its exit (no adb kill-server).
    from gui.analog_runner import hidden_main
    sys.exit(hidden_main(sys.argv[2:]))

__version__ = '1.8.4'

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / 'orchestrator'))
sys.path.insert(0, str(HERE / 'eyepiece-pc'))

ISSUES = 'https://github.com/AndriiShramko/shramko-goggles-link/issues'
PAGE = 'https://drony-bydgoszcz.flyreelstudio.eu/en/dji-goggles/'
DETAILS = PAGE + 'safety/'               # "How it works and safety" page (mirror: docs/warnings.md)
DJI_ASSISTANT = 'https://www.dji.com/downloads/softwares/dji-assistant-2-consumer-drones-series'


# ---------------------------------------------------------------------------------------------
# Log: everything the window shows also goes to a file, so a failed run can be read afterwards
# ---------------------------------------------------------------------------------------------

class Tee:
    def __init__(self, stream, fh):
        self.stream, self.fh = stream, fh

    def write(self, s):
        try:
            self.stream.write(s)
        except Exception:  # noqa: BLE001
            pass
        try:
            self.fh.write(s)
            self.fh.flush()
        except Exception:  # noqa: BLE001
            pass
        return len(s)

    def flush(self):
        try:
            self.stream.flush()
        except Exception:  # noqa: BLE001
            pass

    def reconfigure(self, **_kw):
        pass

    def isatty(self):
        return False


LOG = {'path': None, 'fh': None, 'console': None}


def logs_folder():
    """The folder of the run logs (start_log; the window's Goggles -> PC tab writes its own there, gui/recv/runlog.py)."""
    return Path(os.environ.get('LOCALAPPDATA') or Path.home()) / 'ShramkoGogglesLink' / 'logs'


def start_log():
    base = logs_folder()
    try:
        base.mkdir(parents=True, exist_ok=True)
        old = sorted(base.glob('run-*.log'))
        for f in old[:-19]:
            f.unlink(missing_ok=True)
        path = base / time.strftime('run-%Y%m%d-%H%M%S.log')
        fh = open(path, 'w', encoding='utf-8', errors='replace')
    except OSError:
        return
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding='utf-8', errors='replace', line_buffering=True)
        except Exception:  # noqa: BLE001
            pass
    LOG.update(path=path, fh=fh, console=sys.stdout)
    sys.stdout = Tee(sys.stdout, fh)
    sys.stderr = Tee(sys.stderr, fh)


def _progress():
    """A log or status line from the main thread = the program is making progress (the keep-alive for the
    goggles' watchdog needs it, t1-d round 2)."""
    dm = sys.modules.get('deadman')
    if dm is not None:
        dm.progress()


ENABLE_QUICK_EDIT_MODE, ENABLE_EXTENDED_FLAGS = 0x0040, 0x0080


def quick_edit_off(kernel32):
    """Clear conhost's QuickEdit (Windows 10 default): one click into the window starts a selection that
    blocks every console write of the main thread, the stuck loop stops the keep-alive after 45 s and the
    goggles' watchdog then ends the stream (gate-5 review). True when the mode was changed."""
    try:
        import ctypes
        from ctypes import wintypes
        h = kernel32.GetStdHandle(-10)                       # STD_INPUT_HANDLE
        mode = wintypes.DWORD()
        if not kernel32.GetConsoleMode(h, ctypes.byref(mode)):
            return False                                     # no console of ours (redirected, pythonw)
        new = (mode.value | ENABLE_EXTENDED_FLAGS) & ~ENABLE_QUICK_EDIT_MODE
        return new != mode.value and bool(kernel32.SetConsoleMode(h, new))
    except Exception:  # noqa: BLE001
        return False


def log_only(text, mark=True):
    """Details for the log file that would only be noise in the window."""
    if mark:
        _progress()
    if LOG['fh']:
        try:
            LOG['fh'].write(text.rstrip('\n') + '\n')
            LOG['fh'].flush()
        except Exception:  # noqa: BLE001
            pass


def console_status(line, mark=True):
    """A status line that overwrites itself in the window (and is not written to the log)."""
    if mark:
        _progress()
    out = LOG['console'] or sys.stdout
    try:
        out.write('\r' + line[:118].ljust(118))
        out.flush()
    except Exception:  # noqa: BLE001
        pass


FLOW_PREFIX = 'picture flow 3 s:'      # = eyepiece_pc.FLOW_PREFIX (lane 182-b006, the 3 s counters line)
LOW_RATE_PREFIX = 'Low picture rate:'   # = eyepiece_pc.LOW_RATE_PREFIX (its cause line)


def flow_stats_line(line, state, log_only):
    """Lane 182-b006: True for the sender's counters and cause lines, handled here. They are not progress (#76: only a
    stats line with growing `shown` is), not the console's status line and not in the stats line's one-in-ten count;
    the counters line goes to the log one in ten, the cause line always (the window reads it from the log)."""
    if not line.startswith((FLOW_PREFIX, LOW_RATE_PREFIX)):
        return False
    state['flow'] = state.get('flow', 0) + 1
    if line.startswith(LOW_RATE_PREFIX) or state['flow'] % 10 == 1:
        log_only(line, mark=False)
    return True


def plain_stats_line(line):
    """An ordinary periodic stats line (logged one in ten); every other `on_stats` line is an event and is always
    logged (d1.2: `picture stopped:`, `picture back:`, restarts, capture restart were thinned away)."""
    return ' fps avg |' in line or (line.startswith('web360: ') and ' | view ' in line)


def say(text='', mark=True):
    if mark:
        _progress()
    print(text, flush=True)


# ---------------------------------------------------------------------------------------------
# Command line: an unknown flag never starts a run (a smoke test must not reach the goggles)
# ---------------------------------------------------------------------------------------------

FLAGS = {'--selfcheck', '--restore-usb', '--version', '--about', '--scan-report', '--uninstall', '--once',
         '--help', '-h',
         '--no-update-check',             # 1.3.1 contract 6: read by update_notice.at_start (lane d)
         '--goggles-buttons',             # 1.3.1 lane b2: experimental button grab (bridge -b), off by default
         '--experimental-bridge',         # t4-a: Goggles 2 / Integra path (orchestrator/bridge_goggles2.py), off by default
         '--list-monitors', '--tune-full', '--tuning-json',   # T2 contract 9: passed on to the sender as they are
         '--match-display',               # train 1.6.2 (u162-res): the captured monitor runs 1920x1080 while streaming
         '--no-match-display',            # 1.6.4 (u164-res): keep the monitor mode (the switch is on by default)
         '--gui', '--cli',                # train GUI: no options or --gui = the window (Windows), --cli = the console
         '--sim-cap',                     # sims capped at the stream's fps while the picture is up (simcaps.py)
         '--pause-analog',                # 171 coexist C2b: the console's yes to P1 (Analog FPV Permanent paused)
         '--tinkerglass'}                 # docs/TINKERGLASS.md: the picture through tinkerglass' PC Display (console)
GUI_FLAG, CLI_FLAG = '--gui', '--cli'
TINKERGLASS_FLAG = '--tinkerglass'       # = tinkerglass_mode.FLAG
BUTTONS_FLAG = '--goggles-buttons'
PAUSE_ANALOG_FLAG = '--pause-analog'
MATCH_DISPLAY_FLAG = '--match-display'   # = eyepiece_pc's flag; with --web360 the 360 rules win
NO_MATCH_DISPLAY_FLAG = '--no-match-display'
# 1.6.4 (u164-res, owner 06.12: minimal latency): without either flag a stream gets this, so the sender switches a
# monitor larger than 1920x1080 or not 16:9 (the Quality screen's condition) and a monitor already at 1920x1080 gets
# the bare flag's no-resize chain (R5); not with --web360 or --play360
MATCH_DISPLAY_AUTO = '--match-display=auto'
BRIDGE_FLAG = '--experimental-bridge'    # = device_profiles.BRIDGE_FLAG
TUNING_FLAGS = ('--list-monitors', '--tune-full', '--tuning-json')
REPORT_FLAGS = ('--list-monitors', '--tuning-json')     # answer and exit: no goggles, no guard, no admin, no adb
PLAY360_FLAGS = ('--play360', '--fov360', '--predict360-ms')   # contract 15 (t5-a stage 5): the 360 player
# u164-q Q3c: tester options of the encoder (keyframe period, VBV buffer); defaults unchanged, Goggles 3 path only
ENCODER_TEST_FLAGS = ('--keyframe-interval', '--vbv-ms')
STREAM_VALUE_FLAGS = ('--preset', '--monitor', '--latprobe', '--latprobe-dir', '--framing',
                      *PLAY360_FLAGS, *ENCODER_TEST_FLAGS)   # also "--name value"
VALUE_FLAGS = {'--goggles', *STREAM_VALUE_FLAGS}
STREAM_PREFIXES = ('--encoder', '--capture', '--fps', '--frames', '--idle-minutes',
                   '--x264-threads',      # passed on as --name=value; --x264-threads: 1.3.1 contract 3 (lane c)
                   '--preset', '--monitor', '--framing',   # T2 contract 9 (t2-b stage 8); --framing: t2-a
                   '--latprobe', '--latprobe-dir',   # contract 14 probe mode
                   *PLAY360_FLAGS, *ENCODER_TEST_FLAGS)
# web360: lane t3-a stage 4, a 360 video site in our own browser; bare `--web360` = deovr (stream_options)
WEB360_FLAGS = ('--web360', '--web360-fov', '--web360-hook',
                '--web360-display', '--web360-predict-ms', '--web360-drag')
FLAGS.add(WEB360_FLAGS[0])
N3_REPORT_FLAG = '--experimental-n3-report'     # lane n3-a: read-only N3 readiness report over an open adb
FLAGS.add(N3_REPORT_FLAG)
N3_CHECK_FLAG = '--experimental-n3-check'       # lane n3-b: same read-only checks, but says first if the N3 is ready
FLAGS.add(N3_CHECK_FLAG)
N3_ADB_FLAG = '--experimental-n3-adb'           # lane n3-b: open the N3 root command channel over DUML (stock RNDIS; no composition change)
FLAGS.add(N3_ADB_FLAG)
N3_STREAM_FLAG = '--experimental-n3-stream'     # lane n3-c: open the root command channel (as n3-b), then the PC screen to the N3 over the stock RNDIS link (OpenN3Display path)
FLAGS.add(N3_STREAM_FLAG)
N3_SWEEP_FLAG = '--experimental-n3-sweep'       # lane n3-b probe: the fw 11/13 d6 wall payload sweep over the DUML port; read-only, writes nothing
FLAGS.add(N3_SWEEP_FLAG)
N3_ANALOG_FLAG = '--experimental-n3-analog'     # 181-n3-onebutton: temp-root (n3-b) -> the analog package's Try, one start, as on a Goggles 3
FLAGS.add(N3_ANALOG_FLAG)
N3_ANALOG_PKG_FLAG = '--analog-package'         # the checked analog package folder (analog_cli.py) the N3 Try runs
VALUE_FLAGS.add(N3_ANALOG_PKG_FLAG)
N3_ANALOG_WRITES_FLAG = '--analog-writes'       # a JSON file: the channel's `writes` of that version (none = nothing declared)
VALUE_FLAGS.add(N3_ANALOG_WRITES_FLAG)
# 181-n3 (bug B-063): the N3 firmware the user tells us, so the gate can refuse before any USB
# activity on a firmware where it crashed Windows. Accepts --n3-firmware=NUMBER and --n3-firmware NUMBER.
N3_FW_FLAG = '--n3-firmware'
VALUE_FLAGS.add(N3_FW_FLAG)
# Optional N3 encoder, for PCs without NVIDIA. Default stays OpenN3Display's d3d11-nvenc.
N3_ENCODER_FLAG = '--n3-encoder'
VALUE_FLAGS.add(N3_ENCODER_FLAG)
# n3-b/n3-c use --stop to undo the activation; it has to be a known flag or check_argv refuses the
# whole command line before those lanes ever see it (koderkolyok's v1.6.6-n3-test-2 report).
FLAGS.add('--stop')


def n3_firmware_arg(argv):
    """The firmware number the user gave on the command line (--n3-firmware=NUMBER or
    --n3-firmware NUMBER), or None. The gate (n3_firmware.gate_refusal) decides on it."""
    for i, a in enumerate(argv):
        if a.startswith(N3_FW_FLAG + '='):
            return a.split('=', 1)[1].strip()
        if a == N3_FW_FLAG and i + 1 < len(argv):
            return argv[i + 1].strip()
    return None


def n3_encoder_arg(argv):
    """The optional N3 encoder name (--n3-encoder=NAME or --n3-encoder NAME), or None."""
    for i, a in enumerate(argv):
        if a.startswith(N3_ENCODER_FLAG + '='):
            return a.split('=', 1)[1].strip()
        if a == N3_ENCODER_FLAG and i + 1 < len(argv):
            return argv[i + 1].strip()
    return None
STREAM_VALUE_FLAGS += WEB360_FLAGS[1:]
VALUE_FLAGS |= set(WEB360_FLAGS[1:])
STREAM_PREFIXES += WEB360_FLAGS
BRIDGE_PREFIXES = ('--bridge-bitrate-mbps', '--bridge-seconds')   # bridge path only, accepted only with BRIDGE_FLAG
BRIDGE_ONLY_FLAGS = {'--bridge-probe'}  # = bridge_goggles2.BRIDGE_FLAGS; accepted only with BRIDGE_FLAG
# contract C1 (train 1.6.1, u161-ux M1): the risk-box consent for a DJI Goggles 2. The window adds it only from the
# Goggles screen's start_bridge(True); accepted only with BRIDGE_FLAG; bridge_path hands it to the bridge
# (argv, and goggles2_consent= once run_bridge declares it), where lane u161-f1 refuses a Goggles 2 without it.
GOGGLES2_CONSENT_FLAG = '--goggles2-consent'
# lead 38 (experimental, off by default, command line only): integra_native.FLAG, the Goggles 3 no-resize capture
# chain for the Integra on the bridge path; accepted only with BRIDGE_FLAG, so no Goggles 3 / N3 run carries it
INTEGRA_NATIVE_FLAG = '--experimental-integra-native-capture'
# int pr73 (lead 22): the 360 player and the 360 site are Goggles 3 path features; with BRIDGE_FLAG they are refused
NOT_WITH_BRIDGE = PLAY360_FLAGS + WEB360_FLAGS + ENCODER_TEST_FLAGS   # u164-q: the bridge's encoder is not ours
# t2-w r2 M1: the names are matched exactly (`--mon=X` or `--latprobe-d=X` would be argparse abbreviations in the
# sender, a value the launcher never checked), and each is taken once: argparse keeps the LAST of a repeated key.


def stream_name(a):
    """`--name` of a `--name=value` the sender gets, else None (exact names only, no abbreviations)."""
    name, eq, _ = a.partition('=')
    return name if eq and name in STREAM_PREFIXES else None


def bridge_name(a):
    """`--name` of a `--name=value` the bridge path takes (exact names only), else None."""
    name, eq, _ = a.partition('=')
    return name if eq and name in BRIDGE_PREFIXES else None


VIDEO_EXTENSIONS = ('.mp4', '.m4v', '.mov', '.mkv', '.webm', '.avi')


def dropped_video(argv):
    """argv with a bare video path (a file dropped on the program) as `--play360=<path>` (contract 15).

    A bare argument maps when it has a video extension or is an existing file; values of `--name value`
    options stay as they are. Anything else is left for `check_argv` to refuse."""
    out, k = [], 0
    while k < len(argv):
        a = argv[k]
        if a in VALUE_FLAGS and k + 1 < len(argv):
            out += [a, argv[k + 1]]
            k += 2
            continue
        if a and not a.startswith('-') and (os.path.splitext(a)[1].lower() in VIDEO_EXTENSIONS
                                            or os.path.isfile(a)):
            a = '--play360=' + a
        out.append(a)
        k += 1
    return out


PLAY360_GL_TIMEOUT_S = 10.0   # a new process + one OpenGL context: about a second on a working driver
PLAY360_GL_CHECK = None       # the function the check process runs (None = gl_view.check_gl; tests set their own)


def play360_gl_ready(timeout=None):
    """Review t5a-s5 m4/m8: moderngl and one OpenGL 3.3 context on the player's adapter, tried in a child process
    (moderngl and glcontext keep the GIL while a driver hangs, so a thread's limit could not fire); the child is
    ended when the limit passes. Raises gl_view.GLUnavailable (no moderngl, no GL 3.3, no answer in time).
    The frozen build needs multiprocessing.freeze_support() first in __main__ (below)."""
    import multiprocessing
    from vr360 import gl_view
    timeout = PLAY360_GL_TIMEOUT_S if timeout is None else timeout
    mp = multiprocessing.get_context('spawn')
    recv, send = mp.Pipe(duplex=False)
    p = mp.Process(target=gl_view.check_gl_child, args=(send, PLAY360_GL_CHECK), name='gl-check', daemon=True)
    try:
        p.start()
    except Exception as e:  # noqa: BLE001 - no check process = no 360 player
        recv.close()
        raise gl_view.GLUnavailable('360 player needs OpenGL 3.3: the OpenGL check could not start (%s)'
                                    % (str(e).splitlines() or [repr(e)])[0][:160]) from None
    finally:
        send.close()
    try:
        if not recv.poll(timeout):
            p.terminate()
            p.join(2.0)
            raise gl_view.GLUnavailable('360 player needs OpenGL 3.3: the graphics driver did not create a '
                                        'context within %g s' % timeout)
        try:
            kind, text = recv.recv()
        except (EOFError, OSError):
            p.join(2.0)
            raise gl_view.GLUnavailable('360 player needs OpenGL 3.3: the OpenGL check ended without an answer '
                                        '(exit code %s)' % p.exitcode) from None
    finally:
        recv.close()
    p.join(2.0)
    if p.is_alive():
        p.terminate()
    if kind == 'ok':
        return text
    if kind == 'gl':
        raise gl_view.GLUnavailable(text)
    raise gl_view.GLUnavailable('360 player needs OpenGL 3.3, not available here (%s)' % text)


def play360_option(args, find_ffmpeg=None, probe=None):
    """`--play360 FILE` is checked here, before the instance guard, adb, USB or the goggles: a missing file,
    a file that is not a 360 video, or a PC where the player cannot render (no moderngl, no OpenGL 3.3 context
    within PLAY360_GL_TIMEOUT_S) stops with one line. `args` = `sender_args(...)` (None: no picture session).
    Returns the probe of the file, or None."""
    path = getattr(args, 'play360', None)
    if not path:
        return None
    if not os.path.isfile(path):
        say(f'--play360 {path!r} is not a file: nothing was started')
        raise SystemExit(2)
    import eyepiece_pc
    from vr360 import decode, gl_view
    try:
        ffmpeg = (find_ffmpeg or eyepiece_pc.find_ffmpeg)(getattr(args, 'ffmpeg', None))
        info = (probe or decode.probe)(path, ffmpeg)
        play360_gl_ready()
        return info
    except (decode.Refused, gl_view.GLUnavailable) as e:
        say(f'{e}: nothing was started')
        raise SystemExit(2) from None


def stream_options(argv):
    """The launcher arguments the sender gets, each as one `--name=value` (or a bare tuning flag).

    A key without a value, with an empty value or given twice stops here: the launcher checks the same value
    the sender takes (t2-w r2 M1)."""
    out, seen, k = [], set(), 0
    while k < len(argv):
        a = argv[k]
        # web360: the bare flag is the DeoVR start; as a --name=value it is counted once like the others
        if a == WEB360_FLAGS[0]:
            a = WEB360_FLAGS[0] + '=deovr'
        if a in STREAM_VALUE_FLAGS:
            if k + 1 >= len(argv) or argv[k + 1].startswith('--'):
                raise SystemExit(f'{a} needs a value: nothing was started')
            a = f'{a}={argv[k + 1]}'
            k += 1
        elif a in VALUE_FLAGS:
            k += 2
            continue
        name = stream_name(a)
        if name:
            if not a.partition('=')[2].strip():
                raise SystemExit(f'{name} needs a value: nothing was started')
            if name in seen:
                raise SystemExit(f'{name} is given twice: nothing was started')
            seen.add(name)
            out.append(a)
        elif a in TUNING_FLAGS or a in (MATCH_DISPLAY_FLAG, NO_MATCH_DISPLAY_FLAG):
            out.append(a)
        k += 1
    if MATCH_DISPLAY_FLAG in out and NO_MATCH_DISPLAY_FLAG in out:
        raise SystemExit(f'{MATCH_DISPLAY_FLAG} and {NO_MATCH_DISPLAY_FLAG} cannot be combined: nothing was started')
    if (MATCH_DISPLAY_FLAG not in out and NO_MATCH_DISPLAY_FLAG not in out
            and not any(o.startswith((WEB360_FLAGS[0], '--play360')) for o in out)):
        out.append(MATCH_DISPLAY_AUTO)      # u164-res: on by default (the sender applies the condition)
    # web360 (chat 21): the 360 site's options reach the sender only together with --web360
    alone = [n for n in (o.partition('=')[0] for o in out) if n in WEB360_FLAGS[1:]]
    if alone and WEB360_FLAGS[0] not in seen:
        raise SystemExit(f'{alone[0]} works only together with --web360: nothing was started')
    return out


def sender_args(argv, options):
    """The sender's own `parse_args` on the options it will get, before the instance guard, adb, USB or the
    goggles (t2-w r2 M1): a value the sender refuses (`--fps=33`, `--encoder=x`) stops here, not after the
    deploy, and the checks below read the parsed values the sender uses. None for modes without a picture."""
    if any(f in argv for f in NOT_STREAMING):
        return None
    import contextlib
    import io
    import eyepiece_pc
    err = io.StringIO()
    try:
        with contextlib.redirect_stderr(err):
            return eyepiece_pc.parse_args(['--source', 'desktop', '--quiet'] + options)
    except SystemExit:
        lines = [x for x in err.getvalue().splitlines() if x.strip()]
        say('%s: nothing was started' % (lines[-1] if lines else 'wrong stream option'))
        raise SystemExit(2) from None


LATPROBE_SESSION_ENV = 'GGL_LATPROBE_SESSION'   # set by tools/latprobe/run_goggles.py; the sender writes it to meta.json
LATPROBE_NOT_WITH = ('--selfcheck', '--restore-usb', '--scan-report', '--uninstall', *REPORT_FLAGS)


def latprobe_options(argv, options):
    """`(seconds, run dir)` for `--latprobe N --latprobe-dir DIR`, None without them (contract 14).

    Every wrong value stops here with one line, before the instance guard, adb, USB or the goggles: the probe
    mode is a normal picture session and opens no other path."""
    vals = {}
    for o in options:
        name, _, value = o.partition('=')
        if name in ('--latprobe', '--latprobe-dir'):
            if name in vals:
                raise SystemExit(f'{name} is given twice: nothing was started')
            vals[name] = value
    if not vals:
        return None
    if len(vals) == 1:
        raise SystemExit('--latprobe <seconds> and --latprobe-dir <folder> go together: nothing was started')
    raw = vals['--latprobe']
    try:
        seconds = float(raw)
    except ValueError:
        raise SystemExit(f'--latprobe needs a number of seconds, not {raw!r}: nothing was started') from None
    if not math.isfinite(seconds) or seconds <= 0:
        raise SystemExit(f'--latprobe needs more than 0 seconds, not {raw!r}: nothing was started')
    if seconds > LATPROBE_MAX_S:
        raise SystemExit(f'--latprobe is at most {LATPROBE_MAX_S} seconds (sent.h264 keeps every frame), '
                         f'not {raw!r}: nothing was started')
    run_dir = vals['--latprobe-dir']
    if not run_dir or not os.path.isdir(run_dir):
        raise SystemExit(f'--latprobe-dir {run_dir!r} is not an existing folder: nothing was started')
    clash = [f for f in LATPROBE_NOT_WITH if f in argv]
    if clash:
        raise SystemExit(f'--latprobe is a picture session and does not go with {clash[0]}: nothing was started')
    why = run_dir_unwritable(run_dir)
    if why:
        raise SystemExit(f'--latprobe-dir {run_dir!r} cannot be written ({why}): nothing was started')
    return seconds, run_dir


LATPROBE_MAX_S = 600                      # sent.h264 grows by every AU (about 3.7 MB/s at 30 Mbit/s)
LATPROBE_FILES = ('sends.csv', 'pongs.csv', 'frames.csv', 'sent.h264', 'meta.json')   # the sender's RunDirWriter
WRITE_CHECK = '.ggl_write_check'


def run_dir_unwritable(run_dir):
    """'' when a probe file can be made and removed in `run_dir` and the run files that already exist open for
    writing (a frames.csv held by Excel fails here, not after the goggles were set up); else the reason."""
    import secrets
    try:
        # unique and O_EXCL: a file of the user is never touched. Not tempfile.mkstemp: on Windows it retries
        # an access-denied create up to os.TMP_MAX (2**31 - 1) times when os.access says writable (ACL deny).
        test = os.path.join(run_dir, '%s-%d-%s' % (WRITE_CHECK, os.getpid(), secrets.token_hex(4)))
        fd = os.open(test, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_BINARY', 0), 0o600)
        try:
            os.write(fd, b'ok\n')
        finally:
            try:
                os.close(fd)
            finally:
                try:
                    os.remove(test)
                except OSError as e:     # t2-w r2 m1: the folder is writable; a leftover probe does not stop the run
                    log_only('latency probe: could not remove the write check file %s (%s: %s)'
                             % (test, type(e).__name__, e.strerror or e))
        for name in LATPROBE_FILES:
            path = os.path.join(run_dir, name)
            if os.path.exists(path):
                with open(path, 'ab'):
                    pass
    except OSError as e:
        return '%s: %s' % (type(e).__name__, e.strerror or e)
    return ''


NOT_STREAMING = LATPROBE_NOT_WITH     # modes without a picture session


def monitor_option(argv, options, args=None):
    """An unknown `--monitor` stops here with the monitor list, before the instance guard, adb, USB or the goggles
    (t2-w r1 M1): a typo must not cost the goggles a service-mode cycle. The check is the sender's own
    (`autotune.resolve_monitor` via `eyepiece_pc._autotune_monitor`). No monitor list (autotune missing, other OS,
    DXGI failed): nothing is decided here, the sender keeps its own lookup. `args` = `sender_args(...)`: the
    value checked is the one the sender's argparse took (t2-w r2 M1)."""
    if any(f in argv for f in NOT_STREAMING):
        return                           # no picture session: the report path resolves the monitor itself
    if args is not None:
        text = args.monitor
    else:
        text = ([o.partition('=')[2] for o in options if o.partition('=')[0] == '--monitor'] or [None])[-1]
    if text is None or not str(text).strip():
        return
    try:
        import autotune
        analysis = autotune.analyse()
        if not isinstance(analysis, dict) or not analysis.get('monitors'):
            return                       # same guard as the sender's `_autotune_monitor`
        autotune.resolve_monitor(analysis, text.strip())
    except Exception as e:  # noqa: BLE001 - autotune failing must not stop the picture; the sender decides
        if type(e).__name__ != 'MonitorNotFound':
            return
        say(str(e))                      # autotune's message carries the monitor list
        say('Unknown --monitor %r: nothing was started (see --list-monitors).' % text)
        raise SystemExit(2) from None


def tune_before_goggles(options):
    """`--tune-full` on a stream start: measure here, before service mode, adb or the receiver, and give the
    sender the options without it, so its plan reads the measured result from the cache. Measuring while
    the receiver runs would starve the keep-alive (deadman PROGRESS_S) and repeat on every redeploy round."""
    if '--tune-full' not in options:
        return options
    import eyepiece_pc
    say('Measuring this PC before connecting to the goggles (--tune-full): a marker strip blinks in the '
        'top-left corner for a few seconds per encoder.')
    args = eyepiece_pc.parse_args(['--source', 'desktop', '--quiet'] + options)
    try:
        import autotune
        o = autotune.Options(preset=args.preset, monitor=args.monitor, fps=args.fps or None, encoder=args.encoder,
                             capture=args.capture, **eyepiece_pc.tune_kwargs(autotune, args))
        p = autotune.plan(autotune.analyse(), o, progress=say)
        for line in p.messages:
            log_only(line)
    except Exception as e:  # noqa: BLE001 - the measurement never stops the picture
        say('The measurement did not finish (%s: %s); the fixed order is used.' % (type(e).__name__, str(e)[:160]))
    return [a for a in options if a != '--tune-full']


# #22 (owner 13.12): names people try for an option this launcher never had, with the one to use instead.
# `--display N` is the sender's own name for the monitor (`eyepiece_pc.py`, adapter 0's output); the launcher's
# name is `--monitor <n|name>` (since 1.4.0: it also takes a monitor name and carries the right adapter).
# Without this, `--display 1` was refused as "unknown option", which did not say where to look.
WRONG_NAMES = {'--display': '--monitor <n|name>'}


def wrong_name(unknown):
    """`(name, the option to use instead)` for a name of WRONG_NAMES (in both `--name value` and `--name=value`
    forms), else None."""
    name = unknown.partition('=')[0]
    instead = WRONG_NAMES.get(name)
    return (name, instead) if instead else None


def check_argv(argv):
    """Return the first argument this launcher does not know, or None."""
    bridge = BRIDGE_FLAG in argv
    flags = FLAGS | ((BRIDGE_ONLY_FLAGS | {GOGGLES2_CONSENT_FLAG, INTEGRA_NATIVE_FLAG}) if bridge else set())
    k = 0
    while k < len(argv):
        a = argv[k]
        if a in VALUE_FLAGS:
            k += 2
            continue
        if a.startswith((N3_FW_FLAG + '=', N3_ENCODER_FLAG + '=', N3_ANALOG_PKG_FLAG + '=',  # --n3-firmware / --n3-encoder,
                         N3_ANALOG_WRITES_FLAG + '=')):                   # --analog-package= / --analog-writes=
            k += 1
            continue
        if a not in flags and not stream_name(a) and not (bridge and bridge_name(a)):
            return a
        k += 1
    if bridge and PROBE_FLAG_ARG in argv and ('--restore-usb' in argv or '--selfcheck' in argv):
        return PROBE_FLAG_ARG        # t4-c r2: the probe is never silently ignored next to another command
    return None


def usage():
    return (f'Shramko Goggles Link {__version__}\n'
            '  (no options)              the program window (on Windows; elsewhere the console run)\n'
            '  --cli                     the console version: service mode, receiver install, picture\n'
            '  --tinkerglass             console only: the picture through the PC Display mod of tinkerglass,\n'
            '                            on goggles with firmware 01.00.1600 that run tinkerglass (installed\n'
            '                            from its web app; it stays on the goggles until removed there). No\n'
            '                            service mode, no adb, nothing written to the goggles by this program\n'
            '                            (docs/TINKERGLASS.md)\n'
            '  --goggles <name>         which DJI device to use when several are on USB: the name\n'
            '                            --selfcheck prints, e.g. Goggles3-753XN9N702FSPF\n'
            '  --selfcheck               list the DJI devices on USB, change nothing\n'
            '  --scan-report             read-only SELinux report for a bug report\n'
            '  --experimental-n3-report  DJI Goggles N3 (not supported): a read-only report over an adb\n'
            '                            connection that is already open; writes nothing to the goggles;\n'
            '                            needs version 1.5.0 or later\n'
            '  --experimental-n3-check   DJI Goggles N3 (not supported): says first whether the goggles are in the\n'
            '                            state the read needs and how to get them there, then runs the same\n'
            '                            read-only checks; writes nothing to the goggles\n'
            '  --uninstall               remove the receiver files from the goggles\n'
            '  --restore-usb             undo the USB driver change on this PC\n'
            '  --once                    do not wait for the goggles again after the picture ends\n'
            '  --encoder=, --capture=, --fps=, --frames=   stream options\n'
            '  --x264-threads=<n>        processor encoder only: 1 (default) = one slice per frame;\n'
            '                            more is faster on a weak PC but may break the picture\n'
            '  --no-match-display        keep the monitor mode while streaming; without it a monitor larger\n'
            '                            than 1920x1080 or not 16:9 runs 1920x1080 (the goggles size) while\n'
            '                            streaming and your mode comes back at the end, and a monitor already\n'
            '                            at 1920x1080 sends its picture without resizing (Goggles 3, since 1.6.4)\n'
            '  --match-display           the streamed monitor runs 1920x1080 while streaming, whatever its size\n'
            '  --no-update-check         do not look for a newer version on GitHub\n'
            '  --sim-cap                 while streaming, cap all games at the stream rate (NVIDIA Max\n'
            '                            Frame Rate + the sims\' own settings); your values come back\n'
            '                            at the stop, after a crash at the next start\n'
            '  --pause-analog            goggles with Analog FPV (Permanent): pause it for this power-on so\n'
            '                            the PC screen can start; ANALOG comes back after you switch the\n'
            '                            goggles off and on\n'
            '  --goggles-buttons         experimental: during the picture the receiver on the goggles\n'
            '                            takes their buttons, Back on the goggles stops the picture\n'
            '  --idle-minutes=<m>       dim the picture after it has not changed for m minutes\n'
            '                            (default 10, 0 = never; protects the goggles\' screens)\n'
            '  --experimental-bridge     experimental: DJI Goggles 2 in their More > DJI Virtual Flight\n'
            '                            screen (goggles-bridge path, no head tracking); with it:\n'
            '                            --fps=60|100, --bridge-bitrate-mbps=<n>, --bridge-seconds=<s>\n'
            '  --bridge-probe            with --experimental-bridge: send one identity request, print the\n'
            '                            reply and stop; no picture is sent\n'
            '  --goggles2-consent        with --experimental-bridge: you accept the risk of the experimental\n'
            '                            DJI Goggles 2 path on your own device (the risk box of the window)\n'
            '  --preset latency|fps|quality   automatic tuning goal (default: fps on laptops with two\n'
            '                            graphics chips, latency elsewhere)\n'
            '  --monitor <n|name>        which monitor to show (default: the main one)\n'
            '  --keyframe-interval=<s>   testers: a keyframe every s seconds, 0.5 to 10 (default 1)\n'
            '  --vbv-ms=<ms>             testers: the encoder\'s rate buffer in ms of the bitrate, 10 to 1000\n'
            '                            (default: 2 pictures)\n'
            '  --list-monitors           list the monitors and their graphics chip, then exit\n'
            '                            (no goggles needed, changes nothing)\n'
            '  --tuning-json             print the automatic tuning as JSON, then exit (no goggles needed)\n'
            '  --tune-full               measure every encoder path once (slow; draws a marker strip in\n'
            '                            the top-left corner of the screen)\n'
            '  --latprobe <s> --latprobe-dir <dir>   latency probe: a normal run that records what it\n'
            '                            sends into <dir> and stops after <s> seconds (tools/latprobe)\n'
            '  --play360 <file>          play a 360 video (equirectangular) instead of the screen; the\n'
            '                            view follows the head. Dropping a video on the program does the same\n'
            '  --fov360 <deg>            360 player: field of view, 30 to 110 (default 60)\n'
            '  --predict360-ms <ms>      360 player: head prediction; auto (default), 0 = off, up to 200\n'
            # web360: lane t3-a stage 4
            '  --web360[=deovr|youtube|<address>]   open a 360 video site in Chrome or Edge on the\n'
            '                            streamed monitor; turning your head turns the view (default: deovr)\n'
            '  --web360-fov <deg>        360 site: field of view, 20 to 120 (default 70)\n'
            '  --web360-drag=X,Y         generic mouse drag for a URL, signed gains e.g. 1,-1. Alt+M over the player\n'
            '  --web360-hook=off         DeoVR: use the site\'s own gyroscope setting instead\n'
            '  --web360-display=keep     360 site: never change the monitor mode\n'
            '  --web360-predict-ms=0     360 site: send the raw head pose (no prediction)\n'
            '  --gui                     open the program window (the same as no options on Windows)\n'
            '  --n3-firmware=NUMBER      N3: your N3 firmware (Settings > About, or DJI Assistant 2); the\n'
            '                            experimental N3 modes need it and run only on 01.00.0900 / 01.00.0400\n'
            '  --experimental-n3-adb     N3: open a root command channel over USB on the stock composition\n'
            '                            (it does not change the USB composition); --stop closes it again\n'
            '  --experimental-n3-analog  N3 on 01.00.0900: activate (as --experimental-n3-adb), then the analog\n'
            '                            package\'s Try (--analog-package=FOLDER) over root adb on the USB network\n'
            '                            link; Ctrl+C ends it and puts everything back\n'
            '  --experimental-n3-stream  N3: activate (as --experimental-n3-adb), then put the PC screen on the\n'
            '                            goggles over the stock USB link; Ctrl+C stops it, the goggles go back\n'
            '                            to their stock screen and the root command channel is closed\n'
            '                            optional --n3-encoder=NAME: qsv-zc (Intel), amf-d3d11 (AMD); default NVIDIA\n'
            '  --experimental-n3-sweep   N3: probe the fw 11/13 activation wall (body=d6) by sending a short,\n'
            '                            read-only list of command strings and logging how each is answered\n'
            '  --about, --version, --help\n'
            'Free and open source (AGPL-3.0), not affiliated with DJI, provided as is; you use it at your own risk.\n'
            f'How it works and the full terms: {DETAILS}')


# --- 1.3.1 hooks (contracts commit). Each one is a no-op until the lane that provides the other half is merged:
# lane b `deploy_goggles3.ended_on_goggles` (contract 2), lane d `orchestrator/update_notice.py` (contract 6).
BACK_STOPPED_TEXT = ('You pressed Back on the goggles: the picture has stopped and the goggles go back to their '
                     'own menu; their own screen comes back in about 15 seconds. To show the screen again, '
                     'start Shramko Goggles Link again.')   # contract 4 + lane b2 (G8 H3/H4: 13 s and 15 s)
READY_STOP = 'Put the goggles on. Leave this window open; close it or press Ctrl+C to stop.'   # as 1.3.0
READY_STOP_BUTTONS = ('Put the goggles on. Leave this window open; to stop, press Back on the goggles, close this '
                      'window or press Ctrl+C.')                         # contract 4, only with --goggles-buttons


def _update_notice():
    """Lane d's module (contract 6), or None while it is not part of this build. Never raises."""
    try:
        import update_notice
    except Exception:  # noqa: BLE001
        return None
    return update_notice


def update_check_at_start(argv):
    """Contract 6, hook 1: plain stream start only, right after show_start_notice(); never waits, never raises."""
    un = _update_notice()
    if un is None:
        return
    try:
        un.at_start(__version__, argv, PAGE, say, log_only)
    except Exception as e:  # noqa: BLE001
        log_only('update check: start hook failed: %r' % e)


def remember_device(name):
    """Contract 6, hook 2: the goggles model, where it is known. Never raises."""
    un = _update_notice()
    if un is None or not name:
        return
    try:
        un.remember_device(name)
    except Exception as e:  # noqa: BLE001
        log_only('update check: remember_device failed: %r' % e)


def park_if_deadman_stopping():
    """Review 21 m1: once dead-man fired (deadman.STOPPING, set only when a --web360 step is registered) the
    launcher's thread waits in dead-man's own park_if_stopping for the exit and sends the goggles nothing.
    Without --web360 STOPPING is never set: returns at once. Same lookup as deploy's gate (a missing module or
    helper = no gate, as 1.4.0)."""
    park = getattr(sys.modules.get('deadman'), 'park_if_stopping', None)
    if park is not None:
        park()


def ended_on_goggles(deploy, adb):
    """Contract 2: True only when lane b's read-only check says the bridge ended by a Back press.
    Missing function, error or doubt = False (the 1.3.0 behaviour: wait and redeploy)."""
    check = getattr(deploy, 'ended_on_goggles', None)
    if check is None:
        return False
    try:
        return check(adb) is True
    except Exception as e:  # noqa: BLE001
        log_only('back stop check failed: %r' % e)
        return False


def notice(text):
    """A notices.py text with the version filled in ('' while lane t1-c has not filled it)."""
    return (text or '').replace('{version}', __version__)


def start_notice_text():
    """notices.START with the version and the details link filled in."""
    import notices
    return notice(notices.START).replace('{url}', DETAILS)


def show_start_notice():
    """Every start, before any packet or write to the goggles: print notices.START. Asks nothing.

    Using the program means accepting the terms in the notice (owner requirement R40: no typed
    answer, no pause). The log gets one line with the version and the SHA-256 of the text shown,
    so a run log says which terms were on screen. A consent.json left by an older version in
    %APPDATA%\\ShramkoGogglesLink is neither read nor removed. Returns the SHA-256."""
    import hashlib
    text = start_notice_text()
    digest = hashlib.sha256(text.encode('utf-8')).hexdigest()
    say(text)
    say()
    log_only(f'start notice shown: version {__version__}, text sha256 {digest}')
    return digest


# ---------------------------------------------------------------------------------------------

def windows_release():
    """The Windows version and build the way a tester writes it in a report ("Windows 11 Pro, 23H2, build 22631").
    Registry, read-only, standard library only. ProductName still reads "Windows 10" on many Windows 11 PCs, so the
    build number decides the 10 / 11 name (Windows 11 starts at build 22000)."""
    import winreg
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r'SOFTWARE\Microsoft\Windows NT\CurrentVersion') as key:
        def value(name):
            try:
                return str(winreg.QueryValueEx(key, name)[0]).strip()
            except OSError:                  # this build does not carry the value: the others still do
                return ''
        product, build = value('ProductName') or 'Windows', value('CurrentBuild')
        release = value('DisplayVersion') or value('ReleaseId')
    if build.isdigit() and int(build) >= 22000:
        product = product.replace('Windows 10', 'Windows 11')
    return product + (', %s' % release if release else '') + (', build %s' % build if build else '')


def program_text():
    """The program name and version, as the --version text gives it. One source for --selfcheck and the log."""
    return 'Shramko Goggles Link %s%s' % (__version__, ' (single file)' if getattr(sys, 'frozen', False) else '')


def windows_text():
    """windows_release(), or platform.platform() and the reason when the registry cannot be read. One source for
    --selfcheck and the log, so both name the same Windows."""
    try:
        return windows_release()
    except Exception as e:  # noqa: BLE001 - any registry trouble is one line, never a FAIL
        return '%s (could not be read: %s)' % (platform.platform(), e)


def graphics_text():
    """The graphics adapters by name, or why they could not be read. One source for --selfcheck and the log."""
    try:
        import winpnp
        return '; '.join(winpnp.display_adapters()) or 'none reported'
    except Exception as e:  # noqa: BLE001
        return 'could not be read: %s' % e


def environment_info_lines():
    """The lines of --selfcheck that a tester copies into a report by hand today (issue #57): the program version,
    the Windows version and build, and the graphics adapters by name (a laptop usually reports two). Read-only, PC
    side only, nothing is sent to the goggles and no new dependency. Every line is INFO: a read that fails says so
    in place of the value, and never turns into FAIL or stops the check."""
    lines = ['program: %s' % program_text()]
    if os.name != 'nt':
        # #57 asks for Windows first; elsewhere the standard library still names the system.
        lines.append('system: %s' % platform.platform())
        return lines
    return lines + ['Windows: %s' % windows_text(), 'Graphics: %s' % graphics_text()]


def selfcheck(bridge=False):
    """Print one PASS/FAIL line per prerequisite. Return 0 if all pass else 1. The Goggles 2 / Integra lines
    only with bridge=True (--experimental-bridge): without the flag the lines are those of 1.5.0 without PR #73."""
    ok, unsupported = True, False
    for line in environment_info_lines():    # #57: what a tester had to type by hand; INFO only, `ok` untouched
        print('INFO  %s' % ' '.join(line.split()))
    import eyepiece_pc
    import deploy_goggles3 as deploy
    import goggles_usb
    try:
        ff = eyepiece_pc.find_ffmpeg()
        enc = subprocess.run([ff, '-hide_banner', '-encoders'], capture_output=True, text=True).stdout or ''
        have = [e for e in eyepiece_pc.ENCODERS if e in enc]
        if 'libx264' in have:
            print('PASS  ffmpeg: %s (encoders: %s)' % (ff, ', '.join(have)))
        else:
            ok = False
            print('FAIL  ffmpeg: %s has no software encoder (found: %s)' % (ff, ', '.join(have)))
    except BaseException as e:  # noqa: BLE001
        ok = False
        print('FAIL  ffmpeg: %s' % e)
    try:
        adb = deploy.find_adb()
        r = subprocess.run([adb, 'version'], capture_output=True, text=True, env=deploy.ADB_ENV)
        print('PASS  adb: %s (%s)' % (adb, (r.stdout or '').splitlines()[0].strip()))
    except BaseException as e:  # noqa: BLE001
        ok = False
        print('FAIL  adb: %s' % e)
    try:
        mods = [m for m in deploy.MODS + ['natartos_loader.so', 'eyepiece_bridge', 'inject.sh']
                if not (deploy.DIST / m).is_file()]
        if mods:
            ok = False
            print('FAIL  receiver files missing: %s' % ', '.join(mods))
        else:
            print('PASS  receiver files for the goggles: %s' % deploy.DIST)
    except BaseException as e:  # noqa: BLE001
        ok = False
        print('FAIL  receiver files: %s' % e)
    if os.name == 'nt':
        # review t5a-s6 m3: the same OpenGL check process as --play360 (G7 proves the frozen child path with it);
        # one INFO line, PASS/FAIL unchanged, nothing of USB, adb or the goggles is touched
        try:
            gl = 'OpenGL for the 360 player: %s' % play360_gl_ready()
        except Exception as e:  # noqa: BLE001 - GLUnavailable or anything else: the refusal text, one line
            gl = 'OpenGL for the 360 player: %s' % (str(e).strip() or repr(e))
        print('INFO  %s' % ' '.join(gl.split()))
    if os.name == 'nt':
        import device_profiles
        import winpnp
        verdicts = {'unknown': 'model unknown (identity request only)', 'not_zv902': 'not Goggles 3'}
        refused = []                             # t3-e item 1 (#7): ids of DJI devices of another model
        bridged = []                             # int pr73: ids of Goggles 2 / Integra, only with the flag
        devices = winpnp.dji_devices()           # PnP data only: nothing is opened or sent here
        for d in devices:
            layout = ' '.join(f'MI_{mi:02X}={tag}' for mi, tag in sorted(d['layout'].items())) or '-'
            # 1.7.1 e3t: the one e3t device with the layout Goggles 3 and Integra share is asked by a console run
            asked = device_profiles.asks_model(d, devices)
            model = (device_profiles.lookup(d['code']).name if d['code'] else
                     verdicts['unknown'] if asked else verdicts.get(d['verdict'], d['verdict']))
            print(f"INFO  DJI device {d['bus_name'] or '(no name)'} ({d['instance_id']}) "
                  f"port {d['port'] or '?'}: interfaces {layout} -> {model}")
            # int pr73: with the flag a Goggles 2 / Integra (dispatch 'bridge') is neither refused nor opened here;
            # the bridge lines below speak for it. Without the flag `bridged` stays False: the t3-e lines.
            on_bridge = bridge and device_profiles.dispatch(d['code'], d['verdict'], experimental=True) == 'bridge'
            if on_bridge:
                bridged += [n['id'] for n in d.get('nodes') or ()]
            elif d['verdict'] == 'not_zv902' and not asked:
                refused += [n['id'] for n in d['nodes']]
                name = model if d['code'] else 'DJI device %s' % (d['bus_name'] or '(no name)')
                print(f'FOUND  {name} on USB: this version works with DJI Goggles 3 only; nothing was sent to it')
            if not bridge:
                continue
            try:
                import bridge_goggles2
                for line in bridge_goggles2.selfcheck_lines(d):      # PnP data and files only
                    print(line)
            except Exception as e:  # noqa: BLE001
                print('INFO  Goggles 2 / Integra path: %s' % e)
        if bridge:                               # frozen: one line, bundled goggles-bridge vs its manifest
            try:
                import bridge_goggles2
                line = bridge_goggles2.bundle_line()
            except Exception as e:  # noqa: BLE001
                line = 'FAIL  Goggles 2 / Integra path: %s' % e
            if line:
                print(line)
                ok = ok and not line.startswith('FAIL')
        try:
            nodes = winpnp.list_goggles()
        except device_profiles.TwoGoggles as e:
            print(f'INFO  {e} - choose one with --goggles <name>')
            nodes = []
        m = winpnp.mode(nodes)
        if m == 'absent':
            print(absent_text(os.environ.get('SHRAMKO_GOGGLES')))
        elif any(n['id'] in refused for n in nodes):   # the device the program would take is refused: no PASS
            unsupported = True
        elif any(n['id'] in bridged for n in nodes):   # int pr73: Goggles 2 / Integra, flag on: never opened here
            pass
        else:
            print('PASS  goggles on USB, mode: %s' % m)
            print(winpnp.describe(nodes))
            try:
                assistant = winpnp.dji_assistant_processes()
            except winpnp.AssistantUnknown:          # lead decision A1: unknown is handled as running
                assistant = None
            if assistant is None:
                print('INFO  USB link: not opened, could not check whether DJI Assistant 2 is running')
            elif assistant:                          # it may be updating their firmware: no link is opened
                print('INFO  USB link: not opened, DJI Assistant 2 is running')
            else:
                try:
                    g = goggles_usb.Goggles.open()
                    print('PASS  USB link: %s' % g.driver)
                except goggles_usb.NoDriver as e:
                    print('INFO  USB link: %s - the program sets it up on the first run' % e)
                except BaseException as e:  # noqa: BLE001
                    print('INFO  USB link: %s' % e)
        print('INFO  DJI USB libraries on this PC: %s' % (', '.join(goggles_usb.libusb0_dlls()) or 'none (not needed)'))
    if unsupported:                              # lead decision 5 (t3-00-common): never PASS then
        print('selfcheck: UNSUPPORTED MODEL')
        return 1
    print('selfcheck: %s' % ('PASS' if ok else 'FAIL'))
    return 0 if ok else 1


def absent_text(chosen):
    """Selfcheck line when no goggles are found; names the --goggles choice if one was given."""
    if chosen:
        return (f"INFO  goggles: no device named '{chosen}' is connected "
                '(the DJI device lines above show the names; pass one of them to --goggles)')
    return 'INFO  goggles: not connected right now (connect them and run the program)'


def bind_winusb_elevated(argv):
    """Entry point of the elevated copy: `--bind-winusb <instance id> <model> <result file>`."""
    inst, model, result = argv[0], argv[1], argv[2]
    lines = []
    code = 0
    try:
        import winpnp
        winpnp.bind_winusb(inst, model=model, log=lines.append)
        lines.append('OK')
    except BaseException as e:  # noqa: BLE001
        code = 1
        lines.append('ERROR: %s' % e)
    try:
        with open(result, 'w', encoding='utf-8') as f:
            f.write('\n'.join(lines))
    except OSError:
        pass
    return code


def setup_winusb(instance_id, model, why):
    """Bind Windows' own WinUSB driver to one interface of the goggles (asks for administrator rights)."""
    import tempfile
    import winpnp
    say()
    say('First run on this PC: the goggles need a one-time USB setup in Windows (no DJI software required).')
    say(ELEVATION_WAIT_LINE)
    log_only('driver setup for %s (%s): %s' % (instance_id, model, why))
    result = os.path.join(tempfile.gettempdir(), 'shramko-goggles-driver-%d.txt' % os.getpid())
    try:
        os.remove(result)
    except OSError:
        pass
    args = ['--bind-winusb', instance_id, model, result]
    if winpnp.is_admin():
        code = bind_winusb_elevated(args[1:])
    else:
        # review 3ef20ed0 #2: the Goggles -> PC tab's Stop ends this wait (REACH_DEADLINE 'cancel'; None elsewhere)
        code = winpnp.run_elevated(args, cancel=REACH_DEADLINE.get('cancel'))
        if code == winpnp.ELEVATION_CANCELLED:
            log_only('driver setup: Stop came while Windows asked for permission; nothing more is sent to the '
                     'goggles (a Yes in that prompt still sets up the driver on this PC)')
            raise ServiceModeCancelled(REACH_STOPPED_TEXT)
    text = ''
    try:
        text = open(result, encoding='utf-8').read()
        os.remove(result)
    except OSError:
        pass
    log_only('driver setup: exit=%r\n%s' % (code, text))
    if code == 0 and 'OK' in text:
        say('Driver is set up.')
        time.sleep(2)
        return True
    if isinstance(code, str):
        say(elevation_message(code, 'the driver was not set up'))
    else:
        say('Driver setup did not work: %s' % (text.strip().splitlines() or ['no details'])[-1])
    return False


ELEVATION_WAIT_LINE = ('Windows will now ask "Do you want to allow this app to make changes?" - click Yes. '
                       'The program waits about 2 minutes for your answer.')


def elevation_message(code, what):
    """One line for a run_elevated() result that is not an exit code; `what` says what did not happen."""
    import winpnp
    if code == winpnp.ELEVATION_DECLINED:
        return 'The Windows confirmation was declined (No), so %s.' % what
    if code == winpnp.ELEVATION_NO_ANSWER:
        return ('The Windows confirmation got no answer in time and closed by itself, so %s. '
                'Run the program again and click Yes.' % what)
    if code == winpnp.ELEVATION_UNFINISHED:
        return 'The step with administrator rights did not finish in time, so %s.' % what
    return 'Windows could not start the step with administrator rights, so %s.' % what


def restore_usb():
    """Undo setup_winusb: give the goggles' control interface back to Windows' normal driver choice.

    Needed only when DJI Assistant 2 is installed AFTER this program set up WinUSB and then does not
    see the goggles: with the node removed, Windows picks DJI's own driver on the next scan.
    """
    import winpnp
    goggles = winpnp.list_goggles()
    nodes = [n for n in goggles if n['mi'] in (3, 4, 5, 6, 7) and (n['service'] or '').upper() == 'WINUSB']
    if not nodes:
        say(restore_nothing_text(goggles))
        return 0
    for n in nodes:
        say(restore_found_line(n))
    if not winpnp.is_admin():
        say(ELEVATION_WAIT_LINE)
        code = winpnp.run_elevated(['--restore-usb'])
        if not isinstance(code, str):
            # The elevated copy runs hidden and logs to its own file: read the drivers again (read only) so
            # this window says what each found instance has now. The exit code below stays the elevated one.
            try:
                after = winpnp.list_goggles()
            except Exception as e:  # noqa: BLE001
                log_only('restore-usb: reading the drivers after the elevated step failed: %s' % e)
            else:
                for line in restore_after_lines(nodes, after):
                    say(line)
        if code == 0:
            say('Done. DJI Assistant 2 can use the goggles again.')
        elif isinstance(code, str):
            say(elevation_message(code, 'nothing was changed'))
        else:
            say('Not changed: the step failed (exit code %s).' % code)
        return 0 if code == 0 else 1
    for n in nodes:
        r = subprocess.run(['pnputil', '/remove-device', n['id']], capture_output=True)
        say(restore_removed_line(n, r.returncode))
    time.sleep(1.5)
    subprocess.run(['pnputil', '/scan-devices'], capture_output=True)
    time.sleep(4)
    after = winpnp.list_goggles()
    left = [n for n in after if n['mi'] == 4 and (n['service'] or '').upper() == 'WINUSB']
    for line in restore_after_lines(nodes, after):
        say(line)
    return 1 if left else 0


RESTORE_HOW = 'found by the goggles\' USB id VID_2CA3&PID_0020, its interface number and the WinUSB driver'


def _iface_name(n):
    return 'parent' if n['mi'] is None else 'MI_%02X' % n['mi']


def restore_found_line(n):
    """--restore-usb: which device instance it is about to give back to Windows, and how it found it."""
    return 'Found to restore: %s (interface %s on WinUSB; %s).' % (n['id'], _iface_name(n), RESTORE_HOW)


def restore_removed_line(n, code):
    """--restore-usb: the result of `pnputil /remove-device` for one instance."""
    if code == 0:
        return 'Removed from WinUSB: %s (interface %s).' % (n['id'], _iface_name(n))
    return 'Could not remove %s (interface %s): pnputil exit code %s.' % (n['id'], _iface_name(n), code)


def restore_after_lines(nodes, after):
    """--restore-usb: after the rescan, the driver each removed instance has now (read from `after`)."""
    now = {m['id'].upper(): m for m in after}
    out = []
    for n in nodes:
        m = now.get(n['id'].upper())
        if m is None:
            out.append('After the rescan %s is not listed. Reconnect the goggles and run this again to check.' % n['id'])
        elif (m['service'] or '').upper() == 'WINUSB':
            out.append('Still on WinUSB after the rescan: %s.' % n['id'])
        else:
            out.append('Restored: %s is no longer on WinUSB (driver now: %s).' % (n['id'], m['service'] or 'none'))
    return out


def restore_nothing_text(goggles):
    """--restore-usb found nothing to restore: say whether no goggles were found, or which drivers their interfaces have."""
    if not goggles:
        return ('Nothing to restore: no DJI goggles (USB id VID_2CA3&PID_0020) were found on USB.\n'
                'Switch the goggles off and on, connect them and run this again.')
    head = next((n['id'] for n in goggles if n['mi'] is None), goggles[0]['id'])
    seen = ', '.join('%s = %s' % (_iface_name(n), n['service'] or 'no driver') for n in goggles if n['mi'] is not None)
    if not any(n['mi'] in (3, 4, 5, 6, 7) for n in goggles):
        return ('Nothing to restore: the goggles %s are not in their normal mode (interfaces: %s).\n'
                'Switch the goggles off and on, connect them and run this again.' % (head, seen or 'none listed'))
    return ('Nothing to restore: none of the interfaces MI_03 to MI_07 of the goggles %s is on WinUSB,\n'
            'so there is no driver change of this program to undo (interfaces: %s).' % (head, seen))


class Fatal(Exception):
    """A problem the person has to act on; the message says what to do."""


class AssistantOpen(Fatal):
    """DJI Assistant 2 runs: this program does not touch the goggles. The message says what to do. `programs`: the
    file names (never folders) of the programs seen, shown under the message (lead decision A5)."""

    def __init__(self, text, programs=()):
        super().__init__(text)
        self.programs = tuple(programs)


class AssistantUnchecked(AssistantOpen):
    """Lead decision A1: the process list could not be read (winpnp.AssistantUnknown), so it is handled as if DJI
    Assistant 2 ran: nothing is sent, nothing is ended. The window shows ASSISTANT_OPEN_TEXT (no i18n key here)."""


ASSISTANT_UNKNOWN_TEXT = 'Could not check whether DJI Assistant 2 is running. Close it if it is open, then start again.'
ASSISTANT_OPEN_RC = 4       # DJI Assistant 2 is open (nothing wrong with this program or the goggles)
# the window shows the same words (gui/texts.py; tests/test_assistant_safety.py compares them)
ASSISTANT_OPEN_TEXT = ('DJI Assistant 2 is open, so this program does not touch the goggles.\n'
                       '  If it is updating firmware, let the update finish first: cutting it off can leave the '
                       'goggles unusable.\n'
                       '  Then close DJI Assistant 2 and start again.')
ASSISTANT_PROGRAMS_LINE = '  Running now: %s'     # lead decision A5: file names only, never a folder


def assistant_refusal(e):
    """An AssistantOpen as the console shows it: its message, then the file names of the programs seen."""
    names = getattr(e, 'programs', ())
    return '%s\n%s' % (e, ASSISTANT_PROGRAMS_LINE % ', '.join(names)) if names else str(e)


ASSISTANT_CLOSE_QUESTION = ('\nDJI Assistant 2 is open. It keeps the goggles to itself.\n'
                            '  If it is updating firmware right now, answer N and wait until it has finished:\n'
                            '  cutting an update off can leave the goggles unusable.\n'
                            'Close DJI Assistant 2 now? [y/N] ')
ASSISTANT_END_QUESTION = ('\nDJI Assistant 2 has no window left, but a program of it is still running.\n'
                          'End it? Answer y only if no firmware update was running. [y/N] ')
ASSISTANT_STAYS_TEXT = ('DJI Assistant 2 is still running and was not forced to close, so this program does not touch '
                        'the goggles.\n'
                        '  Look at its window (it may be asking something, or updating), close it yourself and start '
                        'again.')
# console only (the window has its own "End it" dialog): no window is left, so ASSISTANT_STAYS_TEXT would be untrue
ASSISTANT_LEFT_TEXT = ('DJI Assistant 2 has no window left, but a program of it is still running, so this program '
                       'does not touch the goggles.\n'
                       '  Nothing was ended. Start again when it has stopped, or after a restart of the PC.')
ASSISTANT_NOT_ENDED_TEXT = ('DJI Assistant 2 has no window left, and a program of it is still running: Windows did not '
                            'let this program end it, so this program does not touch the goggles.\n'
                            '  Restart the PC and start again.')


def console_person():
    """The yes/no question for a person at this console, or None when nobody can answer it: stdin is not a console,
    or what this program prints goes into a file (the analog launchers run `... > goggles_link.txt`)."""
    if not (_stdin_is_console() and _stdout_is_shown()):
        return None

    def ask(question):
        try:
            answer = input(question)
        except EOFError:
            return False
        log_only('answer: %r' % answer)
        return answer.strip().lower() in ('y', 'yes')
    return ask


def _stdout_is_shown():
    if CONSOLE['state'] == 'allocated':
        return CONSOLE['stdout']
    if os.name != 'nt':
        return False
    try:
        import ctypes
        k = ctypes.windll.kernel32
        mode = ctypes.c_uint32()
        return bool(k.GetConsoleMode(k.GetStdHandle(-11), ctypes.byref(mode)))
    except Exception:  # noqa: BLE001
        return False


def assistant_gate(ask=None):
    """DJI Assistant 2 and this program never work with the goggles at the same time: Assistant may be updating their
    firmware. Returns when no program of Assistant runs. `ask(question) -> bool` (console_person) lets the person
    close it; without their yes nothing is closed, and a window of Assistant is never forced. Else AssistantOpen.
    A process list that cannot be read (winpnp.AssistantUnknown) is AssistantUnchecked: handled as if it ran."""
    import winpnp
    try:
        procs = winpnp.dji_assistant_processes()
        if not procs:
            return
        log_only('DJI Assistant 2 is running: %s' % ', '.join(p[1] for p in procs))
        if ask is None or not ask(ASSISTANT_CLOSE_QUESTION):
            raise AssistantOpen(ASSISTANT_OPEN_TEXT, winpnp.program_names(procs))
        state = winpnp.close_dji_assistant()
        stays = ASSISTANT_STAYS_TEXT             # a window, or Assistant's own program, is left: nothing was forced
        if state == 'background':
            if ask(ASSISTANT_END_QUESTION):
                state = winpnp.close_dji_assistant(end_background=True)
                if state == 'background':        # the second yes, but it is still there (an elevated DJIService)
                    stays = ASSISTANT_NOT_ENDED_TEXT
            else:
                stays = ASSISTANT_LEFT_TEXT      # No to "End it?": nothing was ended, no window to look at
        elif state == 'kept':                    # lead decision A2: not DJIService alone: never offered, never ended
            stays = ASSISTANT_LEFT_TEXT
    except winpnp.AssistantUnknown:
        log_only('DJI Assistant 2: the process list could not be read; nothing reaches the goggles, nothing is ended')
        raise AssistantUnchecked(ASSISTANT_UNKNOWN_TEXT) from None
    log_only('DJI Assistant 2 after the person asked to close it: %s' % state)
    if state != 'closed':
        raise AssistantOpen(stays)
    say('DJI Assistant 2 is closed.')


HINT_AFTER_S = 12          # no goggles for this long: say what the PC sees and what to do
REMIND_EVERY_S = 60        # then one line every minute, so the window never looks dead
SILENT_HINT_S = 25         # on USB but not answering for this long: most likely switched off, charging

POWER_ON = 'press the power button once, then press it again and hold for 2 seconds'


def _ago(seconds):
    return '%d min' % (seconds // 60) if seconds >= 60 else '%d s' % seconds


# B-075 (1.8.4): the goggles on USB, but Windows never builds the interface this program talks to (MI_04). Seen live:
# "parent driver=(none) problem=1" and no MI_xx at all, so the old wait (pull the cable, plug it in) went on every
# 3 s for ever. Lead's decision (review of 595c72f0): a first driver setup can take longer than 90 s, so at
# NO_DRIVER_ADVICE_S the advice (NO_DRIVER_TEXT) comes and the wait goes on; the interface may still appear and the
# step then goes on by itself. Only NO_DRIVER_LIMIT_S without MI_04 ends it, with NO_DRIVER_FATAL_TEXT. Between them
# one line per NO_DRIVER_REMIND_S; the window's step keeps its own words (gui/stream.py 'no_driver').
NO_DRIVER_ADVICE_S = 90
NO_DRIVER_LIMIT_S = 300
NO_DRIVER_REMIND_S = 60
NO_DRIVER_WAIT_TEXT = ('Windows shows the goggles on USB, but has not set up a driver for them yet.\n'
                       '  The first driver setup on a PC can take a few minutes. This window waits and continues by '
                       'itself.')
NO_DRIVER_TEXT = ("Windows shows the goggles on USB, but has still not set up their USB connection.\n"
                  '  Plug the cable into another USB port on the PC itself (not a hub or the front panel),\n'
                  '  then switch the goggles off and on again. If that does not help, restart the PC.\n'
                  '  This window keeps watching and continues by itself once Windows has set them up.')
NO_INTERFACE_TEXT = ('Windows shows the goggles on USB, but without the interface this program talks to.\n'
                     '  Pull the USB-C cable out, wait 5 seconds and plug it in again.\n'
                     '  This window continues by itself.')
NO_DRIVER_STILL_TEXT = "Still waiting for Windows to set up the goggles' USB connection (%s)."
NO_DRIVER_FATAL_TEXT = ("Windows did not set up the goggles' USB connection within %s.\n"
                        '  Plug the cable into another USB port on the PC itself (not a hub or the front panel),\n'
                        '  switch the goggles off and on again, and run this program again.\n'
                        '  If that does not help, restart the PC and run this program again.')


def parent_without_driver(nodes):
    """B-075: Windows lists only the goggles' own USB node (no MI_xx interface below it), and that one has no driver
    or a problem code ("parent driver=(none) problem=1" in winpnp.describe)."""
    nodes = list(nodes or ())
    return bool(nodes) and all(n.get('mi') is None for n in nodes) \
        and any(not n.get('service') or n.get('problem') for n in nodes)


class AbsentWait:
    """The goggles are not on USB. Keep the person informed instead of showing one line forever.

    Found out the hard way (2026-11-29): goggles that sleep, that are switched off, or that were
    switched on before the cable went in are completely silent on USB - Windows shows nothing at
    all, so the only thing a program can do is say so and say what to do.
    """

    def __init__(self, winpnp, first=True):
        self.winpnp = winpnp
        self.t0 = time.monotonic()
        self.hinted = False
        self.last_line = self.t0
        self.last_scan = 0.0
        self.baseline = {}
        self.told = {}
        try:
            self.baseline = winpnp.usb_devices()
        except Exception as e:  # noqa: BLE001
            log_only('USB list failed: %r' % e)
        say('Waiting for the goggles: switch DJI Goggles 3 on and connect them to this PC '
            'with the USB-C cable...' if first else
            'Waiting for the goggles to appear on USB again...')
        log_only('USB devices at this moment: %s'
                 % ('; '.join(winpnp.usb_label(n) for n in self.baseline.values()) or 'none'))

    def _new_devices(self, nodes):
        """Say once about every USB device that appeared while waiting and is not the goggles."""
        devs = self.winpnp.usb_devices(nodes)
        for key in [k for k in self.told if k not in devs]:
            del self.told[key]                      # unplugged: a new attempt is reported again
        for key, n in devs.items():
            if key in self.baseline or key in self.told:
                continue
            self.told[key] = n
            if self.winpnp.usb_failed(n):
                say('Windows noticed a device on a USB port just now but could not identify it ("%s").\n'
                    '  That is what a charge-only or damaged cable, a loose plug or a weak port looks like.\n'
                    '  Use the USB-C cable from the goggles\' box and a port on the PC itself.' % n['name'])
            elif n['vid'] == 0x2CA3:
                say('A DJI device appeared on USB, but it is not the goggles: %s.\n'
                    '  This program works with DJI Goggles 3.' % self.winpnp.usb_label(n))
            else:
                say('A USB device appeared, but it is not the goggles: %s.' % self.winpnp.usb_label(n))
        for key in [k for k in self.baseline if k not in devs]:
            del self.baseline[key]                  # was there at the start, gone now: report if it returns

    def _sees(self, nodes):
        """Lines describing what this PC sees on USB right now."""
        w = self.winpnp
        devs = w.usb_devices(nodes)
        lines = []
        dji = w.other_dji(nodes)
        if dji:
            lines.append('a DJI device that is not the goggles: %s' % ', '.join(w.usb_label(n) for n in dji))
        else:
            lines.append('no DJI device on any USB port')
        failed = [n for n in devs.values() if w.usb_failed(n)]
        if failed:
            lines.append('%d USB device(s) that Windows could not identify - a cable or port problem'
                         % len(failed))
        try:
            known = w.known_goggles()
        except Exception:  # noqa: BLE001
            known = []
        if known:
            lines.append('%s worked on this PC before, so the drivers are fine' % ' and '.join(known))
        else:
            lines.append('this PC has never seen DJI goggles on USB yet')
        return lines

    def tick(self):
        now = time.monotonic()
        if now - self.last_scan < 2.0:
            return
        self.last_scan = now
        try:
            nodes = self.winpnp.usb_nodes()
            self._new_devices(nodes)
            waited = now - self.t0
            if not self.hinted and waited >= HINT_AFTER_S:
                self.hinted = True
                self.last_line = now
                say()
                say('No goggles on USB after %d seconds. This PC sees right now:' % waited)
                for line in self._sees(nodes):
                    say('  - ' + line)
                say('What to do - leave the cable connected and put the goggles on:')
                say('  1. Their screen stays dark: they are switched off (goggles that nobody wears fall asleep\n'
                    '     and switch off after 10 minutes). Switch them on:\n'
                    '     %s.' % POWER_ON)
                say('  2. Their screen is lit, but this window still waits: switch the goggles off and on again\n'
                    '     with the cable connected. Goggles that were switched on before the cable went in keep\n'
                    '     their USB port in "phone" mode, and a PC does not see them at all.')
                say('  3. Still nothing: the cable or the port. Use the USB-C cable from the goggles\' box (a\n'
                    '     charge-only cable gives power and nothing else) and a port on the PC itself, not a hub.')
                say('This window keeps waiting and goes on by itself as soon as the goggles appear.')
                say()
            elif self.hinted and now - self.last_line >= REMIND_EVERY_S:
                self.last_line = now
                say('Still waiting for the goggles (%s). This PC sees %s.' % (_ago(waited), self._sees(nodes)[0]))
        except Exception as e:  # noqa: BLE001 - explaining must never stop the waiting
            log_only('wait hint failed: %r' % e)


# U5 (lead 26): the experimental path needs this screen on the goggles; said with the refusal, not only after a start.
VIRTUAL_FLIGHT_LINE = 'Before that, on the goggles open More > DJI Virtual Flight and keep that screen.'


def bridge_run_of(argv):
    """True when this run goes the Goggles 2 / Integra bridge path first. `argv` is the list main() received: the
    program window passes its options there (gui/stream.py), never in sys.argv, so sys.argv is not read here."""
    return BRIDGE_FLAG in argv and os.name == 'nt' and '--scan-report' not in argv and '--uninstall' not in argv


def bridge_way_lines(bridge_run=False):
    """The shared tail of both bridge refusals: the experimental path, its risk, the Virtual Flight screen."""
    import device_profiles
    if bridge_run:      # the run already carries the flag: pressing the button again changes nothing
        # review 3 m1: no cause stated as fact (after a hand-over Windows did list the layout)
        return ('  The goggles did not show up as Goggles 2 / Integra on USB this time:\n'
                '  unplug them, plug them in again and start again.\n'
                f'  {VIRTUAL_FLIGHT_LINE}')
    return ('  For Goggles 2 and Goggles Integra there is an experimental path (no service mode, at your own risk;\n'
            '  it reads the model first and goes on only with a Goggles 2 / Integra): in the program window the\n'
            f'  "Start Goggles 2 / Integra" button on the Goggles screen; in the console, run again with '
            f'{device_profiles.BRIDGE_FLAG}.\n'
            f'  {VIRTUAL_FLIGHT_LINE}')


def refuse_service_mode(info, bridge_run=False):
    """Fatal unless the device that answered is one service mode is allowed on (device-safety rule 2).
    `bridge_run`: bridge_run_of() of the argv main() received (review 3 M1: the window's flag is in its options)."""
    import device_profiles
    if not (info.get('refused') or info.get('handshake_ok')):
        return                  # silent: nothing identified yet, nothing was sent beyond identification
    prof = device_profiles.lookup(info.get('device_id'))
    if prof.code in device_profiles.bridge_codes() and (info.get('refused') or not prof.service_mode_allowed):
        # 1.7.1: Goggles 2 / Integra are not "unsupported": service mode is never used on them, the way in is the bridge path
        raise Fatal(f'{prof.name} found on USB. This program did not use service mode on it and changed nothing on the device.\n'
                    f'{bridge_way_lines(bridge_run)}\n'
                    f'  Progress: {device_profiles.ROADMAP}')     # review 3 m2: the path is said once, above
    if info.get('refused') or not prof.service_mode_allowed:
        raise Fatal(f'{prof.name} found on USB. It is not supported yet, so this program left it as it is:\n'
                    f'  no service mode, nothing changed on the device. {device_profiles.SUPPORTED_TEXT}\n'
                    f'  {prof.why}' + n3_beta_tail(prof.code))


# 1.7.1 field finding: said with the refusal of the e3t device whose model could not be read (no driver, no answer).
E3T_CHARGING_LINE = ('  DJI Goggles 3 that were switched on by charging can show on USB like this. If these are Goggles 3,\n'
                     '  switch them on with the power button and run this program again.')


def not_goggles3_text(bus_name, code, bridge_run=False, unread=None):
    """The refusal for a DJI device known from PnP data as another model (nothing sent, no driver change).
    `bridge_run`: bridge_run_of() of the argv main() received, as for refuse_service_mode.
    `unread` (1.7.1, code None only), the e3t device of device_profiles.asks_model: 'no driver' (nothing sent),
    'no answer' (only the identity request was sent; its model could not be read; both with E3T_CHARGING_LINE), or
    'no handshake' (it answered ZV902, the Goggles 3 handshake was sent and brought no usable answer)."""
    if unread and code is None:
        name = 'The DJI device %s' % (bus_name or '2CA3:0020')
        if unread == 'no handshake':          # review e3t M1: the handshake went out too, say so
            return (f'{name} found on USB: it answered the identity request as a DJI Goggles 3 (ZV902).\n'
                    '  The Goggles 3 handshake was sent next and brought no usable answer, so this program stopped\n'
                    '  here: nothing else was sent to them and their USB driver was not changed.\n'
                    f'  Switch the goggles on ({POWER_ON}),\n'
                    '  wait for their normal view and run this program again.')
        sent = ('Only the identity request was sent to them (no usable answer)' if unread == 'no answer' else
                'Nothing was sent to them')
        # review e3t m1: the first line no longer says "identified as Goggles 2 / Integra"; with the flag no "did not
        # show up as Goggles 2 / Integra" either (bridge_way_lines(True))
        way = (f'  If these are Goggles 2 / Integra: unplug them, plug them in again and start again.\n'
               f'  {VIRTUAL_FLIGHT_LINE}' if bridge_run else bridge_way_lines(False))
        return (f'{name} found on USB: its USB name and layout do not say whether it is a Goggles 3 or a Goggles Integra.\n'
                '  Its model could not be read, and the normal path of this program is for DJI Goggles 3 only,\n'
                '  so it leaves these goggles as they are.\n'
                f'  {sent} and their USB driver was not changed.\n'
                f'{way}\n{E3T_CHARGING_LINE}')
    import device_profiles
    prof = device_profiles.lookup(code)
    name = prof.name if code else 'The DJI device %s' % (bus_name or '2CA3:0020')
    # train GUI B0: a device dispatch() would send to the bridge path with the flag hears of that path; still
    # nothing is sent. Known by name (zv900 / zv901), or code None: callers pass None only for the 'not_zv902'
    # verdict, i.e. the Goggles 2 / Integra USB layout with no model in the name (the real Integra shows as
    # e3t-<serial>). N3 and other named models keep the 1.4.0 text.
    if code in device_profiles.bridge_codes() or code is None:
        how = (f'identified as a {name} by its USB name' if code else
               'identified as a DJI Goggles 2 / Goggles Integra by its USB layout (its USB name does not say which)')
        return (f'{name} found on USB: {how}.\n'
                '  The normal path of this program is for DJI Goggles 3 only, so it leaves these goggles as they are.\n'
                '  Nothing was sent to them and their USB driver was not changed.\n'
                f'{bridge_way_lines(bridge_run)}\n'
                '  If a Goggles 3 is connected too, run again with --goggles <its name> (see --selfcheck).')
    return (f'{name} found on USB. It is not a DJI Goggles 3, so this program leaves it as it is.\n'
            f'  {device_profiles.SUPPORTED_TEXT} Nothing was sent to it and its USB driver was not changed.\n'
            '  If a Goggles 3 is connected too, run again with --goggles <its name> (see --selfcheck).'
            + n3_beta_tail(code))


# B-020 (1.8.4): the N3 refusal of a normal start keeps its 1.4.0 text (tests/test_n3_report.py) and gets this one line:
# the N3 beta of this same release and how to turn it on, in the words of its flag help (help_text(): N3_STREAM_FLAG,
# --n3-firmware) and of the window's experimental N3 picture card (README "DJI Goggles N3 is experimental").
N3_CODE = 'zv300'
N3_BETA_LINE = ('  N3 beta (experimental, off by default): put the PC screen on the goggles over the stock USB link with\n'
                '  %s --n3-firmware=NUMBER (01.00.0900 / 01.00.0400 only), or with the experimental N3 picture card\n'
                '  on the Goggles screen of the window.' % N3_STREAM_FLAG)


def n3_beta_tail(code):
    """'\\n' + N3_BETA_LINE for an N3 (device code zv300), else ''."""
    return '\n' + N3_BETA_LINE if code == N3_CODE else ''


def logged_refusal(text):
    """`text` after writing it to the run log (u161-ux S1: a window session ends on the Fatal without a say(), so the
    refusal was only in the window; the console says it again as "Problem: ...")."""
    log_only('Refused: ' + text)
    return text


# F5 (lead 37): seven reports from four PCs, all with "MI_02 driver=WINUSB problem=0": Windows did attach the goggles.
# gui/texts.py has the same sentence for the window's languages (a test compares them).
ADB_NOT_SEEN_TEXT = ('Windows sees the goggles, but adb on this PC does not reach them.\n'
                     '  Close phone-mirroring and remote-control programs (many of them bring their own adb), unplug the '
                     'USB cable,\n  plug it in again and run this program again.')
# C3 (1.6.9): adb lists the goggles, every row offline, and no adb but this program's own runs (A-20261211-0009:
# only "(ours)" ran, the old sentence blamed phone-mirroring programs). gui/texts.py has it for the window too.
ADB_OFFLINE_STEPS = ('  Switch the goggles off and on, plug the cable into a USB port on the PC itself (not a hub or '
                     'the front panel),\n  then try again.')
ADB_OFFLINE_TEXT = 'Windows sees the goggles, but adb on this PC lists them as offline.\n' + ADB_OFFLINE_STEPS
# I2 (1.7.0): adb lists nothing at all and only this program's adb runs (A-20261210-0007): there is no other adb to
# close, so the same steps as for offline rows (lane 3 gives gui/texts.py the same sentence for the window).
ADB_NOT_LISTED_TEXT = 'Windows sees the goggles, but adb on this PC does not list them.\n' + ADB_OFFLINE_STEPS
ADB_LOOK_S = 5              # the one adb query of adb_evidence() never waits longer


def adb_evidence(adb, winpnp, nodes, listed_rows=None):
    """F5: facts for the run log when adb does not list goggles that Windows sees. Read-only: adb's own device list
    (no shell on any device), this PC's processes, the registry. Nothing is sent to the goggles. Never raises.
    `listed_rows` (I2, 1.7.0): adb's list as find_goggles() has just read it [(serial, state, product)]; then adb is
    not asked again."""
    def listed():
        if listed_rows is not None:
            return ['%s\t%s' % (s, ' '.join(x for x in (st, p and 'product:' + p) if x)) for s, st, p in listed_rows]
        r = adb._run(['devices', '-l'], timeout=ADB_LOOK_S, targeted=False)
        import deploy_goggles3
        rows = [deploy_goggles3.parse_device_row(ln) or (ln.strip(), '', '')
                for ln in (r.stdout or '').splitlines()[1:] if ln.strip()]
        # a tab after the serial: the report's sanitiser hides serials in that form (feedback._ADB_LINE)
        return ['%s\t%s' % (s, ' '.join(x for x in (st, d) if x)) for s, st, d in rows] + (r.stderr or '').split('\n')

    def running():
        return ['%s%s' % (path or '(path not readable)', ' (ours)' if path.lower() == str(adb.adb).lower() else '')
                for path in (winpnp._process_path(pid) for pid, name in winpnp._processes() if name.lower() == 'adb.exe')]

    def interface_ids():
        out = []
        for n in nodes:
            if n['mi'] == 2:
                ids = winpnp.interface_guids(n['id'])
                has = winpnp.ADB_GUID.lower() in [g.lower() for g in ids]
                out.append("%s (adb's own id: %s)" % (', '.join(ids) or 'none', 'yes' if has else 'NO'))
        return out

    for what, read in (('adb devices -l', listed), ('adb.exe running', running), ('interface ids of MI_02', interface_ids)):
        try:
            lines = [ln for ln in read() if ln.strip()] or ['(nothing)']
        except Exception as e:  # noqa: BLE001 - evidence only, the message must still come out
            lines = ['could not be read: %r' % e]
        log_only('%s:\n%s' % (what, '\n'.join('  ' + ln for ln in lines[:12])))
    met = getattr(adb, 'foreign_server', None)          # B-081
    if met:
        log_only('adb met another adb server during this run: %s' % met)


def other_adb_running(adb, winpnp):
    """C3: True when an adb program other than this program's own runs on this PC (phone-mirroring tools bring their
    own adb server; a path that cannot be read counts as another), False when only ours or none runs, None when the
    process list cannot be read. Read-only, this PC only: nothing is sent to the goggles. Never raises."""
    import shutil
    try:
        ours = os.path.normcase(shutil.which(str(adb.adb)) or str(adb.adb)).lower()
        for pid, name in winpnp._processes():
            if name.lower().endswith('adb.exe'):
                path = winpnp._process_path(pid)
                if not path or not own_adb_path(os.path.normcase(path).lower(), ours):
                    return True
        return False
    except Exception as e:  # noqa: BLE001 - not knowing keeps the old sentence
        log_only('the adb programs on this PC could not be listed: %r' % e)
        return None


def own_adb_path(path, ours):
    """B-081 (review of 595c72f0 #5): True for our adb (`ours`), an adb inside this program's own unpack folder
    (sys._MEIPASS of the one-file build) or inside our work folder %LOCALAPPDATA%\\ShramkoGogglesLink. Both paths
    lower-case. Such an adb is not a mirroring program's, so it never brings ADB_NOT_SEEN_TEXT. Review round 2 (R2-4):
    never a sibling %TEMP%\\_MEI<digits> folder: every PyInstaller one-file program unpacks there, a mirroring tool too."""
    import ntpath
    if path == ours:
        return True
    roots = [getattr(sys, '_MEIPASS', None), ntpath.join(os.environ['LOCALAPPDATA'], 'ShramkoGogglesLink')
             if os.environ.get('LOCALAPPDATA') else None]
    return any(path.startswith(os.path.normcase(r).lower().rstrip('\\/') + '\\') for r in roots if r)


def note_other_adb(adb, winpnp):
    """B-081: remember on `adb` that another program's adb ran at some point of this wait. Called before each restart
    of the adb server in reach_service_mode(): our client kills a foreign server, so the verdict alone misses it."""
    if other_adb_running(adb, winpnp) and not getattr(adb, 'other_adb_seen', False):
        try:
            adb.other_adb_seen = True
            log_only('another adb program runs on this PC (seen during the wait)')
        except Exception:  # noqa: BLE001 - a fake or frozen object: the verdict reads the process list as before
            pass


def foreign_adb_met(adb):
    """B-081: True when this run met another program's adb: seen running during the wait (note_other_adb) or adb's
    "adb server version (N) doesn't match this client (M)" line (deploy_goggles3.Adb.foreign_server)."""
    return bool(getattr(adb, 'other_adb_seen', False) or getattr(adb, 'foreign_server', None))


def adb_wait_text(adb, winpnp, nodes=None):
    """Why service mode did not come up after the wait: what was looked for and what was seen."""
    seen = getattr(adb, 'seen', None) or {}
    want = os.environ.get('SHRAMKO_GOGGLES')
    rows = seen.get('adb') or []
    g3 = [s for s, st, p in rows if p == 'e3t_zv902']
    every_offline = bool(rows) and all(st == 'offline' for _s, st, _p in rows)
    # I2 (1.7.0): a run with the goggles named gets these sentences too (it got the generic block below), unless adb
    # reached a device: then the generic block names what answered (a named Integra or Goggles 2 in adb mode keeps it)
    if not g3 and (not want or not any(st == 'device' for _s, st, _p in rows)) and any(
            n['mi'] == 2 and (n['service'] or '').upper() == 'WINUSB' and not n['problem'] for n in nodes or ()):
        # C3: every row offline, I2: no row at all; with no adb program but ours: the goggles' own link is stuck,
        # not a rival adb
        # B-081: an adb of another program met during the run (killed by our client since) is one too
        stuck = (every_offline or not rows) and not foreign_adb_met(adb) and other_adb_running(adb, winpnp) is False
        head = ADB_NOT_SEEN_TEXT if not stuck else ADB_OFFLINE_TEXT if rows else ADB_NOT_LISTED_TEXT
        return '%s%s\n  Over adb: %s' % (head, '\n  Looked for: %s' % want if want else '', ', '.join(
            '%s (product %s)' % (st, p or 'unknown') for _s, st, p in rows) or 'nothing')
    offline = every_offline and not foreign_adb_met(adb) and other_adb_running(adb, winpnp) is False
    if not want and not g3:
        return ('The goggles are in service mode but Windows did not attach them.\n'
                '  Unplug the USB cable, plug it in again and run this program again.')
    bus = seen.get('bus')
    if bus is None:
        try:
            bus = [(d['bus_name'] or d['instance_id'], winpnp.mode(d['nodes'])) for d in winpnp.dji_devices()]
        except Exception as e:  # noqa: BLE001 - the message must still come out
            log_only('listing the bus for the message failed: %r' % e)
            bus = []
    lines = ['The goggles were not found in service mode.',
             '  Looked for: %s' % (want or 'one DJI Goggles 3 (no --goggles given)'),
             '  On USB: %s' % (', '.join('%s (%s mode)' % b for b in bus) or 'no DJI device'),
             '  Over adb: %s' % (', '.join('%s %s product=%s' % (s, st, p or '?') for s, st, p in rows) or 'nothing')]
    if g3 and want:
        lines.append('  A DJI Goggles 3 answers over adb, but it could not be tied to %s: that name must be\n'
                     '  the only Goggles 3 in service mode. Check the name with --selfcheck.' % want)
    lines.append(ADB_OFFLINE_STEPS if offline else '  Unplug the USB cable, plug it in again and run this program again.')
    return '\n'.join(lines)


PROBE_FLAG_ARG = '--bridge-probe'
BRIDGE_UNAVAILABLE_TEXT = ('--experimental-bridge is not available in this build. Nothing was sent to the goggles.')
# u161-ux m5 (owner 05.12: the Integra is supported, the Goggles 2 stays experimental): the first line of every bridge
# session; bridge_goggles2.EXPERIMENTAL_NOTICE stays the bridge's own text (lane u161-f1)
BRIDGE_START_TEXT = ('DJI Goggles Integra / Goggles 2 path (Goggles 2: experimental). The goggles keep their '
                     'firmware;\n  this program sends them only the Virtual Flight handshake and the picture. '
                     'No head tracking on this path.')


# 1.6.7 F3: said when the goggles that Windows calls e3t answered that they are Goggles 3. BRIDGE_START_TEXT above it promised
# "only the Virtual Flight handshake and the picture", so the change of path is said with what it does.
HAND_OVER_TEXT = ('These goggles answered that they are DJI Goggles 3. Going on with the Goggles 3 path: it turns on service '
                  'mode\n  (temporary, until the goggles are switched off).')
BRIDGE_STREAM_OPTIONS = ('--fps', '--encoder', '--capture')   # bridge_goggles2.VALUE_OPTIONS the sender knows too


def without_bridge_options(options):
    """F3: the sender's options after a hand-over, without the values chosen for the Goggles 2 / Integra picture (their
    Quality chip passes --fps=60, --encoder=nvenc ...): the Goggles 3 path chooses for this PC by itself."""
    out = [a for a in options if a.partition('=')[0] not in BRIDGE_STREAM_OPTIONS]
    if out != options:
        log_only('hand-over: left out on the Goggles 3 path: %s' % ' '.join(a for a in options if a not in out))
    return out


def bridge_consent(bridge, argv):
    """Contract C1: the window's Goggles 2 consent as run_bridge keywords. argv always carries
    GOGGLES2_CONSENT_FLAG (bridge_goggles2.parse_options skips a bare flag it does not know); `goggles2_consent=`
    goes along once run_bridge declares it (lane u161-f1), so neither lane breaks the other whichever merges first."""
    import inspect
    try:
        params = inspect.signature(bridge.run_bridge).parameters
    except (TypeError, ValueError):
        return {}
    return {'goggles2_consent': GOGGLES2_CONSENT_FLAG in argv} if 'goggles2_consent' in params else {}


def probe_not_bridge_text(dev):
    """--bridge-probe with a device the dispatch does not send to the bridge path (t4-c r1 B1, r2 wording)."""
    import device_profiles
    code, verdict = dev.get('code'), dev.get('verdict')
    shown = '%s, %s' % (dev.get('bus_name') or 'no name', verdict or 'no verdict')
    if verdict == 'zv902':
        what = 'a DJI Goggles 3'
    elif code:
        what = 'another model (%s), not a Goggles 2' % device_profiles.lookup(code).name
    else:
        what = 'a device that could not be told apart by its USB data'
    return ('--bridge-probe is for DJI Goggles 2 / Goggles Integra only. The device on USB (%s) is %s.\n'
            '  Nothing was sent to it, no driver was set up and no program was closed.' % (shown, what))


def bridge_import_stop():
    """--experimental-bridge: a bridge_goggles2 that is missing or cannot be imported (t4-c r1 m2) gives
    BRIDGE_UNAVAILABLE_TEXT, nothing else done. The frozen build runs the path as a source run does (owner's
    decision 2026-12-04, replaces D7): goggles-bridge comes from the bundle, checked against its manifest."""
    try:
        import bridge_goggles2  # noqa: F401
    except Exception as e:  # noqa: BLE001 - missing from the bundle or broken: refuse, nothing sent
        log_only('bridge path: bridge_goggles2 cannot be imported: %r' % e)
        raise Fatal(BRIDGE_UNAVAILABLE_TEXT) from None


def bridge_path(argv):
    """--experimental-bridge (t4-a): choose the path from PnP data before any packet, then run the bridge.

    True when this call handled the device: the Goggles 2 / Integra stream ran (orchestrator/bridge_goggles2.py),
    or the device was refused with Fatal. False when the device on USB is a Goggles 3 (or one PnP cannot
    classify): the caller continues with the 1.3.1 path, which stays as it is. False as well for a device whose
    name says no model and that answered "E3T ZV902" (1.6.7 F3): hand_over keeps it, and that path asks it again
    before anything else. Without the flag this is never
    called. The bridge path never binds a driver and sends only heartbeat, identity, simulator mode, video.
    A running DJI Assistant 2 stops the run before anything more is sent (assistant_gate); a busy claim stops it too
    (D17)."""
    bridge_import_stop()                 # module missing or broken: the "not available" text at once
    import bridge_goggles2 as bridge
    import device_profiles
    import hand_over
    import winpnp
    say(BRIDGE_START_TEXT)
    log_only('bridge path: on (%s)' % BRIDGE_FLAG)
    log_only('bridge path: Goggles 2 consent %s' % ('given' if GOGGLES2_CONSENT_FLAG in argv else 'not given'))
    try:
        dev = bridge.wait_for_device(winpnp, say, log_only)
    except bridge.BridgeError as e:
        raise Fatal(str(e)) from None
    path = device_profiles.dispatch(dev['code'], dev['verdict'], experimental=True)
    log_only('bridge path: device %s (%s) code %s verdict %s -> %s'
             % (dev['bus_name'], dev['instance_id'], dev['code'], dev['verdict'], path))
    if analog_gate(dev['bus_name']) == 'keep_model':
        # 1.8.1: Analog FPV (Keep) from this PC on these Goggles 2 (product from their getprop + this bus name): no
        # record gives a way to pause it there, so the bridge does not start over it; nothing is sent
        log_only('analog gate: keep_model; the PC screen was not started')
        raise Fatal(ANALOG_GATE_TEXTS['keep_model'] + '\n  Nothing was sent to the goggles.')
    if bridge.PROBE_FLAG in argv and path != 'bridge':    # t4-c r1 B1: the probe never reaches another path
        log_only('bridge path: %s refused, device not on the bridge path' % bridge.PROBE_FLAG)
        raise Fatal(probe_not_bridge_text(dev))
    if path == 'receiver':
        return False
    if path != 'bridge':
        if dev['code']:
            remember_device(device_profiles.lookup(dev['code']).name)       # contract 6, hook 2
        raise Fatal(not_goggles3_text(dev['bus_name'], dev['code'], bridge_run_of(argv)))
    assistant_gate()           # opened while this waited for the goggles: nothing more is sent to them
    ffmpeg = None
    try:
        import eyepiece_pc
        ffmpeg = eyepiece_pc.find_ffmpeg()
    except BaseException as e:  # noqa: BLE001 - the bridge has its own search (winget links)
        log_only('ffmpeg of the Goggles 3 path not found (%s); the bridge path searches by itself' % e)
    log_only(environment_report())
    log_dir = LOG['path'].parent if LOG['path'] else None
    try:                                 # the one-device rule (D5) is checked by the bridge before every open
        summary = bridge.run_bridge(dev, argv, say, log_only, status=console_status, ffmpeg=ffmpeg,
                                    log_dir=log_dir, pnp=winpnp.dji_devices, remember_device=remember_device,
                                    **bridge_consent(bridge, argv))
    except bridge.Goggles3Answered as e:
        if not hand_over.accept(dev):    # its USB name says another model: refused as before
            raise Fatal(str(e)) from None
        log_only('bridge path: %s (%s at %s) answered ZV902: handed over to the Goggles 3 path, which asks again'
                 % (dev['bus_name'], dev['instance_id'], dev['port']))
        say(HAND_OVER_TEXT)
        return False
    except bridge.AssistantUnknownRefused:      # lead decision A1: the process list could not be read before a (re)open
        raise AssistantUnchecked(ASSISTANT_UNKNOWN_TEXT) from None
    except bridge.AssistantRefused:      # opened during the run, seen before a (re)open: nothing more was sent
        raise AssistantOpen(ASSISTANT_OPEN_TEXT) from None
    except bridge.BridgeError as e:
        raise Fatal(str(e)) from None
    log_only('bridge path summary: %s' % summary)
    return True


def _bind_allowed(nodes):
    """Service-mode driver setup only on a device PnP calls Goggles 3 or cannot classify."""
    import winpnp
    devs = winpnp.dji_devices(nodes)
    return not devs or devs[0]['verdict'] in ('zv902', 'unknown')


def hand_over_driver_text(nodes):
    """F3: a handed-over device without a usable driver: the Goggles 2 / Integra path's own text (it needs DJI's driver,
    so the device had it a moment ago). This program never sets up a driver for it."""
    import bridge_goggles2
    return (bridge_goggles2.driver_problem({'nodes': nodes})
            or 'Windows has no working USB driver for these goggles right now. No driver was changed on this PC.\n'
               '  Unplug the USB cable, plug it in again and run this program again.')


def reach_service_mode(adb, first=True, bridge_run=False, close_assistant=True):
    """Bring the goggles into service (ADB) mode whatever state the PC and goggles are in.
    `bridge_run`: bridge_run_of() of the argv main() received; only the refusal texts read it.

    `close_assistant=False` (the Analog FPV panel): DJI Assistant 2 is never closed; Fatal instead. Since PR #342 no
    round closes it whatever this flag says: assistant_gate() at the top of every round raises AssistantOpen (a Fatal).
    The adb server is never restarted while an analog step runs (its journal, 1.7.1 A0).

    The tinkerglass guard: goggles in tinkerglass' USB mode end this with one Fatal text before any adb query or
    DUML packet (orchestrator/tinkerglass_guard.py). It covers every caller: the picture, --uninstall, --scan-report,
    the console and the window."""
    import device_profiles
    import goggles_usb
    import hand_over
    import tinkerglass_guard
    import winpnp
    wait = None
    seen = False               # the goggles were on USB at least once during this call
    absent_since = None
    busy_rounds = 0
    silent_since = None
    silent_line = 0.0
    driver_tries = 0
    unsettled = 0
    odd_said = False
    odd_line = 0.0
    nodrv_since = None         # B-075: the first round on USB without the interface this program talks to (MI_04)
    advice_said = False        # B-075: NO_DRIVER_TEXT said in this stretch without MI_04
    adb_since = None
    adb_restarted = 0.0
    adb_bound = False
    while True:
        # review 21 m1: once dead-man fired (only a --web360 session sets it) no adb query and no service-mode
        # switch; the thread waits for dead-man's exit. Without --web360 STOPPING is never set: a no-op.
        park_if_deadman_stopping()
        reach_total(silent_since)   # the Goggles -> PC tab's Start only (REACH_DEADLINE 'until'); else a no-op
        assistant_gate()      # no question in a round: it may have been opened after the start, to update the goggles
        if tinkerglass_guard.present(log=log_only):  # read-only; before every adb query and DUML packet of this round
            log_only('tinkerglass guard: the goggles are in its USB mode; nothing was sent and nothing installed')
            raise Fatal(tinkerglass_guard.GUARD_TEXT)
        try:
            if adb.find_goggles():      # only a serial whose getprop says e3t_zv902 (rule 2)
                if wait is not None:
                    say('The goggles are back on USB.')
                return
            nodes = winpnp.list_goggles()
        except device_profiles.TwoGoggles as e:
            want = os.environ.get('SHRAMKO_GOGGLES')
            if want:        # adb cannot tell two Goggles 3 apart: never a guess (device-safety rule)
                raise Fatal(f'Two or more DJI Goggles 3 are connected: {", ".join(e.names)}.\n'
                            f'  In service mode this program cannot tell which of them is {want}.\n'
                            f'  Unplug the other goggles (or switch them off) and run again with --goggles {want}.'
                            ) from None
            raise Fatal(f'Two or more DJI Goggles 3 are connected: {", ".join(e.names)}.\n'
                        f'  Run again with --goggles <name> to choose one, e.g. --goggles {e.names[0]}') from None
        m = winpnp.mode(nodes)
        if m == 'absent':
            now = time.monotonic()
            if absent_since is None:
                absent_since = now
            # The goggles leave USB for a few seconds on their own when they change mode; only a
            # longer absence (or never having seen them) is worth a line in the window.
            if wait is None and (not seen or now - absent_since > 5):
                wait = AbsentWait(winpnp, first and not seen)
            if wait is not None:
                wait.tick()
            reach_clock(False)         # review-39 F1: gone from USB: no limit, no count (1.7.3's wait)
            reach_silent(False)        # review aba57bae #1: gone from USB is not "switched off, only charging"
            adb_since = silent_since = nodrv_since = None
            unsettled = 0
            time.sleep(1.0)
            continue
        absent_since = None
        seen = True
        if wait is not None:
            say('Goggles found on USB (%s).' % (winpnp.goggles_name(nodes) or 'DJI device 2CA3:0020'))
            wait = None
            time.sleep(2.0)            # let Windows finish attaching the interfaces
            continue
        if m == 'adb':
            if adb_since is None:
                adb_since = adb_restarted = time.monotonic()
                say('Service mode is on. Waiting for Windows to attach it (the first time can take a minute)...')
            waited = time.monotonic() - adb_since
            node = next((n for n in nodes if n['mi'] == 2), None)
            if node and waited > 20 and not adb_bound and (node['problem'] or not node['service']) \
                    and _bind_allowed(nodes) and not hand_over.active():     # F3: never a driver after a hand-over
                adb_bound = True       # older Windows without the in-box ADB entry: bind WinUSB ourselves
                log_only('ADB interface has no driver:\n' + winpnp.describe(nodes))
                setup_winusb(node['id'], 'ADB Device', 'service-mode interface')
                if not _analog_run_live():
                    note_other_adb(adb, winpnp)     # B-081: before our restart, while a foreign server may still run
                    adb.kill_server()
                adb_restarted = time.monotonic()
            elif waited > 45 and time.monotonic() - adb_restarted >= 30:    # F5: never a second a slow round steps over
                if not _analog_run_live():
                    note_other_adb(adb, winpnp)     # B-081
                    adb.kill_server()      # a stale adb server sometimes misses a new device
                adb_restarted = time.monotonic()
            if waited > 150:
                log_only(winpnp.describe(nodes))
                adb_evidence(adb, winpnp, nodes)
                raise Fatal(adb_wait_text(adb, winpnp, nodes))
            time.sleep(1.0)
            continue
        # stock mode: send the enable command over the control interface
        adb_since = None
        try:
            g = goggles_usb.Goggles.open()
        except goggles_usb.NotConnected:
            continue
        except goggles_usb.NotGoggles3 as e:
            if e.code:
                remember_device(device_profiles.lookup(e.code).name)    # contract 6, hook 2
            raise Fatal(logged_refusal(not_goggles3_text(e.bus_name, e.code, bridge_run,
                                                         getattr(e, 'unread', None)))) from None
        except goggles_usb.NoDriver as e:
            if e.verdict not in ('zv902', 'unknown', hand_over.VERDICT):     # never a driver change on another model
                raise Fatal(logged_refusal(not_goggles3_text(winpnp.goggles_name(nodes), None, bridge_run))) from None
            # Right after plugging in, Windows is still attaching the interfaces and installing its
            # own drivers (on a PC that sees the goggles for the first time this takes a while).
            # Acting on a half-built device list would ask for a driver setup nobody needs.
            if e.instance_id is None and nodrv_since is None:
                nodrv_since = time.monotonic()     # B-075: NO_DRIVER_LIMIT_S counts from here, the settling time too
                advice_said = False
            unsettled += 1
            if unsettled <= (20 if e.instance_id is None else 4):
                if unsettled == 6:
                    say('Windows is still setting up the goggles\' USB connection. Waiting...')
                time.sleep(1.5)
                continue
            log_only('no usable driver: %s\n%s' % (e, winpnp.describe(nodes)))
            if e.instance_id is None:
                # on USB for half a minute, but the control interface never showed up
                now = time.monotonic()
                waited = now - (nodrv_since if nodrv_since is not None else now)
                if waited > NO_DRIVER_LIMIT_S:          # B-075: never a wait for ever
                    log_only('no MI_04 for %d s: stopped' % waited)
                    raise Fatal(NO_DRIVER_FATAL_TEXT % _ago(NO_DRIVER_LIMIT_S))
                if not odd_said:
                    odd_said, odd_line = True, now
                    say(NO_DRIVER_WAIT_TEXT if parent_without_driver(nodes) else NO_INTERFACE_TEXT)
                elif waited >= NO_DRIVER_ADVICE_S and not advice_said:     # the advice; the wait goes on
                    advice_said, odd_line = True, now
                    log_only('no MI_04 for %d s: advice given, still watching\n%s' % (waited, winpnp.describe(nodes)))
                    say(NO_DRIVER_TEXT)
                elif now - odd_line >= NO_DRIVER_REMIND_S:
                    odd_line = now
                    say(NO_DRIVER_STILL_TEXT % _ago(waited))
                time.sleep(3.0)
                continue
            nodrv_since = None
            if hand_over.active():         # F3: Windows had the time to settle; still never a driver for it
                raise Fatal(logged_refusal(hand_over_driver_text(nodes)))
            driver_tries += 1
            if driver_tries <= 2 and setup_winusb(e.instance_id, 'WinUsb Device', str(e)):
                unsettled = 0
                continue
            raise Fatal('Windows has no working USB driver for the goggles and it could not be set up.\n'
                        '  Either run this program again and choose Yes in the Windows confirmation,\n'
                        '  or install DJI Assistant 2 (Consumer Drones Series) and run this program again:\n'
                        '  %s' % DJI_ASSISTANT)
        unsettled = 0
        nodrv_since = None
        if g.adb_mode:
            time.sleep(1.0)
            continue
        log_only('USB link: %s; interfaces: %s' % (g.driver, '; '.join(g.iface_summary)))
        try:
            info = g.detect()
            reach_stopped()   # review 3ef20ed0 #2: Stop during detect() (up to ~17 s, silent goggles): nothing more
        except goggles_usb.UsbBusy as e:
            busy_rounds += 1
            log_only('USB link busy: %s' % e)
            if busy_rounds == 1 or busy_rounds % 10 == 0:
                say('Another program is using the goggles over USB. Close DJI Assistant 2 and any other DJI '
                    'program - this window continues by itself.')
            if busy_rounds > 150:
                raise Fatal('Another program keeps the goggles busy. Close DJI Assistant 2, or restart the PC, '
                            'and run this program again.')
            time.sleep(2.0)
            continue
        refuse_service_mode(info, bridge_run)
        if getattr(g, 'asked', False):       # 1.7.1: the e3t device was asked for its model (00/ff only)
            dev = g.pnp_device
            if not info.get('handshake_ok'):     # no answer, or no Goggles 3 handshake: refused, nothing more sent
                # review e3t M1: ZV902 + a handshake without a usable answer is told apart from no answer at all
                sent = info.get('handshake_sent')
                log_only('e3t: %s (%s) %s' % (dev['bus_name'], dev['instance_id'],
                                              'answered ZV902; no usable answer to the Goggles 3 handshake' if sent
                                              else 'no usable answer to the identity request'))
                raise Fatal(logged_refusal(not_goggles3_text(dev['bus_name'], None, bridge_run,
                                                             'no handshake' if sent else 'no answer')))
            if not hand_over.active():           # answered ZV902: from here on exactly the handed-over device
                if not hand_over.accept(dev):    # review e3t adversary: never on without the hand-over guard
                    raise Fatal(logged_refusal(
                        'The DJI device %s answered as a DJI Goggles 3, but this program could not keep it as the one\n'
                        '  device of this run, so it stopped here: service mode was not switched on and the USB driver\n'
                        '  was not changed. Unplug the goggles, plug them in again and run this program again.'
                        % dev['bus_name']))
                log_only('e3t: %s (%s at %s) answered ZV902: the Goggles 3 path, asked again at every open'
                         % (dev['bus_name'], dev['instance_id'], dev['port']))
        if not info.get('handshake_ok'):
            # On USB but silent. Seen live: goggles that are switched off while the cable is in sit in
            # a charging mode that still shows all the USB interfaces - and answers nothing.
            reach_clock(False)         # review-39 F1: switched off and only charging is not B-001's hang
            now = time.monotonic()
            if silent_since is None:
                silent_since = now
                silent_line = 0.0
                say('The goggles are connected but not answering yet (they may still be starting up). Waiting...')
            quiet = now - silent_since
            if quiet >= SILENT_HINT_S and not silent_line:
                silent_line = now
                reach_silent(True)     # review aba57bae #1: the Goggles -> PC tab shows rx_msg_goggles_off from here
                say()
                say('The goggles are on USB but have been silent for %d seconds.' % quiet)
                say('  Most likely they are switched off and only charging: goggles that were left alone fall\n'
                    '  asleep and switch off after 10 minutes, and off-but-charging still looks connected.\n'
                    '  Switch them on: %s.\n'
                    '  If they are on and show their normal view, switch them off and on again.' % POWER_ON)
                log_only(winpnp.describe(nodes))
                say('This window keeps waiting and goes on by itself.')
                say()
            elif silent_line and now - silent_line >= REMIND_EVERY_S:
                silent_line = now
                say('Still no answer from the goggles (%s). Switch them on:\n  %s.' % (_ago(quiet), POWER_ON))
            time.sleep(2.0)
            continue
        silent_since = None
        reach_silent(False)            # review aba57bae #1: they answer
        # 1.8.0 B-001 / review-39 F1: on USB, answering, still not in service mode; only stream_rounds' reconnect sets a
        # limit, so for every other caller this is a no-op. Never a service-mode command past the limit.
        reach_clock(True)
        reach_total()         # G8 59c28050 F1: Stop of the Goggles -> PC tab during detect(): no service-mode command
        model = info.get('model') or ('DJI goggles (%s)' % info.get('device_id'))
        if info.get('firmware'):
            RUN_SEEN['firmware'] = info['firmware']      # I5: the report file has it (the line below)
        say('%s, firmware %s - turning on service mode (temporary, until the goggles are switched off)...'
            % (model, info.get('firmware')))
        park_if_deadman_stopping()     # review 21 m1: the switch itself, after detect() on the same round
        try:
            stamp('service-mode command (0x64)')      # I1: when, against the drops and the setup steps
            ok = g.enable(log=lambda s: log_only('    ' + s))
        except goggles_usb.UsbBusy:
            continue
        if not ok:
            raise Fatal('The goggles refused the service-mode command (firmware %s).\n'
                        '  Tell us the firmware version: %s' % (info.get('firmware'), ISSUES))
        time.sleep(2.0)


def environment_report():
    # #57: the program, Windows and Graphics lines come from the same functions as --selfcheck, so the log and
    # the selfcheck name the same Windows (platform.platform() alone does not give the edition or 23H2).
    lines = [program_text(),
             'Windows: %s' % (windows_text() if os.name == 'nt' else platform.platform()),
             'Processor: %s (%s logical cores)' % (platform.processor(), os.cpu_count())]
    if os.name == 'nt':
        lines.append('Graphics: %s' % graphics_text())
        try:
            import goggles_usb
            import winpnp
            lines.append('DJI USB libraries: %s' % (', '.join(goggles_usb.libusb0_dlls()) or 'none'))
            try:
                running = ', '.join(n for _p, n, _x in winpnp.dji_assistant_processes()) or 'no'
            except winpnp.AssistantUnknown:
                running = 'unknown (the process list could not be read)'
            lines.append('DJI Assistant running: %s' % running)
            everything = winpnp.usb_nodes()
            nodes = winpnp.list_goggles(everything)
            lines.append('Goggles on USB: %s %s\n%s' % (winpnp.mode(nodes), winpnp.goggles_name(nodes),
                                                        winpnp.describe(nodes)))
            lines.append('Other DJI devices on USB: %s'
                         % (', '.join(winpnp.usb_label(n) for n in winpnp.other_dji(everything)) or 'none'))
            lines.append('Goggles seen on this PC before: %s' % (', '.join(winpnp.known_goggles()) or 'none'))
        except Exception as e:  # noqa: BLE001
            lines.append('environment probe failed: %r' % e)
    return '\n'.join(lines)


SECOND_COPY_RC = 3        # contract 5: another copy runs; this one touched nothing
UNINSTALL_WAIT_S = 600    # Q6: --uninstall waits at most 10 min for the other copy to close
BUSY_MODES = ('--restore-usb', '--selfcheck', '--scan-report')


HELD_GUARD = {'guard': None, 'again': False}   # the one-copy guard this process holds; again = run()'s Try again


def take_instance_guard(argv):
    """Lane p131-a: one running copy per PC. Called once in main(), before the first USB, adb or goggles contact.

    Plain start and the busy modes: take the guard or exit with rc 3. --uninstall: wait (touching nothing) until
    the other copy is gone, at most UNINSTALL_WAIT_S; Ctrl+C or the time-out = rc 3. The guard (an OS object the
    kernel frees when this process dies) is kept for the process lifetime; no stop path ever reads it.
    """
    import instance_guard
    import notices
    mode = next((m for m in BUSY_MODES if m in argv), None)
    if mode is None and '--uninstall' in argv:
        mode = '--uninstall'
    if HELD_GUARD['again'] and HELD_GUARD['guard'] is not None:   # B-001: run()'s "try again", same process
        return HELD_GUARD['guard']
    guard = instance_guard.acquire(log=log_only)
    if guard is not None:
        HELD_GUARD['guard'] = guard
        return guard
    log_only('another copy of Shramko Goggles Link holds the one-copy guard; mode: %s' % (mode or 'stream'))
    if mode == '--uninstall':
        guard = instance_guard.wait_free(UNINSTALL_WAIT_S, lambda: say(notices.UNINSTALL_WAITS.rstrip()),
                                         log=log_only)
        if guard is not None:
            log_only('the other copy is gone; uninstall goes on')
            return guard
        log_only('uninstall: stopped waiting for the other copy (time-out or Ctrl+C)')
        say(notices.UNINSTALL_NOT_DONE.rstrip())     # UNINSTALL_WAITS promised removal; say it did not happen
    elif mode is None:
        say(notices.ALREADY_RUNNING.rstrip())
    else:
        say(notices.BUSY_OTHER_MODE.replace('{mode}', mode).rstrip())
    raise SystemExit(SECOND_COPY_RC)


DISPLAY_FREE = ('--selfcheck', '--version', '--help', '-h', '--about')   # work on PCs without a display


def display_check_at_start(argv):
    """web360 L5 (chat 21): `eyepiece_pc.display_startup` for every mode but DISPLAY_FREE. It restores only a mode
    whose switching process is gone (pid + start time in the note); a failure here is one line, never a stop."""
    if any(f in argv for f in DISPLAY_FREE):
        return
    try:
        import eyepiece_pc
        eyepiece_pc.display_startup(say)
    except Exception as e:  # noqa: BLE001 - the program goes on in any case
        say('Display mode check skipped (%s).' % e)


class Hooks:
    """Train GUI (lead decision 1, owned by lane A): the program window runs this same path as `main(argv, hooks)`.
    The console passes no hooks (None) and runs exactly as before. These are the console's own steps; the window's
    object (gui/stream.py WindowHooks) has the same three methods, each called in main()'s thread:
      instance_guard(argv)  main()'s own checks passed; returns the one-copy guard (the window already holds it).
      stream(argv, adb, args, deploy, eyepiece_pc)  the stream; `args` carries the console's callbacks (on_stats,
                            on_picture, on_goggles_log, on_stop) to chain; runs stream_rounds(..., hooks=self).
      park()                every park point of stream_rounds: no new round, no adb query once a stop began.
      ask(prompt)           a question main() would put to the console (today: the N3 report's consent).
    """

    def ask(self, prompt):
        return input(prompt)

    def instance_guard(self, argv):
        return take_instance_guard(argv)

    def stream(self, argv, adb, args, deploy, eyepiece_pc):
        return stream_rounds(argv, adb, args, deploy, eyepiece_pc, hooks=self)

    def park(self):
        park_if_deadman_stopping()


CONSOLE = {'state': None, 'stdout': False}   # what cli_console() did in this run; _run_end reads it


def cli_console():
    """Every console-path run (train GUI decision 2, lead 25): the build is windowed (console=False), so the process
    has no console; one is allocated here, before anything is printed and before deadman.install(): the console's
    Ctrl+C and its close / log-off / shutdown handler then work exactly as in the console build. A console that is
    already there (a terminal in a source run) is used as is. Streams the caller redirected (`> file`) stay; missing
    ones are bound to the new console, and CONSOLE['stdout'] says whether the output shows there (then the run's end
    waits for Enter, see _run_end). Returns 'had', 'allocated', 'failed' or 'not-windows'; never raises."""
    CONSOLE.update(state=_alloc_console(), stdout=False)
    if CONSOLE['state'] != 'allocated':
        return CONSOLE['state']
    for name, dev, mode in (('stdin', 'CONIN$', 'r'), ('stdout', 'CONOUT$', 'w'), ('stderr', 'CONOUT$', 'w')):
        if getattr(sys, name) is None:
            try:
                setattr(sys, name, open(dev, mode, encoding='utf-8', errors='replace', buffering=1))
                CONSOLE['stdout'] = CONSOLE['stdout'] or name == 'stdout'
            except OSError:
                pass
    return 'allocated'


def _alloc_console():
    if os.name != 'nt':
        return 'not-windows'
    try:
        import ctypes
        kernel32 = ctypes.windll.kernel32
        if kernel32.GetConsoleWindow():
            return 'had'
        if not kernel32.AllocConsole():
            return 'failed'
        kernel32.SetConsoleCtrlHandler(None, False)   # Ctrl+C reaches this process (not ignored as in a GUI start)
    except Exception:  # noqa: BLE001 - no console: the run goes on as before
        return 'failed'
    _ctrl_c_to_python(kernel32)
    return 'allocated'


_CTRL_C_KEEP = []           # the ctypes callback must stay referenced while installed


def _ctrl_c_to_python(kernel32):
    """Adversary r2 (lead 25): measured 04.12 on pythonw.exe (a GUI start like the windowed build) with this
    AllocConsole: Ctrl+C in the new console never reached Python's SIGINT handler and ended the process at once
    (0xC000013A): no KeyboardInterrupt, so no checked stop, the goggles left to their watchdog, while the console
    says 'press Ctrl+C to stop'. The C runtime's console handler that Python's Ctrl+C rides on is gone after
    AllocConsole. This handler gives Ctrl+C back to Python's SIGINT handler the way the C runtime does
    (KeyboardInterrupt in the main thread, its sleep woken); an ignored SIGINT stays ignored; every other event
    (Break, close, log-off, shutdown) goes on to the dead man's handler as before. Never raises."""
    try:
        import ctypes
        import signal
        from ctypes import wintypes

        def on_ctrl(event):
            if event != 0:                       # CTRL_C_EVENT only
                return False
            handler = signal.getsignal(signal.SIGINT)
            if handler == signal.SIG_IGN:
                return True
            if not callable(handler):            # SIG_DFL: the default (end the process), as in a console start
                return False
            signal.raise_signal(signal.SIGINT)
            return True
        cb = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.DWORD)(on_ctrl)
        if kernel32.SetConsoleCtrlHandler(cb, True):
            _CTRL_C_KEEP.append(cb)
            return True
    except Exception:  # noqa: BLE001 - the console still works; Ctrl+C as without this handler
        pass
    return False


def window_default():
    """Train GUI decision 2 (lead 25): a start with no options opens the program window, on Windows only."""
    return sys.platform == 'win32'


def window_start(argv):
    """True when this command line opens the program window: no options on Windows (a double-click, the start menu)
    or `--gui`. Never next to `--cli`, `--help` or an unknown option: those print, so they take the console path."""
    if not argv:
        return window_default()
    return (GUI_FLAG in argv and CLI_FLAG not in argv and '--help' not in argv and '-h' not in argv
            and check_argv(argv) is None)


def take_analog_lock():
    """171 coexist rule L: the picture run and --uninstall take lock L (the analog CLI's own lock) before their first
    adb or DUML action, never --scan-report, --selfcheck or --restore-usb (the analog CLI runs `--cli --scan-report`
    while it holds the lock). Re-entrant for this process' own owner line. A live other owner, an unreadable owner
    or a line that does not match: Fatal with the refusal's text (B6a/B6g/B6); nothing was sent to the goggles."""
    import tg_coexist
    try:
        tg_coexist.LOCK.take(__version__)
    except tg_coexist.TgRefused as e:
        log_only('analog lock: refused (%s), no adb command, no DUML packet' % e.code)
        raise Fatal(str(e)) from None
    log_only('analog lock: held by this run')


def _frees_analog_lock(main_fn):
    """Rule L: lock L, taken inside main() by take_analog_lock(), is held to main()'s last exit step (its finally with
    stop_once and the watchdog wait) and freed here after it, on every way out: a return, Fatal, SystemExit, Ctrl+C.
    The window runs main() once per session in one process: each call frees only a lock it did not hold on entry.
    functools is imported here: the imports above the hidden `--analog-run` dispatch stay the light set
    (tests/test_analog_runner.py pins it)."""
    import functools
    @functools.wraps(main_fn)
    def run_main(*a, **k):
        import tg_coexist
        held_before = tg_coexist.LOCK.held
        try:
            return main_fn(*a, **k)
        finally:
            if not held_before:
                tg_coexist.LOCK.free()
    return run_main


@_frees_analog_lock
def main(argv=None, hooks=None):
    """The launcher's one path. `argv` None = the command line; `hooks` (see Hooks) only from the program window."""
    # 183-stopfix item 4: this run's own stop verdict starts clean; the window runs main() many times in one process,
    # and a stop_open left True by an earlier session (a Ctrl+C inside its checked stop) read as this run's stop
    FB.update(stop_open=False, stop_doubt='', stop_unfinished=False, receiver_left=False)
    _dg = sys.modules.get('deploy_goggles3')      # review 1: and deploy's own verdict (new_run clears it again later)
    if isinstance(getattr(_dg, 'SESSION', None), dict):
        _dg.SESSION['stop_doubt'] = ''
    argv = dropped_video(sys.argv[1:] if argv is None else list(argv))   # contract 15: a dropped video plays in 360
    if argv[:1] == ['--bind-winusb']:    # the hidden elevated copy: result goes to its file, no console (as 1.5.0)
        raise SystemExit(bind_winusb_elevated(argv[1:]))
    if hooks is None:                    # the command line; the window's own session passes its hooks
        if window_start(argv):           # train GUI decision 2: the window is the default start on Windows
            import gui
            raise SystemExit(gui.launch([a for a in argv if a != GUI_FLAG]))   # before the console, log, guard, USB, adb
        cli_console()                    # every console-path run, as the 1.5.0 console build had one
    unknown = check_argv(argv)
    if unknown is not None:
        say(usage())
        if unknown == PROBE_FLAG_ARG and BRIDGE_FLAG in argv:
            raise SystemExit('--bridge-probe cannot be combined with --restore-usb or --selfcheck: '
                             'nothing was started')
        pair = wrong_name(unknown)       # #22: the name says which option to use instead
        if pair:
            raise SystemExit(f'{pair[0]} is not an option of this launcher: use {pair[1]} instead: '
                             'nothing was started')
        raise SystemExit(f'unknown option {unknown!r}: nothing was started')
    if '--help' in argv or '-h' in argv:
        say(usage())
        return
    if GUI_FLAG in argv:                 # from the command line only next to --cli (window_start opens the rest)
        if CLI_FLAG in argv:
            raise SystemExit('--gui and --cli cannot be combined: nothing was started')
        import gui
        raise SystemExit(gui.launch([a for a in argv if a != GUI_FLAG]))   # before the log, guard, USB, adb
    import notices
    if '--about' in argv:
        say(notice(notices.ABOUT) or f'Shramko Goggles Link {__version__}, AGPL-3.0-or-later. Source: {ISSUES[:-7]}')
        return
    if '--goggles' in argv:
        k = argv.index('--goggles')
        if k + 1 >= len(argv):
            raise SystemExit('--goggles needs the USB name of the goggles (see --selfcheck)')
        os.environ['SHRAMKO_GOGGLES'] = argv[k + 1]     # read by winpnp.pick_device / Goggles.open
    start_log()
    if '--version' in argv:
        say(__version__)
        return
    mixed = [a for a in argv if BRIDGE_FLAG in argv and a.partition('=')[0] in NOT_WITH_BRIDGE]
    if mixed:                            # int pr73: the 360 player / 360 site are not on the Goggles 2 path
        raise SystemExit(f'{mixed[0].partition("=")[0]} cannot be combined with {BRIDGE_FLAG}: nothing was started')
    tg_clash = [f for f in ('--scan-report', '--uninstall', BRIDGE_FLAG) if TINKERGLASS_FLAG in argv and f in argv]
    if tg_clash:                         # A1/A2 (07.12 intake): never the service-mode or bridge path under --tinkerglass
        raise SystemExit(f'{tg_clash[0]} cannot be combined with {TINKERGLASS_FLAG}: nothing was started')
    options = stream_options(argv)       # a missing value stops here, before anything is started
    probe = latprobe_options(argv, options)   # contract 14: a wrong probe value stops here too


    def sender_checks():
        """The sender's own parse of the stream options, before any goggles contact (t2-w r2 M1, r1 M1,
        contract 15). Not on the bridge path: there the picture is not the sender's, and its values
        (--capture=gfxcapture, --encoder=nvenc, --fps=100) are checked by bridge_goggles2.check_settings;
        once a Goggles 3 turned up and the 1.3.1 path continues, this runs before that path's goggles contact."""
        parsed = sender_args(argv, options)
        monitor_option(argv, options, parsed)   # an unknown --monitor stops here, before the goggles
        return parsed, play360_option(parsed)   # no file / not a 360 video stops here, before the goggles

    bridge_run = bridge_run_of(argv)
    checked = play360_info = None
    if not bridge_run:
        checked, play360_info = sender_checks()
    display_check_at_start(argv)         # web360 L5: a mode left by a killed 360 session comes back (any mode)
    if any(f in argv for f in REPORT_FLAGS):   # contract 9: no USB, no adb, no goggles, no elevation
        if '--tune-full' in argv:        # it starts measuring ffmpeg runs: one copy per PC first
            take_instance_guard(argv) if hooks is None else hooks.instance_guard(argv)
        import eyepiece_pc
        args = eyepiece_pc.parse_args(['--source', 'desktop', '--quiet'] + options)
        raise SystemExit(eyepiece_pc.tuning_report(args, out=say) or 0)
    # the N3 modes and --restore-usb are dispatched before --selfcheck and talk to the goggles (adversary r3 M3)
    goggles_modes_first = (N3_REPORT_FLAG, N3_CHECK_FLAG, N3_ADB_FLAG, N3_SWEEP_FLAG, N3_STREAM_FLAG, N3_ANALOG_FLAG,
                           '--restore-usb')
    if '--selfcheck' in argv and not any(f in argv for f in goggles_modes_first):
        # lead 18.12.2026: --selfcheck reads PnP data, files and `adb version`; it opens no USB link, no adb server and
        # no goggles, so it runs beside an open copy without the one-copy guard (and without the Assistant gate)
        raise SystemExit(selfcheck(bridge=True) if BRIDGE_FLAG in argv else selfcheck())   # no flag: c7a3d50 call
    take_instance_guard(argv) if hooks is None else hooks.instance_guard(argv)   # one copy per PC: before any USB
    import hand_over
    hand_over.forget()                   # F3: an answer counts for one session (the window runs several in one process)
    sim_cap_leftover()                   # after the guard: a cap of a copy that runs now is not a leftover
    # every mode from here on talks to the goggles: a question only for a person at a console: the window asks
    # before it starts a session, and the hidden elevated copy of --restore-usb has nobody in front of it
    import winpnp
    elevated_restore = '--restore-usb' in argv and os.name == 'nt' and winpnp.is_admin()
    assistant_gate(None if hooks is not None or elevated_restore else console_person())
    if N3_REPORT_FLAG in argv:          # lane n3-a: no service mode, no DUML, no USB write; reads over adb only
        if hooks is None:
            raise SystemExit(n3_report_mode())
        raise SystemExit(n3_report_mode(ask=hooks.ask, offer=False))   # the window: its consent, no console offer
    if N3_CHECK_FLAG in argv:            # lane n3-b: same read-only checks, after a readiness answer; no USB write
        raise SystemExit(n3_check_mode())
    if N3_ADB_FLAG in argv:              # lane n3-b: no video; opens the DUML port and wakes the root command channel over the stock RNDIS composition (never changes the USB composition, bug B-063)
        raise SystemExit(n3_adb_mode(argv))
    if N3_SWEEP_FLAG in argv:            # lane n3-b probe: the fw 11/13 d6 wall payload sweep over the DUML port; read-only, no USB write
        raise SystemExit(n3_sweep_mode(argv))
    if N3_ANALOG_FLAG in argv:           # 181-n3-onebutton: n3-b, then the analog package's Try over root adb on RNDIS
        raise SystemExit(n3_analog_mode(argv))
    if N3_STREAM_FLAG in argv:           # lane n3-c: n3-b first, then the PC screen toward the N3's rndis address
        raise SystemExit(n3_stream_mode(argv))
    if '--restore-usb' in argv:
        raise SystemExit(restore_usb())
    if '--scan-report' not in argv and '--uninstall' not in argv:
        options = tune_before_goggles(options)   # review bb r1 M1: measure before any goggles contact
    if '--scan-report' not in argv:      # 171 rule L: before the first adb or DUML action (bridge path included),
        take_analog_lock()               # held to the last exit step; _frees_analog_lock frees it after main()

    notice_shown = False
    if bridge_run:
        bridge_import_stop()             # module missing or broken: the "not available" text, no notice, no wait
        show_start_notice()              # printed before any packet or write to goggles; asks nothing
        feedback_start()                 # int pr73: once, right after the one notice (as on the 1.3.1 path)
        notice_shown = True             # also: the update check below already ran (m1: once per start)
        update_check_at_start(argv)      # contract 6, hook 1: a stream start
        if bridge_path(argv):            # Goggles 2 / Integra: streamed on the bridge path (or refused)
            return
        # a Goggles 3 is on USB: the 1.3.1 path below, unchanged (plan: "Goggles 3 on USB: the 1.3.1 path")
        if hand_over.active():
            options = without_bridge_options(options)
        checked, play360_info = sender_checks()   # the sender's parse, as without the flag
    if '--bridge-probe' in argv:         # t4-c r1 B1: the probe flag never reaches the 1.3.1 path (any reason)
        log_only('bridge probe: not on the bridge path, nothing done')
        raise Fatal('--bridge-probe runs only on the DJI Goggles 2 / Goggles Integra path (Windows, without '
                    '--scan-report or --uninstall).\n  Nothing was sent to the goggles.')
    if '--scan-report' not in argv and '--uninstall' not in argv:
        # review 7f: the PC screen never starts beside analog (console and window); D2: keyed by --goggles, else unknown
        gate = start_gate(argv)
        if gate is not None:
            log_only('analog gate: %s; the PC screen was not started' % gate)
            raise Fatal(ANALOG_GATE_TEXTS.get(gate, ANALOG_BUSY_CLI_TEXT) + '\n  Nothing was sent to the goggles.')

    import deploy_goggles3 as deploy
    import eyepiece_pc

    if not notice_shown:
        show_start_notice()              # printed before any packet or write to goggles; asks nothing
        feedback_start()                 # d1.3: run.state, (d) line, queue flush, key thread; never blocks
    if not notice_shown and '--scan-report' not in argv and '--uninstall' not in argv:
        update_check_at_start(argv)      # contract 6, hook 1: plain stream start only
    if os.name == 'nt':
        try:
            import ctypes
            ctypes.windll.kernel32.SetConsoleTitleW('Shramko Goggles Link %s' % __version__)
            quick_edit_off(ctypes.windll.kernel32)
        except Exception:  # noqa: BLE001
            pass
    log_only(environment_report())
    tg_mode = tinkerglass_wanted(argv)   # only --tinkerglass, never chosen automatically (docs/TINKERGLASS.md)
    if tg_mode:
        import tinkerglass_mode          # with the flag only: without it no tinkerglass code is imported
        if hooks is not None:
            raise Fatal(tinkerglass_mode.WINDOW_TEXT)   # the window's own stream steps are not wired to this mode yet
    log_only('receiver: %s' % ('tinkerglass PC Display' if tg_mode else 'Eyepiece (this program\'s own)'))
    if tg_mode:
        say(tinkerglass_mode.NOTICE)
        say()
    adb = None if tg_mode else deploy.Adb(deploy.find_adb())
    FB['adb'] = adb                      # d2: read only by goggles_end_state() in run(), after main() returned
    if '--scan-report' in argv:         # read-only SELinux report for volunteers: never writes
        reach_service_mode(adb)
        deploy.scan_report(adb, log=say)
        say('Nothing was changed on the goggles. Send the lines above and the report file named below.')
        return
    new_run = getattr(deploy, 'new_run', None)
    if new_run is not None:              # 171 coexist: one run's flags start clean in a GUI process too
        new_run()
    import deadman                       # window closed / log-off / shutdown: tell the goggles to stop (t1-d)
    if tg_mode:                          # tinkerglass: nothing to undo on the goggles; a -1 bridge ends with its client
        pass
    elif hooks is None:
        deadman.install(adb, active=lambda: deadman.session_active(deploy.SESSION), log=log_only)
    else:                                # train GUI K1: this thread (the window's session) feeds the keep-alive
        import threading
        deadman.install(adb, active=lambda: deadman.session_active(deploy.SESSION), log=log_only,
                        owner=threading.current_thread())
    if '--uninstall' in argv:            # remove our files from the goggles; the rest resets on power-off
        reach_service_mode(adb)
        say('Service mode is on. Removing the receiver files from the goggles...')
        try:
            deploy.uninstall(adb, log=say)
        except deploy.SelinuxWriteMismatch as e:
            if isinstance(e, getattr(deploy, 'SelinuxNoAnswer', ())):    # C5: the goggles went silent; no reflash list
                raise Fatal(f'Uninstall stopped for safety: {e}') from e
            import notices
            raise Fatal(f'Uninstall stopped for safety: {e}\n'
                        f'{notices.RECOVERY or "  Switch the goggles off and on."}') from e
        except deploy.TmpRefused as e:               # t3-c H8: the first upload refused; this run installed nothing
            raise Fatal(deploy.UNINSTALL_TMP_REFUSED_TEXT.format(summary=e.summary)) from e
        return
    if BUTTONS_FLAG in argv and tg_mode:
        log_only('goggles buttons: tinkerglass PC Display handles them (Back ends it, OK recenters); '
                 '--goggles-buttons has no effect')
    elif BUTTONS_FLAG in argv:          # lane b2: one calm line, stream start only
        import notices
        say(notices.BUTTONS_EXPERIMENTAL.replace('{issues}', ISSUES).rstrip())
        log_only('goggles buttons: on (--goggles-buttons, bridge -b)')
    stream_args = ['--source', 'desktop', '--keyframe-seconds', '1', '--headtrack', '--quiet']
    stream_args += options
    args = eyepiece_pc.parse_args(stream_args)
    args.play360_info = play360_info     # contract 15: the sender does not probe the file again
    FB['play360'] = bool(getattr(args, 'play360', None))   # d1.3: the 360 player reads the keys during its stream
    state = {'n': 0}
    if probe:                            # the sender runs in this process: GGL_LATPROBE_SESSION reaches it as set
        log_only('latency probe: stops %g s after the picture, run folder %s, session %s'
                 % (probe[0], probe[1], os.environ.get(LATPROBE_SESSION_ENV) or '(none: %s not set)'
                    % LATPROBE_SESSION_ENV))

    def on_stats(line):
        if flow_stats_line(line, state, log_only):
            return
        state['n'] += 1
        if deadman.stats_progress(line):      # t3-b: a stats line with a flat `shown` is not progress (#76)
            _progress()
        console_status(line, mark=False)
        if state['n'] % 10 == 1 or not plain_stats_line(line):   # d1.3: event lines always reach the log
            log_only(line, mark=False)

    def on_picture(capture, encoder, fps, stats):
        sampler_start()                  # d1.3: foreground sampler with the stream, memory only
        say()
        say('READY: the goggles are showing your screen (%d frames on their display so far).' % stats['shown'])
        if tg_mode:
            say(tinkerglass_mode.READY_STOP)
        else:
            say(READY_STOP_BUTTONS if BUTTONS_FLAG in argv else READY_STOP)
        say()
        log_only('picture confirmed: %s + %s at %d fps' % (capture, encoder, fps))
        if SIM_CAP_FLAG in argv and not state.get('sim_cap') and os.name == 'nt':
            state['sim_cap'] = sim_cap_start(fps, say, log_only)
        if probe and not state.get('probe_clock'):
            # contract 14: N s of picture from here; the sender's loop then ends with 'probe done' and returns
            # normally, so its on_stop and this main()'s finally do the same checked stop as Ctrl+C
            state['probe_clock'] = True
            args.latprobe_deadline = time.monotonic() + probe[0]
            log_only('latency probe: the picture is up, stopping in %g s' % probe[0])

    args.on_stats = on_stats
    args.on_picture = on_picture
    args.on_goggles_log = lambda line: log_only('[goggles] ' + line, mark=not deadman.in_picture_retry())
    args.on_progress = _progress                                         # quiet steps keep the keep-alive going
    def stop_once():
        """Contract 3 stop hook; also the launcher's own finally, so quitting never depends on the
        sender calling on_stop. Does nothing when nothing of ours runs and SELinux was not written."""
        if (deploy.SESSION.get('receiver_started') or deploy.SESSION.get('selinux_wrote')
                or deploy.SESSION.get('unrestorable')):
            FB['stop_open'] = True       # R2-m2 (b): a Ctrl+C inside the checked stop leaves it True
            FB['stop_doubt'] = ''        # 183-stopfix: the last stop decides (a lost-path stop before a reconnect too)
            ended = False                # False only while a Ctrl+C (BaseException) cuts the stop
            try:
                deploy.stop_receiver(adb, log=log_only,                # RECOVERY reaches the console
                                     warn=lambda text: stop_warn(deploy, text))
                ended = True
            except Exception as e:
                # 183-stopfix final review: an ordinary error ends the checked stop too. stop_open left True would make
                # the window skip every later interrupt of the run (LauncherCore.interrupt), e.g. after a lost-path stop
                # that failed (eyepiece_pc.run logs the hook's error and the rounds reconnect). Not "Stopped" either.
                ended = True
                FB['stop_doubt'] = 'the checked stop of the receiver failed: %s' % e
                raise
            finally:
                if ended:
                    FB['stop_doubt'] = FB['stop_doubt'] or deploy.SESSION.get('stop_doubt') or ''  # deploy's verdict
                    FB['stop_open'] = False

    args.on_stop = stop_once                                             # contract 3
    args.health_probe = lambda: deploy.read_health(adb)                  # contract 2
    try:
        if tg_mode:
            tinkerglass_rounds(argv, args, eyepiece_pc)
        elif hooks is None:
            stream_rounds(argv, adb, args, deploy, eyepiece_pc)
        else:
            hooks.stream(argv, adb, args, deploy, eyepiece_pc)   # the window: same rounds, its pushes chained
    finally:
        stop_once()
        sampler_stop()                   # d1.3: after the stop, never before it
        tg_end_lines(deploy, sys.exc_info()[1])   # 171 coexist C2b: E1/E2/R1 on every exit, Ctrl+C included
        if state.get('sim_cap'):
            sim_cap_stop(log_only, state['sim_cap'])
        # web360: the browser never outlives the program (a fatal error, --once or Back after a lost connection)
        eyepiece_pc.web360_stop(args)


def tinkerglass_wanted(argv):
    """True only for an explicit --tinkerglass (tinkerglass_mode.wanted: never next to an Eyepiece-path tool).
    Without the flag tinkerglass_mode, goggles_link and tg_usb are not imported, so no tinkerglass USB is opened."""
    if TINKERGLASS_FLAG not in argv:
        return False
    import tinkerglass_mode
    return tinkerglass_mode.wanted(argv)


def tinkerglass_rounds(argv, args, eyepiece_pc):
    """Stream to tinkerglass' PC Display until the user quits (docs/TINKERGLASS.md). Nothing is installed or
    changed on the goggles: each picture session asks tinkerglass to start the bridge (Launch, control 1) and
    ends it with Quit. Waits for the goggles in tinkerglass' USB mode, comes back after a pulled cable."""
    import deadman
    import goggles_link
    import tg_usb
    import tinkerglass_mode
    try:
        tcp = tg_usb.tcp_override()          # host tests only: a bridge on 127.0.0.1, never another host
    except tg_usb.TcpRefused as e:
        raise Fatal(str(e)) from None
    if tcp is not None:
        say('TG_PIPE_TCP is set: streaming to the PC Display bridge at %s:%d on this PC, not to the goggles.' % tcp)
    args.transport = 'tinkerglass'
    args.on_link_log = log_only
    args.health_probe = tinkerglass_mode.Health(log=say)    # contract 2 over the control link
    waiting_since = said_at = None
    first = True
    starts = left = 0       # review 39: Launches in a row with no picture (m2); ends with no word from status (m1)
    try:
        while True:
            park_if_deadman_stopping()
            set_phase('setup')
            found, why = tinkerglass_mode.present(log=log_only), ''
            if found:
                try:            # one device only (rule 3): the one in tinkerglass' USB mode, or the one --goggles names
                    device = tinkerglass_mode.choose()
                except tg_usb.TwoTinkerglass as e:
                    log_only('tinkerglass: %s' % e)
                    raise Fatal(str(e)) from None
                except OSError as e:          # the named goggles are not in that mode, or they just left
                    found, why = False, str(e)
            if not found:
                starts = left = 0          # the goggles left USB: whatever comes next is a new start
                now = time.monotonic()
                if waiting_since is None:
                    waiting_since = now
                if said_at is None or now - said_at >= tinkerglass_mode.WAIT_AGAIN_S:
                    say(tinkerglass_mode.WAIT_TEXT + ('\n  (%s)' % why if why else ''))
                    said_at = now
                _progress()
                time.sleep(1.0)
                continue
            goggles_link.use_device(device)   # control 1 and video are opened on this device only
            if device is not None:
                log_only('tinkerglass: using %s (%s)' % (device.name, device.key))
            if waiting_since is not None:
                say('The goggles are on USB in tinkerglass mode.')
            waiting_since = said_at = None
            if first:
                import device_profiles
                remember_device(device_profiles.lookup('zv902').name)   # contract 6, hook 2: Goggles 3 confirmed
                first = False
            say('tinkerglass is running on the goggles. Starting PC Display...')
            set_phase('stream')
            deadman.reset_stats_progress()
            goggles_link.new_round()
            try:
                eyepiece_pc.run(args, log=lambda text='': say(text, mark=not deadman.in_picture_retry()))
                return
            except eyepiece_pc.ReceiverRefused as e:
                raise Fatal('%s\n%s' % (e, tinkerglass_mode.REFUSED_HINT)) from e
            except eyepiece_pc.GogglesLost as e:
                if goggles_link.back_pressed():
                    say()
                    say(tinkerglass_mode.BACK_TEXT)
                    return
                if goggles_link.bridge_info() is not None:   # the picture was up: did the person leave it? (m1)
                    starts = 0
                    state = goggles_link.bridge_state()
                    log_only('tinkerglass: after the end, status says PC Display is %s' % (state or 'unknown'))
                    if state == 'gone':          # it ended on the goggles with the cable in: Back, its line lost
                        say()
                        say(tinkerglass_mode.LEFT_TEXT)
                        return
                    if state is None and tinkerglass_mode.present(log=log_only):
                        left += 1                # no answer, goggles still on USB: maybe Back; a limit, not a guess
                    else:
                        left = 0
                    if left >= tinkerglass_mode.LEFT_MAX:
                        say()
                        say(tinkerglass_mode.LEFT_MAX_TEXT % left)
                        return
                elif goggles_link.launch_sent():  # a Launch went out and no picture came (m2)
                    starts += 1
                say()
                say('The connection to PC Display on the goggles ended (%s).' % e)
                if 'not running' in str(e) or 'did not answer' in str(e):
                    say(tinkerglass_mode.NOT_RUNNING_HINT)
                if '--once' in argv or getattr(args, 'latprobe', 0):
                    return
                if starts >= tinkerglass_mode.START_MAX:   # no 4th Launch; main()'s finally ends as after Ctrl+C
                    raise Fatal(tinkerglass_mode.START_MAX_TEXT % (starts, e)) from None
                say('Leave this window open: the picture comes back by itself when the goggles are there again.')
                time.sleep(3)
            except eyepiece_pc.PictureStopped as e:
                raise Fatal(str(e))
            except eyepiece_pc.StreamError as e:
                if getattr(args, 'play360', None):
                    raise Fatal('%s\n  The 360 player stopped on this PC. Try another video file, or update the '
                                'graphics driver and run this program again.' % e)
                raise Fatal('%s\n  This PC could not encode the screen. Update the graphics driver and run this '
                            'program again.' % e)
    finally:
        goggles_link.close_control()     # control 1 is free for another PC app


SIM_CAP_FLAG = '--sim-cap'


def sim_cap_start(fps, say, log_only):
    """--sim-cap: the sims run at the stream's rate while the picture is up (an even step for every frame,
    #77). Their own values come back in main()'s finally and, when the window is closed, through deadman.
    Never raises and never waits (the sender's loop calls it): a failed cap leaves the stream as it was.
    Returns what sim_cap_stop() calls."""
    stop = None
    try:
        import simcaps
        stop = simcaps.start(log=say, fps=int(fps or simcaps.GOGGLES_FPS),
                             failed=lambda e: log_only('sim frame cap not set: %s' % e))
        import deadman
        dm = deadman.current()
        if dm is None:
            return stop

        def step():
            stop(log_only)

        def stop_and_forget(log):
            stop(log)
            dm.remove_before_exit(step)
        dm.add_before_exit(step)
        return stop_and_forget
    except Exception as e:  # noqa: BLE001
        log_only('sim frame cap not set: %s' % e)
        return stop or (lambda log: None)    # started already: its values still come back


def sim_cap_stop(log_only, stop):
    try:
        stop(log_only)
    except Exception as e:  # noqa: BLE001
        log_only('sim frame cap not put back: %s' % e)


def sim_cap_leftover():
    """A --sim-cap run that was killed left the pilot's frame limits changed: they come back at the next start, with
    the flag or without it (#77)."""
    if os.name != 'nt':
        return
    try:
        import simcaps
        simcaps.restore(log=say)
    except Exception as e:  # noqa: BLE001
        log_only('sim frame cap of an earlier run not put back: %s' % e)


TMP_REFUSED_LATER = ('  An earlier round of this run installed the receiver and changed SELinux; this round '
                     'added nothing.')


def pause_ask(argv, hooks=None):
    """171 coexist C2b: P1 for goggles whose Analog FPV (Permanent) session is decision C; deploy asks it after the
    reads, lock L held. `--pause-analog` is the console's yes (the P1 text is shown, then the pause); the window
    asks through its hooks (`ask_pause`); else None: deploy refuses B5 (zero writes)."""
    if PAUSE_ANALOG_FLAG in argv:
        def yes(text):
            say(text)
            say('%s was given: pausing Analog FPV until the goggles are switched off and on.' % PAUSE_ANALOG_FLAG)
            return True
        return yes
    ask = getattr(hooks, 'ask_pause', None) if hooks is not None else None
    return ask if callable(ask) else None


def tg_end_lines(deploy, pending=None):
    """171 coexist C2b: the end texts of a picture run (tg_coexist.end_lines: E1 after a pause, E2 for our permissive
    write while tinkerglass is installed, R1 when the O4 radio did not come back), said once on every exit. A line the
    pending problem text already carries is not repeated. Never raises (main()'s finally)."""
    try:
        session = getattr(deploy, 'SESSION', None)
        if not isinstance(session, dict):
            return []
        import tg_coexist
        said = str(pending or '')
        lines = [ln for ln in tg_coexist.end_lines(session) if ln not in said]
        for ln in lines:
            say(ln)
        return lines
    except Exception as e:  # noqa: BLE001
        log_only('end lines not said: %s' % e)
        return []


def tmp_refused_text(deploy, e, rounds):
    """d0 review m1: "this run installed nothing" only when this process installed nothing (round 1).
    171 coexist C2b: after this run paused Analog FPV (DONE_TG_PAUSED) the text ends with E1."""
    text = deploy.TMP_REFUSED_TEXT.format(summary=e.summary)
    if getattr(deploy, 'SESSION', {}).get('tg_paused'):
        import tg_coexist
        text += '\n  ' + tg_coexist.TEXTS['E1']
    if rounds <= 1:
        return text
    lines = [ln for ln in text.split('\n') if 'installed nothing' not in ln and 'were not touched' not in ln]
    lines.insert(1, TMP_REFUSED_LATER)
    return '\n'.join(lines)


# F7 (lead 37, report A-20261209-0007): the receiver ends at its start with "dispout: acquire VIDEO0 on vop 0: -1001
# (in use by live view?)"; the program installed it again and again, for ever. Nobody has confirmed the receiver's
# guess, so the words say what to try. gui/texts.py has the same sentence for the window's languages.
SCREEN_HELD_LINE = 'dispout: acquire VIDEO0 on vop'
SCREEN_HELD_MAX, SCREEN_HELD_S = 3, 60       # that many such ends in a row, each this soon after its start
SCREEN_HELD_HINT = ("It looks like the goggles' own video holds the screen. Switch the drone or the air unit off, or "
                    'leave the live view on the goggles.')
SCREEN_HELD_TEXT = ("It looks like the goggles' own video holds the screen, so the picture could not start.\n"
                    '  Switch the drone or the air unit off, or leave the live view on the goggles, then start again.')
# adb's words for goggles that left and came back under a new number in the middle of the setup
LEFT_IN_SETUP = 'no device with transport id'
# I5 (1.7.0): the round that ends the setup lost the goggles itself (gone from adb, or adb's words above). Said instead
# of that round's error, which then only says what the missing goggles did not answer ("firmware not supported" in
# A-20261207-0011). Why they go away is not known (triage-170 section 6), so no cause is named.
SETUP_LINK_LOST_TEXT = ('The goggles went away from this PC during setup, so the receiver was not installed.\n'
                        '  Plug the cable into a USB port on the PC itself (not a hub or the front panel), try another '
                        'USB-C cable,\n  switch the goggles off and on, then run this program again.')
# the count under it, and under any other setup failure of a run in which the goggles went away before
SETUP_LOST_LINE = '  The goggles went away from this PC during this setup (times: %d).'
# the last line of a failed setup; the firmware is named only when this run logged it (RUN_SEEN)
REPORT_FW_LINE = '  If it repeats, send us the report file named below - it has the firmware version.'
REPORT_LINE = '  If it repeats, send us the report file named below.'
RUN_SEEN = {'firmware': None}            # reach_service_mode: the firmware the goggles named over USB
# I1 (1.7.0, triage-170 section 6): connections that end soon after their start. Why they end is not known (a USB
# reset on the PC, the goggles leaving service mode, or one of our own steps), so the words name what to try, not a
# cause. The stop is checked at the start of the next round, after reach_service_mode: ADB is up then, so main()'s
# stop_once reaches the goggles (enforcing, /vendor read-only, our process gone) and nothing is installed again.
LINK_DROP_S = 120                        # a connection that ends this soon after its start is a short one
LINK_DROP_HINT_AT, LINK_DROP_MAX = 2, 5  # the hint at the 2nd short one in a row, the stop after the 5th
LINK_DROP_HINT = ('The connection to the goggles keeps ending soon after the start. Plug the cable into a USB port '
                  'on the PC itself (not a hub or the front panel), try another USB-C cable, and switch the goggles '
                  'off and on.')
LINK_DROP_TEXT = ('The connection to the goggles kept ending soon after the start, so this program stopped '
                  '(times in a row: %d).\n'
                  '  Plug the cable into a USB port on the PC itself (not a hub or the front panel), try another '
                  'USB-C cable,\n  switch the goggles off and on, then run this program again.')
# review-l1 m1 (lane 3): after the 5th short one the next round stops (Fatal(LINK_DROP_TEXT) after reach_service_mode),
# so the line under it no longer says the picture comes back by itself
LINK_DROP_LAST = ('Leave this window open: when the goggles are back, this program stops the receiver on them and '
                  'ends. It does not start the picture again.')
# 1.8.0 B-001 (10 reports up to 1.7.3; fw 01.00.1600, RTX 5060, ddagrab + NVENC 100 fps): the picture is confirmed,
# 10-26 s later the receiver logs `push_frame vop#0: -1001`, the goggles leave ADB and show their home screen, on every
# start. I1 (1.7.0) already stops after LINK_DROP_MAX short connections in a row, but it reconnected every 3 s, offered
# no "try again" and left nothing in the report. The pauses between those reconnects now grow.
# AN ESTIMATE, NOT A MEASUREMENT: nobody has timed how long such goggles need before a new install holds.
#   - 1st pause 3 s: the 1.7.0 pause, so a single drop reconnects exactly as before (same lines, same wait).
#   - then 10, 20, 30 s: docs/wip/t2-s-report.md read the drop 15-20 s after the stream start on fw 1600 (B-001 says
#     10-26 s) and on every start, so a fast pace only repeats the same cycle, each time a service-mode command and a
#     full install. 30 s = deploy_goggles3.WD_FINISH_S, the longest the clean stop waits for the goggles' watchdog
#     (its shortest own timer is 20 s, deadman.ALIVE_EVERY_S): by then the watchdog of the dropped round is done.
#   - the count stays LINK_DROP_MAX = 5 of 1.7.0: 4 reconnects with 63 s of pauses plus 5 setups, then the stop.
RECONNECT_PAUSES_S = (3, 10, 20, 30)     # before the 1st, 2nd, 3rd, 4th reconnect after short connections in a row
RECONNECT_WAIT_LINE = 'Connecting again in %d s (short connections in a row: %d of %d).'
# the console's "try again" key after that stop; the window asks the same with a Try again button (shell.html)
RETRY_PROMPT = 'Press R and then Enter to try again, or only Enter to go on: '
# run(): the stop of LINK_DROP_TEXT is the one end the console offers to start again (the goggles were stopped first)
LINK_DROP_STOP_PART = 'kept ending soon after the start, so this program stopped'
# the receiver's own error lines ("dispout: push_frame vop#0: -1001"): only the code goes to the report
DISPOUT_CODE = r'dispout\S*:.*?(-\d{1,6})\b'     # a pattern: this module imports re lazily (test_analog_runner)
# what the report file says about this run's reconnects (feedback group 2, technical; no names, no paths)
RECONNECT = {'count': 0, 'in_row': 0, 'last_code': None}
# B-001 (lead): after a stream the goggles may stay on their home screen (stock USB mode) and reach_service_mode sent
# 0x64 for ever. stream_rounds sets the limit 's' (deploy_goggles3.REACH_AGAIN_S) around the reach of a round after a
# stream; None = no limit (every other caller, and the stop round after LINK_DROP_LAST).
# review-39 F1 (lead): the clock runs only while the goggles are on USB and answer but stay out of service mode (that
# is B-001's hang): reach_clock() starts it at the first service-mode command of such a stretch ('at') and checks it
# before every later one. Goggles gone from USB, or on USB but silent (switched off, only charging), stop the clock:
# the wait is 1.7.3's, without a limit and without a count; when they answer again the clock starts from the beginning.
# 'until' (a time.monotonic value): the Goggles -> PC tab's Start (gui/recv/api.py) bounds the whole reach, whatever the
# goggles do (switched off but charging answers nothing, and the wait for them has no end); None for every other caller.
# 'cancel' (a threading.Event): the same tab's Stop or window close (G8 59c28050 F1); set, the reach ends at its next check.
# 'silent' (a threading.Event, review aba57bae #1): the same tab's goggles-off flag, set by reach_silent.
REACH_DEADLINE = {'at': None, 's': None, 'until': None, 'cancel': None, 'silent': None}
SERVICE_MODE_TIMEOUT_CODE = 'service_mode_timeout'     # the report's last code for such a round, never -1001
SERVICE_MODE_TIMEOUT_LINE = 'The goggles are on USB but did not go into service mode within %d s.'
# the stop when the last of LINK_DROP_MAX problems in a row was such a round: what happened and what helps (no cable)
SERVICE_MODE_STOP_TEXT = ('The goggles are on USB but did not go into service mode within %d s, so this program '
                          'stopped.\n  Switch the goggles off and on, then run this program again.')
SERVICE_MODE_STOP_PART = 'did not go into service mode within'     # run() and the window: this stop offers Try again


class ServiceModeTimeout(Fatal):
    """B-001: the goggles answered on USB for REACH_DEADLINE's limit without going into service mode; stream_rounds
    counts it with the short connections."""


class ServiceModeCancelled(Fatal):
    """G8 59c28050 F1: the Goggles -> PC tab's Stop (or the window close) came during its service-mode step; the reach
    ended at its next check (the top of a round, or just before the service-mode command), nothing more was sent."""


def reach_clock(on_usb):
    """review-39 F1: reach_service_mode's clock of REACH_DEADLINE. on_usb=True (the goggles answer on USB and the round
    is about to send the service-mode command): starts the clock, or raises ServiceModeTimeout once it has run out.
    on_usb=False (gone from USB, or silent): the clock stops; it starts again from zero. No limit set: a no-op."""
    s = REACH_DEADLINE.get('s')
    if s is None:
        return
    if not on_usb:
        REACH_DEADLINE['at'] = None
        return
    at = REACH_DEADLINE.get('at')
    if at is None:
        REACH_DEADLINE['at'] = time.monotonic() + s
    elif time.monotonic() >= at:
        raise ServiceModeTimeout(SERVICE_MODE_TIMEOUT_LINE % round(s))


def stamp(what):
    """I1: one run-log line with the seconds since the first stamp of this run (time.monotonic): every setup step,
    every service-mode command, every lost connection. Tells 'N s after the SELinux write' from 'N s after the
    picture started'. Never raises."""
    try:
        now = time.monotonic()
        t0 = RUN_SEEN.get('t0')
        if t0 is None:
            RUN_SEEN['t0'] = t0 = now
        log_only('[t+%.1f s] %s' % (now - t0, what))
    except Exception:  # noqa: BLE001 - evidence only
        pass


def stamped(log):
    """deploy's `log` with a stamp before each '[n/6]' step line; the line itself is unchanged."""
    def out(text=''):
        head = (text or '')[:5]
        if head[:1] == '[' and head[1:2].isdigit() and head[2:] == '/6]':     # '[n/6]', as deploy logs them
            stamp(text.split('...')[0])
        log(text)
    return out


def setup_lost_evidence(adb):
    """I2 (1.7.0): the run log gets what adb listed (the rows find_goggles() has just read: adb is not asked again),
    the adb programs on this PC and the interface ids of the goggles, once per run, when the goggles first went away
    during setup. Read-only, this PC only: nothing is sent to the goggles. Never raises."""
    try:
        import winpnp
        try:
            nodes = winpnp.list_goggles()
        except Exception as e:  # noqa: BLE001 - evidence only
            log_only('the goggles on USB could not be listed: %r' % e)
            nodes = []
        log_only('The goggles went away during setup; what adb and this PC show now:')
        adb_evidence(adb, winpnp, nodes, listed_rows=list((getattr(adb, 'seen', None) or {}).get('adb') or []))
    except Exception as e:  # noqa: BLE001 - evidence only, the setup goes on as before
        log_only('the state after the goggles went away could not be read: %r' % e)


def watch_screen(args, seen):
    """F7: seen['held'] = the receiver said it could not take the screen, seen['up'] = the picture was confirmed.
    Chains the callbacks `args` already has; reads only."""
    base_log, base_pic = getattr(args, 'on_goggles_log', None), getattr(args, 'on_picture', None)

    def on_goggles_log(line):
        if SCREEN_HELD_LINE in line:
            seen['held'] = True
        import re
        code = re.search(DISPOUT_CODE, line or '')
        if code:
            seen['code'] = code.group(1)       # 1.8.0 B-001: the last error code of this connection, for the report
        if base_log is not None:
            base_log(line)

    def on_picture(*a, **k):
        seen['up'] = True
        if base_pic is not None:
            base_pic(*a, **k)

    try:
        args.on_goggles_log, args.on_picture = on_goggles_log, on_picture
    except AttributeError:               # a stand-in without attributes takes no callbacks
        pass


def screen_held(adb, seen, seconds):
    """One end of F7: the receiver named the screen, soon after its start, with no picture before it, and the goggles
    are still there over adb (a pulled cable or goggles switched off is another thing). Read-only."""
    if not seen.get('held') or seen.get('up') or seconds > SCREEN_HELD_S:
        return False
    try:
        return bool(adb.find_goggles())
    except Exception:  # noqa: BLE001 - doubt is never counted
        return False


def reconnect_pause(dropped):
    """B-001: seconds before the next round; 1.7.0's 3 s unless short connections came in a row (RECONNECT_PAUSES_S)."""
    if dropped < 1:
        return RECONNECT_PAUSES_S[0]
    return RECONNECT_PAUSES_S[min(dropped, len(RECONNECT_PAUSES_S)) - 1]


def drop_code(seen, err):
    """B-001: the code the report keeps for a lost connection: the receiver's last error code of that connection
    ('-1001'), else the connection's own cause in plain words ('connection closed'); never a path, name or number of
    the PC. None when neither is plain."""
    import re
    code = seen.get('code')
    if code:
        return code
    cause = str(getattr(err, 'cause', None) or '')
    return cause if re.fullmatch(r'[a-z][a-z ]{0,39}', cause) else None


def reconnect_facts():
    """B-001: the report's technical facts about this run's automatic reconnects; empty when there were none."""
    if not RECONNECT.get('count') and not RECONNECT.get('last_code'):
        return {}
    return {'reconnects': int(RECONNECT.get('count') or 0), 'reconnectsInRow': int(RECONNECT.get('in_row') or 0),
            'reconnectLastCode': RECONNECT.get('last_code') or ''}


def deploy_limit_s():
    """B-001: deploy_goggles3.REACH_AGAIN_S (the reasons are next to WD_FINISH_S there)."""
    import deploy_goggles3
    return deploy_goggles3.REACH_AGAIN_S


REACH_STOPPED_TEXT = 'Stop came during the service-mode step; nothing more was sent to the goggles.'


def reach_stopped():
    """REACH_DEADLINE 'cancel' set (the Goggles -> PC tab's Stop): ServiceModeCancelled; else a no-op. reach_total
    checks it too; alone after detect() (review 3ef20ed0 #2), where the time limit keeps its old checks."""
    cancel = REACH_DEADLINE.get('cancel')
    if cancel is not None and cancel.is_set():
        raise ServiceModeCancelled(REACH_STOPPED_TEXT)


# The Goggles -> PC tab shows the first line of the reach's end as its reason (gui/recv/api.py, rx_msg_fallback {why}).
# Lead 39, 19.12 (B1): goggles on USB that do not answer get the same words as the reach loop's silent branch.
REACH_SILENT_TEXT = ('the goggles are on USB but silent for %d s: most likely switched off, only charging; '
                     'switch them on (if they are on, switch them off and on again)')


def reach_silent(on):
    """review aba57bae #1: the Goggles -> PC tab's goggles-off flag (REACH_DEADLINE 'silent'). Set when the reach loop's
    own silent detection is sure: on USB, no answer to detect() for SILENT_HINT_S, the moment the console says "most
    likely they are switched off and only charging". Cleared when the goggles answer or leave USB. The tab shows
    rx_msg_goggles_off while it is set and, when the step ends with it set, takes no USB network path and raises no
    prompt. Not set (every caller but that tab's Start): a no-op."""
    flag = REACH_DEADLINE.get('silent')
    if flag is not None:
        flag.set() if on else flag.clear()


def reach_total(silent_since=None):
    """REACH_DEADLINE 'until' passed: ServiceModeTimeout at the top of the next round of reach_service_mode, whatever
    the goggles do; its 'cancel' set (the tab's Stop): ServiceModeCancelled. Also checked just before the service-mode
    command, so neither a Stop nor the end of the time limit is followed by one. Not set (every caller but the Goggles
    -> PC tab's Start): a no-op. `silent_since`: the reach loop's own silent detection (on USB, no answer to detect(),
    the branch that tells the console "most likely switched off and only charging"); set, the timeout says that."""
    reach_stopped()
    until = REACH_DEADLINE.get('until')
    if until is not None and time.monotonic() >= until:
        if silent_since is not None:
            raise ServiceModeTimeout(REACH_SILENT_TEXT % max(0, time.monotonic() - silent_since))
        raise ServiceModeTimeout('Service mode was not reached within the time this step allows.')


def reach_within(adb, rounds, bridge_kw, limit_s, total_s=None, cancel=None, silent=None):
    """reach_service_mode as before; with `limit_s` (a round after a stream) it ends with ServiceModeTimeout once the
    goggles answered that long on USB without going into service mode (reach_clock). With `total_s` (the Goggles -> PC
    tab's Start) the whole call ends with ServiceModeTimeout after that many seconds (reach_total); with `cancel` (the
    same tab's Stop, a threading.Event) it ends with ServiceModeCancelled at the next check once the event is set; with
    `silent` (that tab's goggles-off flag, a threading.Event) reach_silent sets and clears it. The limits never outlive
    this call, so no other caller of reach_service_mode ever sees them."""
    REACH_DEADLINE.update(at=None, s=limit_s, until=None if total_s is None else time.monotonic() + total_s,
                          cancel=cancel, silent=silent)
    try:
        reach_service_mode(adb, first=(rounds == 1), **bridge_kw)
    finally:
        REACH_DEADLINE.update(at=None, s=None, until=None, cancel=None, silent=None)


PARK_STEP_S = 0.2                        # 182-stopreconnect: a pause of stream_rounds looks at the park point this often


def parked_sleep(park, seconds, hooks=None, step_s=PARK_STEP_S):
    """182-stopreconnect (G8 train T1): a pause of the reconnect loop. The window (hooks): the park point between
    slices of at most step_s, so a Stop during the pause ends it within step_s even when the stop's one Ctrl+C was
    lost earlier in the round (the window's park raises KeyboardInterrupt once its stop began). The console: one
    sleep as before (its Ctrl+C is a signal to the main thread and wakes that sleep)."""
    if hooks is None:
        time.sleep(seconds)
        return
    n = max(1, int(math.ceil(seconds / step_s)))
    for _ in range(n):
        park()
        time.sleep(seconds / n)
    park()


def stream_rounds(argv, adb, args, deploy, eyepiece_pc, hooks=None):
    """Deploy and stream until the user quits; redeploys after the goggles come back. `hooks` (the program
    window's, see Hooks) takes the park points; None = the console."""
    park = park_if_deadman_stopping if hooks is None else hooks.park
    rounds = 0
    lost = 0                             # I5: setup rounds that ended with the goggles gone (said with the end)
    # review M1: the window runs main() again in this process for every Start; this run's firmware and stamp clock
    RUN_SEEN.update(firmware=None, t0=None)
    RECONNECT.update(count=0, in_row=0, last_code=None)    # B-001: this run's reconnects only
    held, seen = 0, {}                   # F7: ends in a row with the goggles' screen taken
    dropped, hinted = 0, False           # I1: short connections in a row (screen not held); the hint said once
    watch_screen(args, seen)
    buttons = BUTTONS_FLAG in argv       # without it: bridge without -b, Back never ends the program (as 1.3.0)
    dlog = stamped(log_only)             # I1: a stamp before each setup step
    # review 3 M1: the flag of main()'s argv (the window passes it in its options, not in sys.argv) reaches the
    # refusal texts; a run without it calls reach_service_mode exactly as before
    bridge_kw = {'bridge_run': True} if bridge_run_of(argv) else {}
    ask = pause_ask(argv, hooks)         # 171 coexist C2b: P1; None = deploy refuses B5 on an Analog FPV session
    ask_kw = {'ask': ask} if ask is not None else {}
    streamed = False                     # B-001: a stream ran in this run; later reaches get REACH_AGAIN_S
    while True:
        park()                           # review 21 m1: no new round after dead-man fired (only --web360 sets it)
        rounds += 1
        set_phase('setup')               # d1.3: R previews the log; a key never marks during setup
        # review-39 F1: the round after LINK_DROP_LAST only reaches the goggles for the stop it promised (I1): no limit,
        # as in 1.7.3, so main()'s stop_once finds them over ADB whenever they come back
        limit = deploy_limit_s() if streamed and dropped < LINK_DROP_MAX else None
        try:
            # review of b99dae91 item 3: the window's stop ends the service-mode wait at its next check (no time
            # limit there in the first round and after LINK_DROP_MAX); the console has no such event (None)
            reach_within(adb, rounds, bridge_kw, limit, cancel=getattr(hooks, 'reach_cancel', None))
        except ServiceModeCancelled:
            park()                       # the window's park: KeyboardInterrupt (= console Ctrl+C), a clean stop
            raise
        except ServiceModeTimeout as e:  # B-001: counted with the short connections: the same pauses, limit, dialog
            dropped = min(dropped + 1, LINK_DROP_MAX)
            RECONNECT.update(in_row=dropped, last_code=SERVICE_MODE_TIMEOUT_CODE)
            stamp('service mode did not come back')
            say(str(e))
            if dropped >= LINK_DROP_MAX:     # F1: its own words; no "kept ending soon after the start", no cable
                log_only('short connections in a row: %d; last code: %s; stop' % (dropped, SERVICE_MODE_TIMEOUT_CODE))
                raise Fatal(SERVICE_MODE_STOP_TEXT % round(limit)) from None
            pause = reconnect_pause(dropped)
            RECONNECT['count'] += 1
            log_only('reconnect %d (short connections in a row: %d, last code: %s), pause %d s'
                     % (RECONNECT['count'], dropped, SERVICE_MODE_TIMEOUT_CODE, pause))
            if dropped >= 2:
                say(RECONNECT_WAIT_LINE % (pause, dropped, LINK_DROP_MAX))
            parked_sleep(park, pause, hooks)
            continue
        park()                           # 182-stopreconnect: a Stop during the reach starts no install
        if dropped >= LINK_DROP_MAX:     # I1: ADB is up again here, so main()'s stop_once reaches the goggles
            log_only('short connections in a row: %d; no new install' % dropped)
            raise Fatal(LINK_DROP_TEXT % dropped)
        if rounds == 1:
            import device_profiles
            remember_device(device_profiles.lookup('zv902').name)   # contract 6, hook 2: Goggles 3 confirmed
        say('Service mode is on. Installing the receiver in the goggles...')
        try:
            if buttons:
                deploy.deploy(adb, log=dlog, warn=say, buttons=True, **ask_kw)
            else:
                deploy.deploy(adb, log=dlog, warn=say, **ask_kw)        # the 1.3.0 call (+ P1's answer, C2b)
        except deploy.SelinuxWriteMismatch as e:     # never retried: no second /dev/mem write
            also = '\n' + SETUP_LOST_LINE % lost if lost else ''
            # C5 (review B1): the subclass is checked inside, so deploy fakes without SelinuxNoAnswer still work
            if isinstance(e, getattr(deploy, 'SelinuxNoAnswer', ())):    # the goggles went silent; no reflash list
                raise Fatal(f'Setting up the receiver stopped for safety: {e}{also}') from e
            import notices
            raise Fatal(f'Setting up the receiver stopped for safety: {e}{also}\n'
                        f'{notices.RECOVERY or "  Switch the goggles off and on."}') from e
        except deploy.TmpRefused as e:               # t3-c H8: never retried (no second read set); stop_once runs
            raise Fatal(tmp_refused_text(deploy, e, rounds)) from e
        except getattr(deploy, 'TgRefused', ()) as e:    # 171 coexist: zero writes, terminal, never retried
            log_only('tinkerglass refusal %s in round %d' % (getattr(e, 'code', '?'), rounds))
            raise Fatal(str(e)) from e
        except (RuntimeError, SystemExit) as e:
            park()                       # review 21 m1: no adb query after dead-man fired
            # Asked first, also for F7's case: find_goggles() ties adb to the number the goggles have now, and a stop
            # (Ctrl+C) in the wait below sets them back through it; tied to the old number the stop reaches nothing.
            gone = not adb.find_goggles()
            # F7: goggles that left and are back already under another adb number went away, too
            if gone or LEFT_IN_SETUP in str(e):
                lost += 1
                stamp('the goggles went away during setup')
                if lost == 1:
                    setup_lost_evidence(adb)     # I2: before the first 'Starting over', once per run
                if rounds < 5:
                    held = 0
                    say('The goggles went away during setup. Starting over...')
                    parked_sleep(park, 2, hooks)
                    continue
                # I5: this round lost the goggles too; its error only says what they did not answer
                log_only('the last setup round ended with: %s' % e)
                raise Fatal('%s\n%s' % (SETUP_LINK_LOST_TEXT, SETUP_LOST_LINE % lost)) from e
            again = ('' if str(e) == getattr(deploy, 'GOGGLES_SILENT_TEXT', None) else  # C5: says the power cycle
                     '  Switch the goggles off and on, connect them again and run this program again.\n')
            also = SETUP_LOST_LINE % lost + '\n' if lost else ''    # I5: the goggles stayed this time, not before
            raise Fatal('Setting up the receiver in the goggles failed: %s\n%s%s%s' % (
                e, also, again, REPORT_FW_LINE if RUN_SEEN['firmware'] else REPORT_LINE))
        # 182-stopreconnect (G8 train T1): a Stop that came during this install starts no stream; main()'s finally
        # (stop_once) stops the receiver this round just started, even when the stop's one Ctrl+C was lost in it
        park()
        if buttons and rounds > 1:       # the cable came back: the new bridge took the buttons again
            say('The receiver on the goggles holds the goggles buttons again (--goggles-buttons).')
        say('Receiver is running. Starting the picture...')
        stamp('receiver running')
        set_phase('stream')              # d1.3: a key now only marks the log (c)
        import deadman
        deadman.reset_stats_progress()   # t3-b r3 R1: a run that ended in RETRY does not leave RETRY to this one
        seen.update(held=False, up=False, code=None)
        started = time.monotonic()
        try:
            eyepiece_pc.run(args, log=lambda text='': say(text, mark=not deadman.in_picture_retry()))
            return
        except eyepiece_pc.GogglesLost as e:
            park()                       # review 21 m1: no back-stop adb check after dead-man fired
            if buttons and ended_on_goggles(deploy, adb):   # contract 2: Back on the goggles = a normal stop
                import notices
                say()
                say((getattr(notices, 'BACK_STOPPED', '') or BACK_STOPPED_TEXT).rstrip())
                return                                   # main()'s finally: stop_once() does the checked stop
            seconds = time.monotonic() - started
            streamed = True
            stamp('the connection ended after %.1f s' % seconds)
            say()
            say('The connection to the goggles ended (%s).' % e)
            if '--once' in argv or getattr(args, 'latprobe', 0):   # a probe never measures a second connection
                return
            was_held = screen_held(adb, seen, seconds)
            held = held + 1 if was_held else 0
            if held >= SCREEN_HELD_MAX:  # no 4th install; main()'s finally does the same checked stop as Ctrl+C
                raise Fatal(SCREEN_HELD_TEXT) from None
            if held == 1:
                say(SCREEN_HELD_HINT)
            if not was_held:             # I1: F7's ends have their own count; a long connection starts it again
                dropped = dropped + 1 if seconds < LINK_DROP_S else 0
            RECONNECT.update(in_row=dropped, last_code=drop_code(seen, e))
            if dropped >= LINK_DROP_HINT_AT and not hinted:
                hinted = True
                say(LINK_DROP_HINT)
            if dropped >= LINK_DROP_MAX:     # no reconnect: the next round only reaches the goggles for the stop
                log_only('short connections in a row: %d; last code: %s; no reconnect'
                         % (dropped, RECONNECT['last_code'] or 'none'))
                say(LINK_DROP_LAST)
                parked_sleep(park, RECONNECT_PAUSES_S[0], hooks)
                continue
            pause = reconnect_pause(dropped)
            RECONNECT['count'] += 1
            log_only('reconnect %d (short connections in a row: %d, last code: %s), pause %d s'
                     % (RECONNECT['count'], dropped, RECONNECT['last_code'] or 'none', pause))
            say('Leave this window open: the picture comes back by itself when the goggles are there again.')
            if dropped >= 2:                 # B-001: a single drop says and waits as in 1.7.0
                say(RECONNECT_WAIT_LINE % (pause, dropped, LINK_DROP_MAX))
            parked_sleep(park, pause, hooks)
        except eyepiece_pc.PictureStopped as e:   # t3-b (#76): measured: the goggles stopped showing frames
            raise Fatal(str(e))                   # no "could not encode", no reconnect, no redeploy; stop_once runs
        except eyepiece_pc.StreamError as e:
            if getattr(args, 'play360', None):     # review t5a-s5 m4: the 360 player's own failure text
                raise Fatal('%s\n  The 360 player stopped on this PC. Try another video file, or update the graphics driver and run this program again.'
                            % e)
            raise Fatal('%s\n  This PC could not encode the screen. Update the graphics driver and run this '
                        'program again.' % e)


def _owns_console():
    """True when this program got its own console window (double-click), not a terminal."""
    if os.name != 'nt':
        return False
    try:
        import ctypes
        buf = (ctypes.c_uint * 8)()
        n = ctypes.windll.kernel32.GetConsoleProcessList(buf, 8)
        # a frozen onefile build runs as bootloader + child, both on the console
        return 0 < n <= (2 if getattr(sys, 'frozen', False) else 1)
    except Exception:  # noqa: BLE001
        return False


def _analog_run_live():
    """True while an analog step of this PC still runs (its journal, gui/analog_runner.py) or when that cannot be
    asked: its adb must not lose the server in the middle of a write to the goggles (1.7.1 spec A0 "Journal").
    171 coexist kill-server rule: also True while lock L names a live owner that is not this process (an analog CLI
    run by hand, the panel), read-only."""
    try:
        import tg_coexist
        if tg_coexist.LOCK.other_live():
            return True
    except Exception:  # noqa: BLE001
        return True
    try:
        from gui import analog_runner
        return analog_runner.journal_live() is not None
    except Exception:  # noqa: BLE001
        return True


ANALOG_GATE_TEXTS = {   # review 7f: the console PC screen asks the Analog FPV panel's gate too (gui/analog.py)
    # 1.8.1: Keep on N3 / Goggles 2: no record gives a way to pause it there, so --pause-analog does not pass it either
    'keep_model': 'Analog FPV (Keep) is installed on these goggles, and this program cannot pause it on this model yet, '
                  'so the PC screen did not start. Remove Analog FPV in the Analog FPV panel of the program window '
                  'first; you can Keep it again later.',
    'after_try': 'Analog FPV may still run on the goggles. Switch the goggles off and on (or press End in Analog FPV '
                 'in the program window), then press Check my goggles and start again.',
    # 172 item 2 follow-up (lead 38): name the way forward for a Keep owner, never "press Remove"
    'keep': 'Analog FPV stays installed on these goggles (Keep). To use them as a PC screen now, run the same command '
            'again with %s: Analog FPV pauses until you switch the goggles off, then comes back by itself.'
            % PAUSE_ANALOG_FLAG,
    'power_cycle': 'Analog FPV may still run on the goggles until they are switched off. Switch the goggles off and '
                   'on, then press Check my goggles in Analog FPV in the program window and start again.',
    # 172-c m4: with the flag given, 'keep' is left only for facts that cannot be read: never ask for the flag again
    'facts_unreadable': 'This program could not read what it saved about Analog FPV on the goggles (panel-state.json '
                        'in its data folder may be in use or damaged), so the PC screen did not start. Start it from '
                        'the program window instead: the window reads the goggles itself and asks before it pauses '
                        'Analog FPV.',
}
ANALOG_BUSY_CLI_TEXT = 'The Analog FPV panel is using the goggles. Start again when it is done.'


def analog_gate(bus=None, pause_ok=False):
    """gui/analog.py pc_screen_gate(bus) for the PC screen of this process: None, or why it must not start
    ('analog_busy', 'after_try', 'keep', 'power_cycle'). `bus`: the --goggles bus name (D2 key; None: unknown, every
    stored fact blocks). It reads the panel's facts also with no window. A build without the panel has nothing to
    wait for; a gate that cannot be asked keeps the goggles to the panel. `pause_ok` (172 item 2): the person's yes to
    P1 given on the console (PAUSE_ANALOG_FLAG): a Keep fact no longer refuses; a Try, a power-cycle fact and facts
    that cannot be read still do (gui/analog.py keep_gate)."""
    try:
        from gui import analog
    except ImportError:
        return None
    try:
        return analog.pc_screen_gate(bus, pause_ok=True) if pause_ok is True else analog.pc_screen_gate(bus)
    except Exception:  # noqa: BLE001
        return 'analog_busy'


def start_gate(argv):
    """The PC screen's analog gate for this start (review 7f): bus from --goggles (D2 key, else unknown); 172 item 2:
    `--cli --pause-analog` is the console's yes to P1 (deploy pauses Analog FPV until the next power-off), so it passes
    a Keep fact. The window never passes the flag (gui/stream.py run_session refuses it; the window asks P1 itself)."""
    argv = list(argv or [])
    bus = argv[argv.index('--goggles') + 1] if '--goggles' in argv[:-1] else None
    if PAUSE_ANALOG_FLAG in argv:
        gate = analog_gate(bus, pause_ok=True)
        return 'facts_unreadable' if gate == 'keep' else gate     # 172-c m4: the yes passes every readable Keep fact
    return analog_gate(bus)


def _stop_bundled_adb():
    """Stop the adb server that runs from this build's own temp folder, if any.

    Left running, it keeps that folder (bundled ffmpeg, adb: ~150 MB) from being removed at exit.
    An adb server the user started from elsewhere is left alone. Skipped while an analog step runs (also on the
    window's exit path, gui/host.py).
    """
    base = getattr(sys, '_MEIPASS', None)
    if not base:
        return
    adb = os.path.join(base, 'adb.exe')
    if not os.path.isfile(adb):
        return
    if _analog_run_live():
        return
    try:
        import winpnp
        mine = [pid for pid, name in winpnp._processes()
                if name.lower() == 'adb.exe' and winpnp._process_path(pid).lower().startswith(base.lower())]
        if mine:
            subprocess.run([adb, 'kill-server'], capture_output=True, timeout=15)
    except Exception:  # noqa: BLE001
        pass


# ---------------------------------------------------------------------------------------------
# Report a problem straight from the program (lane t3-d, d1.3; core in orchestrator/feedback.py)
# ---------------------------------------------------------------------------------------------

OFFER_ERROR = 'Something went wrong. Press R to see what a report would contain, or Enter to close.'
OFFER_TROUBLE = ('This run had trouble (%s). Press R to see what a report would contain, or Enter to close.')
UNCLEAN_LINE = {'unclean': 'The last run did not end cleanly.', 'trouble': 'The last run had trouble.'}
UNCLEAN_TAIL = ' Press R now to see what a report about it would contain; nothing is sent unless you press S.'
OFFER_KEYS = 'Keys: 1-5 tick or untick a group, N add a note or an e-mail, S send, Enter close.'
KEYS_EARLY = 'Keys: 1-4 tick or untick a group, S send, R show it again. The program goes on meanwhile.'
# 1.8.0 (owner 17.12): the e-mail is required for S, as for the window's Send; the kept one (feedback.load_contact,
# report-contact.json beside settings.json) is filled in at R. Console lines never name the address (a prompt of
# input() goes through the Tee into the run log).
CONTACT_GIVEN = 'E-mail: given (group 5). We use it only to answer you about this report and its fix.'
CONTACT_MISSING = 'E-mail: required. S sends nothing without a valid e-mail in group 5.'
CONTACT_NEEDED = ('Not sent: the report needs your e-mail (name@example.com) in group 5. Press N to write it; '
                  'we use it only to answer you about this report and its fix.')
CONTACT_NEEDED_EARLY = ('Not sent: the report needs your e-mail and none is kept on this PC yet. Write it once with N '
                        'in a report the program offers after a run, or in the window (Report a problem); '
                        'it is kept for your next report.')
CONTACT_PROMPT = 'E-mail (required): '
CONTACT_PROMPT_KEPT = 'E-mail (required; Enter keeps the one you gave before, - deletes it): '
CONTACT_DELETED = ('The kept e-mail is deleted from this PC: from the settings and from the saved copies of reports. '
                   'Reports not sent yet still go out with it.')
CONTACT_TOO_LONG = ('Not taken: the e-mail is longer than 200 characters, and a shortened one could reach someone '
                    'else. Press N to write it again.')
REPORT_URL = ''          # '' = feedback.ENDPOINT; tests set a local address
FB = {'phase': 'setup', 'state': None, 'prev': None, 'keys': None, 'sampler': None, 'samples': [], 'report': None,
      'play360': False, 'receiver_left': False, 'stop_unfinished': False, 'stop_open': False, 'adb': None,
      'end_state': None, 'stop_doubt': ''}


def set_phase(phase):
    """ADV-19 B3: `setup` / `stream` / `ended`; the key thread and (d2) the goggles reads follow it."""
    FB['phase'] = phase
    fb = sys.modules.get('feedback')
    if fb is not None:
        fb.PHASE = phase


def _console(text=''):
    """Window only, never the run log: report summaries name group 4 values, which must not reach group 1."""
    out = LOG['console'] or sys.stdout
    try:
        out.write(text + '\n')
        out.flush()
    except Exception:  # noqa: BLE001
        pass


def _stdin_is_console():
    if os.name != 'nt':
        return False
    try:
        import ctypes
        k = ctypes.windll.kernel32
        mode = ctypes.c_uint32()
        return bool(k.GetConsoleMode(k.GetStdHandle(-10), ctypes.byref(mode)))
    except Exception:  # noqa: BLE001
        return False


def _open_file(path):
    try:
        os.startfile(str(path))           # Notepad or the person's text viewer
    except Exception:  # noqa: BLE001
        _console('Open it with any text editor: %s' % path)


class KeyReader:
    """ADV-19 B1: keys without taking Ctrl+C away. Polls `kbhit()` every 0.1 s and calls `getwch()` only when a key
    waits (a thread parked in `getwch` turns off processed input: Ctrl+C would arrive as '\\x03' and stop nothing).
    A '\\x03' read anyway is handed to the main thread as KeyboardInterrupt. No thread without a console stdin."""
    POLL_S = 0.1

    def __init__(self, on_key, kb=None, interrupt=None, active=lambda: True):
        import _thread
        import threading
        self.on_key, self.kb, self.active = on_key, kb, active
        self.interrupt = interrupt or _thread.interrupt_main
        self.stop_event = threading.Event()
        self.thread = None

    def start(self):
        if self.kb is None:
            if not _stdin_is_console():
                return False
            import msvcrt
            self.kb = msvcrt
        import threading
        self.thread = threading.Thread(target=self.loop, name='shramko-keys', daemon=True)
        self.thread.start()
        return True

    def loop(self):
        while not self.stop_event.is_set():
            try:
                if not self.active() or not self.kb.kbhit():
                    self.stop_event.wait(self.POLL_S)
                    continue
                ch = self.kb.getwch()
                if ch in ('\x00', '\xe0') and self.kb.kbhit():
                    self.kb.getwch()             # second half of an arrow or function key
                    continue
            except Exception:  # noqa: BLE001
                return
            if ch == '\x03':
                if FB.get('phase') != 'ended':
                    self.interrupt()
                continue
            try:
                self.on_key(ch)
            except Exception:  # noqa: BLE001
                pass

    def stop(self, timeout=0.5):
        self.stop_event.set()
        if self.thread is not None:
            self.thread.join(timeout)


def report_build(trigger, log_path, exit_class='', argv=None):
    """A feedback.Report on a run log; log lines only, no goggles read (d2 adds them in run() after main()).
    `argv`: the options the report records; None = this process's command line (the console). The program window
    passes the session's options (its own command line is `--gui`)."""
    import feedback
    rows = []
    try:
        import timeline
        tl = timeline.build(feedback.read_log_lines(log_path))
        rows = tl['intervals'] + tl['events']
    except Exception:  # noqa: BLE001
        pass
    samples = list(FB['samples'] or ())
    sampler = FB['sampler']
    if sampler is not None and not samples:
        samples = sampler.snapshot()
    facts, fg = {}, []
    if samples:
        import foreground
        s = foreground.summarise(samples)
        facts = {'displayModes': s['modes'], 'gpuTempMaxC': s['gpu_temp_max_c'], 'gpuLoadMaxPct': s['gpu_load_max_pct']}
        fg = [{'t': '' if x.get('t_s') is None else '%.0f' % x['t_s'], 'exe': x.get('exe') or '',
               'fullscreen': x.get('fullscreen')} for x in samples]
    if exit_class != 'previous run':
        facts.update(reconnect_facts())          # B-001: automatic reconnects of this run and the last code
    es = FB.get('end_state') if exit_class != 'previous run' else None     # d2: this run's reads only
    goggles = dict(es['goggles'], endState=es['status']) if es else None
    bundle = feedback.collect(log_path, trigger, release=__version__, run_state=FB['state'], prev=FB['prev'],
                              argv=sys.argv[1:] if argv is None else [str(a) for a in argv],
                              exit_class=exit_class, timeline=rows, facts=facts, foreground=fg, goggles=goggles,
                              watchdog=es['watchdog'] if es else None)
    return feedback.Report(bundle)


def report_show(rep, keys=OFFER_KEYS):
    """Every change writes a NEW preview file and opens it (ADV-19 M6); the window shows what S sends."""
    import feedback
    path = rep.write_preview()
    _console()
    for line in rep.console_lines():
        _console(line)
    _console('The exact text is in this file (it opens now): %s' % path)
    _console('S sends exactly this file, SHA-256 %s' % feedback.sha256(path.read_bytes()))
    _console(CONTACT_GIVEN if feedback.ready_contact(path.read_bytes()) else CONTACT_MISSING)
    _console(keys)
    _open_file(path)


def report_with_kept_contact(rep):
    """R in the console: the e-mail kept from the last report is filled in (group 5 with it), as in the window."""
    import feedback
    kept = feedback.load_contact()
    if kept and not rep.contact:
        rep.set_note(rep.note, kept)
    return rep


def ask_contact(rep):
    """N in the console: the purpose line, then the e-mail. With one given before, Enter keeps it and `-` deletes the
    kept one (an empty answer never deletes it silently). Returns the e-mail for Report.set_note."""
    import feedback
    _console(feedback.CONTACT_WHY)
    before = rep.contact or feedback.load_contact()
    typed = input(CONTACT_PROMPT_KEPT if before else CONTACT_PROMPT).strip()
    if len(typed) > feedback.CONTACT_MAX:
        _console(CONTACT_TOO_LONG)        # lead 39 (F9): refused, never cut; the report keeps what it had
        return rep.contact
    if not before:
        return typed
    if typed == '-':
        feedback.save_contact('')
        feedback.scrub_previews(before, getattr(rep, 'base', None))   # F3: and from the saved copies on this PC
        _console(CONTACT_DELETED)
        return ''
    return typed or before


def console_send(rep, early=False):
    """S in the console: only a body with a valid e-mail in group 5 goes (else one line, nothing sent); that e-mail is
    kept for the next report. True when report_send() ran."""
    import feedback
    try:
        contact = feedback.ready_contact(Path(rep.last_path).read_bytes())
    except OSError:
        contact = ''
    if not contact:
        _console(CONTACT_NEEDED_EARLY if early else CONTACT_NEEDED)
        return False
    feedback.save_contact(contact)
    report_send(rep)
    return True


def report_send(rep):
    import feedback
    res = feedback.send(rep.last_path, release=__version__, url=REPORT_URL or feedback.ENDPOINT,
                        test=os.environ.get('SHRAMKO_REPORT_TEST') == '1', log=lambda s: log_only(s, mark=False))
    _console(res.text)
    return res


def on_key(ch):
    """Key thread (c): during a stream a key only marks the log; before a stream R opens the preview."""
    if FB.get('phase') == 'stream':
        stamp = time.strftime('%H:%M:%S')
        log_only('user mark %s' % stamp, mark=False)          # nothing goes to the goggles; the stream is untouched
        _console('\nNoted (user mark %s). The picture goes on; a report at the end shows this moment.' % stamp)
        return
    if FB.get('phase') != 'setup' or not LOG['path']:
        return
    c = ch.lower()
    rep = FB['report']
    if c == 'r':
        prev = FB['prev']
        rep = FB['report'] = report_with_kept_contact(report_build(prev[0], prev[1], 'previous run') if prev
                                                      else report_build('user', LOG['path'], 'running'))
        report_show(rep, KEYS_EARLY)
    elif rep is not None and c in '1234':
        rep.toggle(int(c))
        report_show(rep, KEYS_EARLY)
    elif rep is not None and c == 's' and rep.last_path:
        if console_send(rep, early=True):
            FB['report'] = None


def feedback_start():
    """(d), after show_start_notice: run.state, the one line about an unclean last run, old previews, the queue
    flush in a daemon thread, the key thread. Never blocks the start, never raises."""
    if not LOG['path']:
        return
    try:
        import feedback
        set_phase('setup')
        rs = feedback.RunState()
        prev = rs.previous()
        rs.running(LOG['path'])
        FB['state'] = rs
        if prev:
            FB['prev'] = prev
            rs.mark_offered(prev[1])
            say(UNCLEAN_LINE.get(prev[0], UNCLEAN_LINE['unclean']) + UNCLEAN_TAIL)
        feedback.cleanup_previews()
        feedback.queue_flush_async(release=__version__, url=REPORT_URL or feedback.ENDPOINT,
                                   log=lambda s: log_only(s, mark=False))
        keys = KeyReader(on_key, active=lambda: not (FB.get('phase') == 'stream' and FB['play360']))
        if keys.start():
            FB['keys'] = keys
    except Exception as e:  # noqa: BLE001
        log_only('report: start step failed: %s' % type(e).__name__, mark=False)


def keys_stop():
    """Before any offer or input(): the key thread ends (ADV-19 B1)."""
    keys, FB['keys'] = FB['keys'], None
    if keys is not None:
        keys.stop()


def sampler_start():
    """Foreground sampler with the stream (its data only in memory, only into group 4 and technical G2 facts)."""
    if not LOG['path'] or FB['sampler'] is not None:
        return
    try:
        import foreground
        FB['sampler'] = foreground.Sampler()
        FB['sampler'].start()
    except Exception:  # noqa: BLE001
        FB['sampler'] = None


def sampler_stop():
    s = FB['sampler']
    if s is not None:
        FB['samples'] = s.snapshot()
        s.stop()


def stop_warn(deploy, text):
    """The stop's console warnings. R20-D1: 'the receiver did not end' in a report comes only from this run's own
    stop verdict (the exact BRIDGE_LEFT / BUTTONS_HELD text the stop passes here), never from a text match."""
    if text in (deploy.BRIDGE_LEFT, deploy.BUTTONS_HELD):
        FB['receiver_left'] = True
    elif _is_recovery(text):              # R2-m2 (a): a RECOVERY line from the stop: the stop did not finish
        FB['stop_unfinished'] = True
    say(text)


def _is_recovery(text):
    """True for a line built by deploy's `_recovery` (text + the RECOVERY steps)."""
    try:
        import notices
        tail = notices.RECOVERY or 'Power the goggles off and on.'
    except Exception:  # noqa: BLE001
        tail = 'Power the goggles off and on.'
    return isinstance(text, str) and text.rstrip().endswith(tail.rstrip())


def stop_trouble():
    """run.state reasons from this run's own stop (R20-D1, R2-m2), before any log parsing."""
    out = ['receiver'] if FB.get('receiver_left') else []
    if FB.get('stop_unfinished') or FB.get('stop_open'):
        out.append('stop')
    return out


def stop_unconfirmed():
    """183-stopfix (R1, 5c): why this run's checked stop could not confirm that the goggles are back to their own state,
    or '' when it did (or nothing of ours had to be stopped). From the stop's own verdict only, never from a log line:
    FB['stop_open'] (a Ctrl+C cut the checked stop) and FB['stop_doubt'] (deploy_goggles3 SESSION['stop_doubt'] after
    the last stop_receiver of this run: adb did not answer after this run changed the goggles, a RECOVERY text, a
    receiver left, SELinux unchecked). The window's end text reads it (gui/stream.py LauncherCore.stop_end).
    Review 1: deploy's own stops (its except paths at [4/6]-[6/6] call stop_receiver directly, with warn = say, and
    then main()'s stop_once has nothing left to stop) never pass through FB, so SESSION['stop_doubt'] is read too; it
    is this run's last stop either way (stop_receiver clears it at its start, main() and new_run at the run's start)."""
    if FB.get('stop_open'):
        return 'the checked stop of the receiver did not finish'
    dg = sys.modules.get('deploy_goggles3')
    session = getattr(dg, 'SESSION', None)
    own = session.get('stop_doubt') if isinstance(session, dict) else ''
    return FB.get('stop_doubt') or own or ''


def trouble_reasons(log_path):
    """(b): restarts over 3 in 10 min, a lost connection with a reconnect, a failed step-down, `picture stopped`,
    a receiver that did not end. R20-D1: a reason about the goggles' state comes only from this run's own stop
    verdict (FB['receiver_left']); log lines are matched by the start of a sender/launcher event line, never by a
    phrase that a notice, a help text, a path or a quoted earlier log can also contain."""
    try:
        import feedback
        import timeline
        lines = feedback.read_log_lines(log_path)
        tl = timeline.build(lines)
    except Exception:  # noqa: BLE001
        return ['the receiver did not end'] if FB.get('receiver_left') else []
    out = []
    kinds = tl['summary']['events_by_kind']
    if kinds.get('picture_stopped'):
        out.append('the picture stopped')
    times = sorted(e['t_s'] for e in tl['events'] if e['kind'] in ('restart', 'capture_restart'))
    if any(times[k + 3] - times[k] <= 600 for k in range(len(times) - 3)):
        out.append('%d restarts' % len(times))
    lost = [k for k, ln in enumerate(lines) if ln.startswith('The connection to the goggles ended')]
    if lost and any(ln.startswith('Receiver is running') for ln in lines[lost[0]:]):
        out.append('the connection was lost')
    if any(ln.lstrip().startswith('autotune step-down failed') for ln in lines):
        out.append('a step-down failed')
    if FB.get('receiver_left'):
        out.append('the receiver did not end')
    if FB.get('stop_unfinished') or FB.get('stop_open'):
        out.append('the stop did not finish')      # R2-m2: neutral, never "the receiver did not end"
    return out


def feedback_end(code, trouble):
    rs = FB['state']
    if rs is None:
        return
    if code or trouble:
        rs.trouble(LOG['path'])
    else:
        rs.clean()


def _offer_key():
    if _stdin_is_console():
        import msvcrt
        ch = msvcrt.getwch()
        if ch in ('\x00', '\xe0'):
            msvcrt.getwch()
            return ''
        return ch
    return (input() or '\r')[:1]


READS_LINE = "Reading the goggles' end state for the report (read-only, at most 30 s)..."


def goggles_end_state():
    """d2: the read-only end-state reads, only when an offer follows (an error exit or a run with trouble).
    run.state and the stop's lines are final before this; a refusal, a hang or a Ctrl+C here changes neither,
    it only leaves group 3 without the reads. Only the status word reaches the run log, never a read's text."""
    adb = FB.get('adb')
    if adb is None:
        return
    import feedback
    try:
        es = feedback.end_state(adb, on_begin=lambda: _console(READS_LINE))
    except KeyboardInterrupt:
        log_only('report: goggles reads stopped by Ctrl+C', mark=False)
        return
    except Exception as e:  # noqa: BLE001
        log_only('report: goggles reads failed: %s' % type(e).__name__, mark=False)
        return
    FB['end_state'] = es
    log_only('report: goggles end state %s (%d reads)' % (es['status'], len(es['sent'])), mark=False)


def report_offer(trigger, line, exit_class):
    """(a), (b): after main() returned, so after stop_once and its verdict lines (ADV-19 B3). Waits for a key.
    True when the person closed it (a key, Ctrl+C, S), False when the offer itself failed."""
    say(line)
    rep = None
    while True:
        try:
            c = _offer_key().lower()
        except (EOFError, KeyboardInterrupt):
            return True
        if c in ('\r', '\n', '\x03', '\x1b'):
            return True
        try:
            if c == 'r':
                rep = rep or report_with_kept_contact(report_build(trigger, LOG['path'], exit_class))
                report_show(rep)
            elif rep is not None and c in '12345':
                rep.toggle(int(c))
                report_show(rep)
            elif rep is not None and c == 'n':
                note = input('Note (one line, Enter to skip): ')
                rep.set_note(note, ask_contact(rep))
                report_show(rep)
            elif rep is not None and c == 's' and rep.last_path:
                if console_send(rep):
                    return True
        except (EOFError, KeyboardInterrupt):
            return True
        except Exception as e:  # noqa: BLE001
            log_only('report: %s' % type(e).__name__, mark=False)
            return False            # R20-R2: not closed by the person; the caller still waits for a key


N3_OFFER = ('The N3 report is saved on this PC. Press R to see what a report to us would contain (nothing is sent '
            'unless you press S), or Enter to close.')


def n3_report_mode(ask=None, offer=True):
    """--experimental-n3-report (lane n3-a): identity from the USB list, consent, then only the read-only whitelist
    of orchestrator/n3_report.py over an adb connection that already exists. Then the t3-d offer, off unless R/S.
    `ask` None = input() (the console); the program window passes its hook and offer=False (no console prompt)."""
    import n3_report

    def make_adb():
        import deploy_goggles3 as deploy
        return deploy.Adb(deploy.find_adb())

    rc, path = n3_report.run(n3_report.usb_devices(), make_adb, input if ask is None else ask, say, __version__)
    if offer and path and LOG['path'] and _stdin_is_console():
        report_offer('user', N3_OFFER, 'n3 report')
    return rc


N3_CHECK_OFFER = ('The N3 check is saved on this PC. Press R to see what a report to us would contain (nothing is '
                  'sent unless you press S), or Enter to close.')


def n3_check_mode():
    """--experimental-n3-check (lane n3-b): first answer whether the goggles are in the state the read needs, using
    only what this PC can see (the USB list, the preparation adapter, an attempt to reach the diagnostic port), then
    the same read-only whitelist of orchestrator/n3_report.py over a session that is already open. Writes nothing."""
    import n3_check

    def make_adb():
        import deploy_goggles3 as deploy
        return deploy.Adb(deploy.find_adb())

    usb = n3_check.nr.usb_devices()
    # The port attempt costs a few seconds per address, so it is only worth making for a goggles we would read.
    rndis, host = (None, None) if n3_check.nr.refuse_before_adb(usb) else n3_check.probe()
    rc, path = n3_check.run(usb, make_adb, input, say, __version__, rndis=rndis, host=host)
    if path and LOG['path'] and _stdin_is_console():
        report_offer('user', N3_CHECK_OFFER, 'n3 check')
    return rc


def n3_adb_mode(argv):
    """--experimental-n3-adb (lane n3-b): open the N3 log-export port over libusb and ask the log
    service for a root command channel on 192.168.60.2:4444 over the STOCK RNDIS composition. It no
    longer changes the USB composition (bug B-063: the gadget teardown/rebuild was the Windows RNDIS
    bluescreen). Refused before any USB unless --n3-firmware is one where a user got the picture."""
    import n3_adb
    return n3_adb.run(log=say, stop='--stop' in argv, firmware=n3_firmware_arg(argv))


def n3_sweep_mode(argv):
    """--experimental-n3-sweep (lane n3-b probe): the fw 11/13 d6 wall probe. Opens the N3 log-export
    port and sends the payload sweep (E420Z's probe_payload_sweep, adapted) over the blackbox command
    channel, logging what each candidate is answered with. Read-only: every candidate is a no-op even
    if the handler runs it, and nothing is written to the goggles. Gated by --n3-firmware (bug B-063)."""
    import n3_adb
    return n3_adb.run_sweep(log=say, firmware=n3_firmware_arg(argv))


N3_ANALOG_KEPT_TEXT = ('Analog FPV (Keep) is installed on these goggles (from this PC or another), and this program cannot '
                       'pause it on this model yet, so the PC screen did not start. Remove Analog FPV in the Analog FPV '
                       'panel first. Nothing was changed on the goggles.')


def n3_analog_kept(shell):
    """1.8.1: the paths of the channel's `models` writes for the product this N3 answers that exist on it (gui/analog.py
    model_kept_on: getprop and one `ls -d`, read-only). `shell`: one command -> its output; on the receiver path the
    root command channel (n3_adb.one_shot). [] without the panel module or a channel."""
    try:
        from gui import analog
    except ImportError:
        return []
    try:
        return analog.model_kept_on(shell)
    except Exception:  # noqa: BLE001 - a check that cannot run finds nothing (the 1.8.0 behaviour)
        return []


def n3_stream_mode(argv):
    """--experimental-n3-stream (lane n3-c): one command for the N3 picture, as the user-confirmed
    OpenN3Display project does it (nitinbngowda/OpenN3Display, GPL-3.0). Refused before any USB
    activity unless --n3-firmware is one where a user got the picture (bug B-063). n3_adb.run opens the
    root command channel over the STOCK RNDIS composition (the USB composition is never changed -- that
    gadget teardown/rebuild was the Windows RNDIS bluescreen). n3_video0.run then follows OpenN3Display's
    path over that stock RNDIS link: push a small receiver (n3_video0_rx) to our own folder
    /data/local/tmp/shramko-n3 with zero /vendor writes, stop the DJI screen, launch the receiver on
    TCP 5572, and stream the PC screen to it as [u32 LE len][Annex-B AU]. Ctrl+C / Stop / a window close
    brings the DJI screen back, removes our folder and closes the root command channel; the receiver also
    restores the DJI screen itself if the PC link drops."""
    import n3_adb
    import n3_firmware
    import n3_video0
    if '--stop' in argv:
        return n3_adb.run(log=say, stop=True)
    # The firmware gate runs before ANY USB activity (bug B-063).
    firmware = n3_firmware_arg(argv)
    refusal = n3_firmware.gate_refusal(firmware)
    if refusal:
        say('[n3] %s' % refusal)
        return 1
    encoder = n3_encoder_arg(argv)
    if encoder is not None and encoder not in n3_video0.SUPPORTED_ENCODERS:
        say('[n3] unsupported N3 encoder %s; choose one of: %s'
            % (encoder, ', '.join(n3_video0.SUPPORTED_ENCODERS)))
        return 1
    code = n3_adb.run(log=say, firmware=firmware)   # the root command channel over the stock RNDIS composition
    if code:
        return code
    # 1.8.1 (models lane, kept on the receiver path): Analog FPV (Keep) on this N3, from this PC or another, is
    # never run over. The same read-only query as before (getprop + one `ls -d`), now over the root command
    # channel, after the firmware gate and before ANY change on the goggles: no receiver push, the DJI screen
    # untouched. The channel this start opened is closed again, as every other end of this path does.
    kept = n3_analog_kept(lambda cmd: n3_adb.one_shot(cmd))
    if kept:
        say('[n3] ' + N3_ANALOG_KEPT_TEXT + ' (found: %s)' % ', '.join(kept))
        n3_adb.stop_and_revert(log=say)
        return 1
    # Lead decision 3 (review 39): bring back train-181's console-close safety net. Closing the console
    # window (or Windows log-off / shutdown) kills the process and skips the finally below, so the dead
    # man sends one emergency restore over the channel within its short budget: DJI screen back, our
    # receiver killed by full path, our folder removed, the root command channel closed.
    import deadman
    session = {'streaming': True}
    deadman.install(None, active=lambda: session['streaming'], log=say,
                    request_stop=lambda _adb, timeout: n3_video0.emergency_stop(log=say, timeout=timeout),
                    keep_alive=lambda _adb: None)
    try:
        code = n3_video0.run(log=say, encoder=encoder or 'd3d11-nvenc')
    finally:
        # Lead decision 1 (review 39): Stop, a dropped PC link and a window close must ALSO close the
        # root command channel the stream path opened, exactly as --stop does, so nothing of ours is
        # left running on the goggles afterwards. n3_adb.stop_and_revert kills the nc listener and, as a
        # belt-and-braces, restores the screen and removes our folder again.
        session['streaming'] = False
        try:
            cleanup_code = n3_adb.stop_and_revert(log=say)
        except OSError as exc:
            cleanup_code = 1
            say('[n3] could not close the command channel on stop (%s); '
                'switch the goggles off and on to be sure.' % type(exc).__name__)
    return code or cleanup_code


def n3_analog_arg(argv, flag=None):
    """The value of --analog-package (default) or another `flag` (FLAG=VALUE or FLAG VALUE), or None."""
    flag = flag or N3_ANALOG_PKG_FLAG
    for i, a in enumerate(argv):
        if a.startswith(flag + '='):
            return a.split('=', 1)[1].strip() or None
        if a == flag and i + 1 < len(argv):
            return argv[i + 1].strip() or None
    return None


def n3_analog_writes(argv):
    """The channel's `writes` list from the --analog-writes JSON file; [] without one or when it cannot be read
    (nothing declared: then any write the Try reports fails the check)."""
    import json
    path = n3_analog_arg(argv, N3_ANALOG_WRITES_FLAG)
    try:
        doc = json.loads(Path(path).read_text(encoding='utf-8')) if path else []
    except (OSError, ValueError):
        return []
    return [w for w in doc if isinstance(w, str)] if isinstance(doc, list) else []


N3_WRITES_RC = 6
N3_WRITES_TEXT = ('The analog Try wrote files on the goggles that the analog channel does not list for this version, '
                  'so it is refused: it is ended now and everything is put back.')


def _n3_analog_verb(adb, package, verb, serial, incremental, writes=(), timeout=None):
    """One verb of the analog package with the arguments the analog panel's runner passes on a Goggles 3
    (analog_runner.Runner.params validates them, cli_args builds them; --no-service-mode, --accept-risk), in
    this program's hidden mode, with the analog lock environment. After `try` its real writes (the CLI's final
    `result.wrote`) are judged against the channel's `writes` with the N3's own rule (analog_runner.judge, model
    e3t_zv300; the panel's check for N3 / Goggles 2 runs): a mismatch returns N3_WRITES_RC, any other outcome but
    'done' its exit code (or 1), so n3_onebutton ends the Try and rolls back. Returns the exit code.
    timeout: seconds for the verb (the dead man's emergency `end`, review F1); None = no limit."""
    import json
    import tempfile
    from gui import analog_runner as ar
    params = ar.Runner.params(verb, Path(package) / ar.ENTRY_NAME, adb=adb, expect_device=serial,
                              expect_incremental=incremental, writes=list(writes), accept_risk=True,
                              model='e3t_zv300')
    run_dir = Path(tempfile.mkdtemp(prefix='gl-n3-analog-%s-' % verb))
    args = ar.program_command() + [str(package)] + ar.Runner.cli_args(None, verb, params, run_dir)
    say('[n3] analog %s: log in %s' % (verb, run_dir))
    rc = subprocess.run(args, env=ar.child_env(ar.default_lock_path()), timeout=timeout).returncode
    if verb != 'try':
        return rc
    try:
        marker = json.loads((run_dir / ar.DONE_MARKER).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        marker = {}
    final = ar.parse_final(marker.get('last_stdout') if isinstance(marker, dict) else None)
    outcome, code = ar.judge('try', rc, final, writes=list(writes), model='e3t_zv300')
    if outcome == 'not_as_declared':
        say('[n3] ' + N3_WRITES_TEXT)
        return N3_WRITES_RC
    if outcome != 'done':
        say('[n3] the analog Try did not start: %s%s' % (outcome, ' (%s)' % code if code else ''))
        return rc or 1
    return 0


def n3_analog_mode(argv):
    """--experimental-n3-analog (181-n3-onebutton): ONE start for the N3 analog Try, as the Goggles 3 runs it:
    the firmware preflight (01.00.0900 only; 1000+ is told the DJI Assistant 2 downgrade is the user's own step),
    DJI Assistant 2 closed (main()'s assistant_gate, as for every N3 mode since 2d7f0895), the temp-root channel
    over the stock RNDIS composition (n3_adb, E420Z), the identity + Keep checks, root adb over TCP on that link,
    then the analog package's `try` and on every end its `end` and the full rollback (n3_onebutton)."""
    import subprocess
    import deploy_goggles3
    import n3_adb
    import n3_onebutton
    if '--stop' in argv:
        return n3_adb.run(log=say, stop=True)
    package = n3_analog_arg(argv)
    firmware = n3_firmware_arg(argv)
    refusal = n3_onebutton.n3_firmware.onebutton_refusal(firmware)
    if refusal:                          # before anything else: no adb lookup, no USB
        say('[n3] %s' % refusal)
        return 1
    if not package or not (Path(package).is_absolute() and (Path(package) / 'analog_cli.py').is_file()):
        say('[n3] The one-button N3 analog needs the checked analog package folder (%s=FOLDER with '
            'analog_cli.py). Nothing was sent to the goggles.' % N3_ANALOG_PKG_FLAG)
        return 1
    adb = deploy_goggles3.find_adb(log=lambda *_a, **_k: None)
    writes = n3_analog_writes(argv)      # the channel's list the Try's real writes are judged against

    def adb_connect(serial):
        for _ in range(5):
            r = subprocess.run([adb, 'connect', serial], capture_output=True, text=True, timeout=20)
            if 'connected to' in (r.stdout or ''):
                return True
            time.sleep(1.0)
        return False

    # Review F1 (as n3_stream_mode, lead decision 3 of review 39): closing the console or the window, or Windows
    # logging off or shutting down, ends the process and skips run()'s finally. The dead man then runs the same
    # rollback within its short budget (n3_onebutton.emergency_stop): the analog package's `end`, the adb settings
    # put back, the command channel closed (n3_adb.stop_and_revert). Installed only after the preflight and the
    # package check, so a refused start installs nothing.
    import deadman
    state = n3_onebutton.new_state()
    session = {'active': True}
    deadman.install(None, active=lambda: session['active'], log=say,
                    request_stop=lambda _adb, timeout: n3_onebutton.emergency_stop(
                        state, timeout, log=say, shot=lambda cmd: n3_adb.one_shot(cmd),
                        analog_end=lambda serial, inc, limit: _n3_analog_verb(adb, package, 'end', serial, inc,
                                                                              writes, timeout=limit),
                        close_channel=lambda: n3_adb.stop_and_revert(log=say)),
                    keep_alive=lambda _adb: None)
    try:
        return _n3_onebutton_run(firmware, adb, package, writes, adb_connect, state)
    finally:
        session['active'] = False


def _n3_onebutton_run(firmware, adb, package, writes, adb_connect, state):
    """n3_analog_mode's chain with the real steps (n3_onebutton.run with this program's adb, package and writes)."""
    import subprocess
    import n3_adb
    import n3_onebutton
    return n3_onebutton.run(
        firmware, log=say, state=state,
        activate=lambda fw: n3_adb.run(log=say, firmware=fw),   # main() ran assistant_gate first (2d7f0895)
        shot=lambda cmd: n3_adb.one_shot(cmd),
        kept=n3_analog_kept,
        adb_connect=adb_connect,
        adb_disconnect=lambda serial: subprocess.run([adb, 'disconnect', serial], capture_output=True, timeout=20),
        analog_try=lambda serial, inc: _n3_analog_verb(adb, package, 'try', serial, inc, writes),
        analog_end=lambda serial, inc: _n3_analog_verb(adb, package, 'end', serial, inc, writes),
        close_channel=lambda: n3_adb.stop_and_revert(log=say))


def ask_retry(e):
    """B-001: after the stop of LINK_DROP_TEXT or SERVICE_MODE_STOP_TEXT (main() returned, its finally ran the stop) a
    person at this console may start again with R + Enter. Any other end, a redirected console, Ctrl+C or EOF: False."""
    if not any(part in str(e) for part in (LINK_DROP_STOP_PART, SERVICE_MODE_STOP_PART)) or not _console_read():
        return False
    try:
        keys_stop()                      # d1.3: the key thread ends before any input()
    except Exception:  # noqa: BLE001
        pass
    try:
        answer = input('\n' + RETRY_PROMPT)
    except (EOFError, KeyboardInterrupt):
        return False
    yes = (answer or '').strip().lower() == 'r'
    log_only('console: try again after the stop of short connections: %s' % ('R pressed' if yes else 'no'))
    return yes


def run():
    code = 0
    while True:
        code = _run_main()
        if not isinstance(code, Fatal) or not ask_retry(code):
            break
        HELD_GUARD['again'] = True       # the next main() keeps the guard this process took
        say('\nStarting again...')
    code = 1 if isinstance(code, Fatal) else code
    # R20-S1: main() returned, so the goggles are stopped. A second Ctrl+C from here never escapes run(), and
    # run.state is final (from the stop's own verdict) before any log parsing; no step waits longer than before.
    for step in (keys_stop,                # d1.3: the key thread ends before any offer or input()
                 lambda: set_phase('ended'),
                 lambda: feedback_end(code, stop_trouble())):
        try:
            step()
        except KeyboardInterrupt:
            pass
    try:
        _run_end(code)
    except KeyboardInterrupt:
        pass
    return code


def _run_main():
    """One main() for run(): its exit code, or the Fatal itself (its text said) so run() may offer to start again."""
    code = 0
    try:
        main()
    except KeyboardInterrupt:
        say('\nStopped.')
    except SystemExit as e:
        if isinstance(e.code, int) or e.code is None:
            code = e.code or 0
        else:
            code = 1
            say('\nProblem: %s' % e.code)
    except AssistantOpen as e:
        code = ASSISTANT_OPEN_RC
        say('\n%s' % assistant_refusal(e))
    except Fatal as e:
        say('\nProblem: %s' % e)
        return e
    except Exception as e:  # noqa: BLE001
        code = 1
        import traceback
        log_only(traceback.format_exc())
        say('\nUnexpected problem: %s' % e)
    return code


def _run_end(code):
    """run() after main() and the final run.state: the bundled adb, (b) reasons, the offers. The caller absorbs a
    second Ctrl+C here (R20-S1)."""
    trouble = trouble_reasons(LOG['path']) if LOG['path'] and FB['state'] is not None else []
    if trouble and not code:
        feedback_end(code, trouble)
    offer = (LOG['path'] and FB['state'] is not None and sys.argv[1:2] != ['--bind-winusb']
             and _stdin_is_console())
    if offer and (code or trouble) and code not in (SECOND_COPY_RC, ASSISTANT_OPEN_RC):
        goggles_end_state()          # d2: main thread, after main() returned, BEFORE _stop_bundled_adb (ADV-19 B3)
    _stop_bundled_adb()
    closed = False
    if code == SECOND_COPY_RC and sys.argv[1:2] != ['--bind-winusb']:
        # contract 5: nothing went wrong here; no report hint, nothing to press; an own window closes by itself
        closed = True
        if _console_read():
            try:
                time.sleep(10)
            except KeyboardInterrupt:
                pass
    elif code == ASSISTANT_OPEN_RC:
        closed = True              # nothing to report; a person at the console reads the lines first
        if _console_read():
            _press_enter()
    elif code and sys.argv[1:2] != ['--bind-winusb']:
        if LOG['path']:
            say('\nA report of this run was saved here:\n  %s' % LOG['path'])
            if offer:
                closed = report_offer('error', OFFER_ERROR, 'error')   # (a): Enter closes; replaces the line below
            else:
                say('If it keeps happening, send that file to us: %s' % ISSUES)
        if _console_read() and not closed:      # R20-R2: never closes without a key, whatever the offer did
            _press_enter()
        closed = True
    elif trouble and offer:
        closed = report_offer('trouble', OFFER_TROUBLE % ', '.join(trouble), 'stopped')    # (b)
    if not closed and CONSOLE['state'] == 'allocated' and CONSOLE['stdout'] and sys.argv[1:2] != ['--bind-winusb']:
        _press_enter()      # train GUI decision 2: a console this run allocated does not vanish before it is read


def _press_enter():
    try:
        input('\nPress Enter to close this window...')
    except (EOFError, KeyboardInterrupt):
        pass


def _console_read():
    """The run's end may wait in this console: the program's own console window showing its output. A console this
    run allocated (cli_console) counts only when stdout shows there: a caller's `> file` (G7 `--selfcheck > log`)
    never waits for a key."""
    if CONSOLE['state'] == 'allocated':
        return CONSOLE['stdout']
    return _owns_console()


if __name__ == '__main__':
    # first: in the frozen build the OpenGL check process (play360_gl_ready) starts this same exe; there
    # freeze_support() runs the check and exits, so the child never reaches run() (no launcher, no goggles)
    import multiprocessing
    multiprocessing.freeze_support()
    sys.exit(run())
