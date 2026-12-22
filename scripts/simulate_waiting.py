"""Show what the launcher says while the goggles are not there - without touching any hardware.

The waiting messages matter exactly when nothing works, which is hard to reproduce on a desk:
goggles asleep, switched off, a charge-only cable, a drone plugged in instead. This script feeds
the launcher a made-up USB picture, second by second, and prints the window text.

    python scripts/simulate_waiting.py            # all scenes, time compressed
    python scripts/simulate_waiting.py absent     # one or more scenes by name

Scenes:
    absent    nothing on USB at all (asleep, off, charge-only cable)
    badcable  after a while Windows sees a device it cannot identify
    drone     a DJI drone is plugged in instead of the goggles
    charging  the goggles are on USB but answer nothing (switched off, charging)
    late      nothing for a while, then the goggles appear and answer
    nodriver  the goggles are there, their control interface has no driver (a PC without DJI software)
    half      Windows shows the goggles but never their control interface
    n3_refused       DJI Goggles N3 (zv300) answers the identity request: refused, nothing else sent
    integra_refused  DJI Goggles Integra (zv901) answers the identity request: refused, nothing else sent
    two_dji_devices  Integra listed first (model only in its PnP layout) and a Goggles 3: the real
                     Goggles.open picks the Goggles 3; the Integra gets no packet beyond one 00/ff
    start_notice     the short notice is printed before service mode on every start, nothing is asked,
                     an old consent.json is left as it is

The refusal scenes run the real goggles_usb.Goggles code against a fake DUML device that counts the
packets it gets; the script exits 1 if a refused device got more than one 00/ff or any other packet.

Part of Shramko Goggles Link (AGPL-3.0-or-later).
"""
import os
import sys
import time
from pathlib import Path
from unittest.mock import patch

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / 'orchestrator'))
sys.path.insert(0, str(REPO / 'eyepiece-pc'))

import duml
import goggles_usb  # noqa: E402
import shramko_goggles_link as app  # noqa: E402
import tinkerglass_guard  # noqa: E402
import winpnp  # noqa: E402

REAL_NODES = winpnp.usb_nodes


def node(inst, name, bus_name='', problem=0, service='usbccgp', parent='USB\\ROOT_HUB30\\X'):
    vid, pid, mi = winpnp._ids(inst)
    return dict(id=inst, vid=vid, pid=pid, mi=mi, service=service, cls='USB', name=name, bus_name=bus_name,
                problem=problem, parent=parent)


GOGGLES = 'USB\\VID_2CA3&PID_0020\\987654321ABCDEF'


MI04 = 'USB\\VID_2CA3&PID_0020&MI_04\\7&SIM&0&0004'


def goggles_stock(driver='libusb0_device', interfaces=(3, 4, 5, 6, 7)):
    out = [node(GOGGLES, 'USB Composite Device', 'Goggles3-SIMULATED')]
    for mi in interfaces:
        out.append(node('USB\\VID_2CA3&PID_0020&MI_%02d\\7&SIM&0&%04d' % (mi, mi), 'MI%02d' % mi,
                        service=driver, problem=0 if driver else 28, parent=GOGGLES))
    return out


INTEGRA = 'USB\\VID_2CA3&PID_0020\\INTEGRA0SIM0001'
G3 = 'USB\\VID_2CA3&PID_0020\\GOGGLES3SIM0002'


def two_dji_devices():
    """Integra (listed first, generic name, its model shows only in the layout: MI_00 RNDIS +
    MI_02 mass storage + bulk MI_03..07 on WinUSB) and a Goggles 3 in stock mode on WinUSB."""
    out = [node(INTEGRA, 'USB Composite Device', 'Goggles-SIMULATED'),
           node('USB\\VID_2CA3&PID_0020&MI_00\\8&INT&0&0000', 'Remote NDIS Compatible Device',
                service='usb_rndis', parent=INTEGRA),
           node('USB\\VID_2CA3&PID_0020&MI_02\\8&INT&0&0002', 'USB Mass Storage Device',
                service='USBSTOR', parent=INTEGRA)]
    out[1]['cls'] = 'Net'
    for mi in (3, 4, 5, 6, 7):
        out.append(node(f'USB\\VID_2CA3&PID_0020&MI_{mi:02d}\\8&INT&0&{mi:04d}', f'MI{mi:02d}',
                        service='WinUSB', parent=INTEGRA))
    out.append(node(G3, 'USB Composite Device', 'Goggles3-SIMULATED'))
    for mi in (3, 4, 5, 6, 7):
        out.append(node(f'USB\\VID_2CA3&PID_0020&MI_{mi:02d}\\8&G3&0&{mi:04d}', f'MI{mi:02d}',
                        service='WinUSB', parent=G3))
    return out


SHARED_SERIAL = '987654321ABCDEF'      # what both the Goggles 3 and the Integra report (G8, 03-pnp.txt)
GENERATED_ID = '5&1F10FE4B&0&1'        # what Windows gives the one that enumerates second


def same_serial_devices(g3_first):
    """Goggles 3 and Integra with one USB serial, both on libusb0_device. The one that enumerates
    first is listed first and gets the serial-based instance id, the other a generated one."""
    ids = ['USB\\VID_2CA3&PID_0020\\' + SHARED_SERIAL, 'USB\\VID_2CA3&PID_0020\\' + GENERATED_ID]
    g3_id, int_id = ids if g3_first else ids[::-1]
    g3 = [node(g3_id, 'USB Composite Device', 'Goggles3-' + SHARED_SERIAL)]
    integra = [node(int_id, 'USB Composite Device', 'e3t-' + SHARED_SERIAL)]
    for tag, parent, out in (('G3', g3_id, g3), ('INT', int_id, integra)):
        for mi in (3, 4, 5, 6, 7):
            out.append(node(f'USB\\VID_2CA3&PID_0020&MI_{mi:02d}\\8&{tag}&0&{mi:04d}', f'MI{mi:02d}',
                            service='libusb0_device', parent=parent))
    return g3 + integra if g3_first else integra + g3


class FakeUsbInterface(list):
    """One libusb0 node seen through PyUSB: a single vendor interface with the DUML endpoints."""

    def __init__(self, number, addrs):
        super().__init__(type('Ep', (), {'bEndpointAddress': a})() for a in addrs)
        self.bInterfaceNumber, self.bInterfaceClass = number, 0xFF
        self.bInterfaceSubClass, self.bInterfaceProtocol = 0x43, 0x01


class FakeUsbNode:
    """A PyUSB device for one libusb0 node: product and serial strings as the real device reports."""
    iProduct, iSerialNumber = 2, 3

    def __init__(self, product, serial, fake, number, addrs):
        self.strings = {2: product, 3: serial}
        self.fake = fake
        self.intf = FakeUsbInterface(number, addrs)

    def get_active_configuration(self):
        return [self.intf]


def same_serial_usb0(g3_first, g3, integra):
    """The libusb0 node list in enumeration order, every node with the endpoints Goggles.open wants."""
    addrs = sorted({a for p in duml.enable_plan()['ports'] for a in (p.ep_out, p.ep_in | 0x80)})
    devs = [('Goggles3-' + SHARED_SERIAL, g3), ('e3t-' + SHARED_SERIAL, integra)]
    if not g3_first:
        devs.reverse()
    return [FakeUsbNode(name, SHARED_SERIAL, fake, mi, addrs) for name, fake in devs for mi in (3, 4, 5, 6, 7)]


class FakeDevice:
    """A DJI node on the DUML level: answers only the identity request 00/ff and counts every packet
    it receives by (cmd_set, cmd_id), read from the raw frame (bytes 9 and 10)."""

    def __init__(self, identity):
        self.identity = identity
        self.got = {}
        self.pending = []

    def receive(self, pkt):
        kind = (pkt[9], pkt[10]) if len(pkt) >= 11 else ('short', len(pkt))
        self.got[kind] = self.got.get(kind, 0) + 1
        if kind == (0x00, 0xFF):
            body = b'\x00' + self.identity.encode()
            self.pending.append(duml.make_pkt(0x2A, 0x00, 0xFF, body, 0x80, pkt[7] | (pkt[8] << 8)))

    def report(self):
        return ', '.join(f'{k[0]:02x}/{k[1]:02x} x{n}' if isinstance(k[0], int) else f'{k} x{n}'
                         for k, n in sorted(self.got.items(), key=str)) or 'nothing'

    def check(self):
        """Device-safety rule 2: at most one 00/ff, zero other packets."""
        other = {k: n for k, n in self.got.items() if k != (0x00, 0xFF)}
        return self.got.get((0x00, 0xFF), 0) <= 1 and not other


class FakeDumlLink:
    """One open of the fake device, as goggles_usb opens a fresh link every round."""
    label = 'simulated iface 4'
    iface = 4
    ep_out = 0x04

    def __init__(self, device):
        self.device = device

    def open(self):
        pass

    def close(self):
        pass

    def write(self, data, timeout_ms=500):
        self.device.receive(bytes(data))
        return len(data)

    def read(self, length=65536, timeout_ms=0):
        return self.device.pending.pop(0) if self.device.pending else b''


class Scene:
    """extra(t) -> made-up nodes present t seconds into the scene; answers(t) -> do the goggles answer.

    device: a FakeDevice behind the real goggles_usb.Goggles code (refusal scenes), else None."""

    def __init__(self, seconds, extra, answers=lambda t: False, no_driver=None, device=None, per_node=None,
                 usb0=None):
        self.seconds, self.extra, self.answers = seconds, extra, answers
        self.usb0 = usb0                    # fake PyUSB nodes behind the libusb0 driver, or None
        self.no_driver = no_driver          # None, or the instance id the driver is missing on ('' = no interface)
        self.device = device
        # per_node: {parent instance id: FakeDevice}; the real Goggles.open runs over WinUSB paths
        self.per_node = per_node
        self.t0 = time.monotonic()

    def t(self):
        return time.monotonic() - self.t0


SCENES = {
    'absent': lambda: Scene(22, lambda t: []),
    'badcable': lambda: Scene(18, lambda t: [node('USB\\VID_0000&PID_0002\\5&SIM&0&7',
                                                  'Unknown USB Device (Device Descriptor Request Failed)',
                                                  problem=43, service='')] if t > 5 else []),
    'drone': lambda: Scene(18, lambda t: [node('USB\\VID_2CA3&PID_0020\\123456789ABCDEF', 'USB Composite Device',
                                               'Avata360-SIMULATED')] if t > 4 else []),
    'charging': lambda: Scene(24, lambda t: goggles_stock() if t > 3 else []),
    'late': lambda: Scene(40, lambda t: goggles_stock() if t > 10 else [], answers=lambda t: t > 14),
    'nodriver': lambda: Scene(40, lambda t: goggles_stock(driver=''), answers=lambda t: True, no_driver=MI04),
    'half': lambda: Scene(45, lambda t: goggles_stock(interfaces=()), no_driver=''),
    'n3_refused': lambda: Scene(10, lambda t: goggles_stock(), device=FakeDevice('DJI ZV300 N3-SIMULATED')),
    'integra_refused': lambda: Scene(10, lambda t: goggles_stock(), device=FakeDevice('E3T ZV901 Integra-SIMULATED')),
}
SCENES['two_dji_devices'] = lambda: Scene(
    8, lambda t: two_dji_devices(),
    per_node={INTEGRA: FakeDevice('E3T ZV901 Integra-SIMULATED'), G3: FakeDevice('E3T ZV902 Goggles3-SIMULATED')})


def same_serial_scene(g3_first):
    g3, integra = FakeDevice('E3T ZV902 Goggles3-SIMULATED'), FakeDevice('E3T ZV901 Integra-SIMULATED')
    return Scene(8, lambda t: same_serial_devices(g3_first),
                 per_node={'Goggles3': g3, 'e3t': integra}, usb0=same_serial_usb0(g3_first, g3, integra))


SCENES['same_serial_integra_first'] = lambda: same_serial_scene(False)
SCENES['same_serial_g3_first'] = lambda: same_serial_scene(True)

def adb_mode_device(inst, bus_name, tag):
    out = [node(inst, 'USB Composite Device', bus_name)]
    out.append(node(f'USB\\VID_2CA3&PID_0020&MI_00\\6&{tag}&0&0000', 'USB Serial Device (COM9)',
                    service='usbser', parent=inst))
    out.append(node(f'USB\\VID_2CA3&PID_0020&MI_02\\6&{tag}&0&0002', 'ADB Interface', service='WINUSB', parent=inst))
    return out


def goggles_name_scene():
    """train-1-t1e: --goggles Goggles3-753XN9N702FSPF (the name --selfcheck prints), the goggles already in
    service mode next to an Integra in ADB mode; adb reports both as 987654321ABCDEF. The real
    deploy_goggles3.Adb.find_goggles runs over a made-up `adb devices -l` / getprop."""
    import subprocess

    import deploy_goggles3 as dg
    listing = ('List of devices attached\n'
               f'{SHARED_SERIAL} device product:e3t_zv900 device:e3t_zv900 transport_id:8\n'
               f'{SHARED_SERIAL} device product:e3t_zv902 device:e3t_zv902 transport_id:7\n')

    def run(args, timeout=60, targeted=True):
        if args[:1] == ['devices']:
            return subprocess.CompletedProcess(args, 0, listing, '')
        return subprocess.CompletedProcess(args, 0, {'7': 'e3t_zv902\n', '8': 'e3t_zv900\n'}[args[1]], '')
    adb = dg.Adb('adb')
    adb._run = run
    bus = adb_mode_device('USB\\VID_2CA3&PID_0020\\' + GENERATED_ID, 'e3t-5VPDKCA00399NQ', 'INT') + \
        adb_mode_device('USB\\VID_2CA3&PID_0020\\' + SHARED_SERIAL, 'Goggles3-753XN9N702FSPF', 'G3')
    scene = Scene(8, lambda t: bus)
    scene.adb, scene.env, scene.want_transport = adb, 'Goggles3-753XN9N702FSPF', '7'
    dg.PNP_LIST = True
    return scene


SCENES['goggles_name_adb_mode'] = goggles_name_scene

STOCK_G3 = 'USB\\VID_2CA3&PID_0020\\' + SHARED_SERIAL
STOCK_INT = 'USB\\VID_2CA3&PID_0020\\' + GENERATED_ID
STOCK_INT_MI04 = 'USB\\VID_2CA3&PID_0020&MI_04\\8&INT&0&0004'


def both_stock_devices(g3_first, bound):
    """Goggles 3 and Integra both in stock mode with the same layout (train-1-fix 16:07 selfcheck):
    MI_00 RNDIS + MI_02 storage + bulk MI_03..07, real bus names, MI_04 without a driver until
    setup_winusb ran for it (`bound`: instance ids it ran for)."""
    devs = []
    for parent, bus, tag in ((STOCK_G3, 'Goggles3-753XN9N702FSPF', 'G3'), (STOCK_INT, 'e3t-5VPDKCA00399NQ', 'INT')):
        out = [node(parent, 'USB Composite Device', bus),
               node(f'USB\\VID_2CA3&PID_0020&MI_00\\8&{tag}&0&0000', 'Remote NDIS Compatible Device',
                    service='usb_rndis', parent=parent),
               node(f'USB\\VID_2CA3&PID_0020&MI_02\\8&{tag}&0&0002', 'USB Mass Storage Device',
                    service='USBSTOR', parent=parent)]
        out[1]['cls'] = 'Net'
        for mi in (3, 4, 5, 6, 7):
            inst = f'USB\\VID_2CA3&PID_0020&MI_{mi:02d}\\8&{tag}&0&{mi:04d}'
            if mi == 4 and inst not in bound:
                out.append(node(inst, f'MI{mi:02d}', service='', problem=28, parent=parent))
            else:
                out.append(node(inst, f'MI{mi:02d}', service='WinUSB' if mi == 4 else 'libusb0_device',
                                parent=parent))
        devs.append(out)
    return [n for d in (devs if g3_first else devs[::-1]) for n in d]


def both_stock_scene(g3_first):
    bound = []
    scene = Scene(12, lambda t: both_stock_devices(g3_first, bound),
                  per_node={STOCK_G3: FakeDevice('E3T ZV902 Goggles3-SIMULATED'),
                            STOCK_INT: FakeDevice('E3T ZV901 Integra-SIMULATED')})
    scene.setups, scene.forbidden_setup = bound, STOCK_INT_MI04
    return scene


SCENES['both_stock_integra_first'] = lambda: both_stock_scene(False)
SCENES['both_stock_g3_first'] = lambda: both_stock_scene(True)
REFUSAL_SCENES = {'n3_refused', 'integra_refused'}


class Done(Exception):
    pass


def start_notice():
    """The launcher's main() twice (APPDATA, LOCALAPPDATA and the home folder in a temp folder, an old consent.json
    from 1.2.x there, so this PC's own Analog FPV panel state, logs and update check stay out); reach_service_mode is replaced by a recorder, so no packet can go anywhere. Each start prints
    the short notice first and goes straight on to service mode; input() raises if anything asks;
    the old consent.json is not read, changed or removed."""
    import builtins
    import os
    import tempfile
    from pathlib import Path

    import deploy_goggles3 as deploy
    tmp = tempfile.mkdtemp(prefix='sgl-notice-')
    old = Path(tmp) / 'ShramkoGogglesLink' / 'consent.json'
    old.parent.mkdir(parents=True)
    old.write_text('{"accepted": true, "text_sha256": "from-1.2.x"}', encoding='utf-8')
    # every per-user folder the start path reads: APPDATA (consent), LOCALAPPDATA (Analog FPV panel state, logs,
    # update check) and the home folder they fall back to (Path.home, expanduser) when LOCALAPPDATA is not set
    user_dirs = {'APPDATA': tmp, 'LOCALAPPDATA': str(Path(tmp, 'Local')), 'USERPROFILE': str(Path(tmp, 'home')),
                 'HOME': str(Path(tmp, 'home'))}
    for d in user_dirs.values():
        Path(d).mkdir(exist_ok=True)
    saved_env = {k: os.environ.get(k) for k in user_dirs}
    # the one-copy guard is PC-wide (Windows: the mutex Global\ShramkoGogglesLink-1): the owner's own program window
    # on this PC holds it, and main() then exits "already running" (rc 3). The scene's starts take a guard of their
    # own name with the program's own guard code (as tests/conftest.py does); explicit names stay as they are.
    import instance_guard
    real_acquire = instance_guard.acquire
    own_guard = '%s-simulation-%d' % (instance_guard.DEFAULT_NAME, os.getpid())
    held = []

    def acquire(name=instance_guard.DEFAULT_NAME, log=None, kernel32=None):
        guard = real_acquire(own_guard if name == instance_guard.DEFAULT_NAME and kernel32 is None else name,
                             log, kernel32)
        if guard is not None:
            held.append(guard)
        return guard
    # the start path refuses while DJI Assistant 2 runs on this PC (winpnp.dji_assistant_processes, the real process
    # list): the scene's PC runs none, as in tests/conftest.py
    import winpnp
    real_dji = (winpnp.dji_assistant_processes, getattr(winpnp, 'dji_named_processes', None))
    update_notice = app._update_notice()     # the update check's cache refresh would ask GitHub: recorded, not sent
    saved = (sys.argv, getattr(update_notice, 'check_once', None), app.reach_service_mode, app.start_log,
             app.environment_report, deploy.Adb, deploy.find_adb, builtins.input, app.say,
             app.window_default, app.cli_console)
    calls, asked, shown = [], [], []

    def reach(adb, first=True):
        calls.append('service mode')
        raise Done()

    def ask(prompt=''):
        asked.append(prompt)
        raise EOFError('the start path asked a question')

    def say(text=''):
        shown.append(text)
        print(f'[window] {text}', flush=True)

    def run():
        try:
            app.main()
        except Done:
            return 'reached service mode'
        except app.Fatal as e:
            print(f'[window] {e}', flush=True)
            return 'refused'
        except SystemExit as e:             # a refusal by exit code (3: another copy) fails this scene, not G3
            return f'exit {e.code}'
        finally:
            # Each simulated start represents a fresh process. Release only its own locks.
            while held:
                held.pop().release()
        return 'returned'

    os.environ.update(user_dirs)
    instance_guard.acquire = acquire
    winpnp.dji_assistant_processes = winpnp.dji_named_processes = lambda: []
    sys.argv = ['shramko_goggles_link.py']
    if update_notice is not None:
        update_notice.check_once = lambda *a, **k: calls.append('update check')
    app.reach_service_mode, app.start_log, app.environment_report = reach, lambda: None, lambda: ''
    deploy.Adb, deploy.find_adb = (lambda path: object()), (lambda explicit=None: 'adb-simulated')
    builtins.input, app.say = ask, say
    # train GUI stage 4 (lead 25): a start with no options opens the program window on Windows; this scene checks
    # the console's start notice, so it takes the console path and never allocates a console of its own.
    app.window_default, app.cli_console = (lambda: False), (lambda: 'had')
    print('\n' + '=' * 30 + ' scene: start_notice ' + '=' * 30, flush=True)
    try:
        # The simulated console never starts capture. Keep the host's Wayland checks out of this scene.
        with patch.dict(os.environ, XDG_SESSION_TYPE='x11'):
            r1 = run()
            r2 = run()
    finally:
        (sys.argv, check_once, app.reach_service_mode, app.start_log, app.environment_report, deploy.Adb,
         deploy.find_adb, builtins.input, app.say, app.window_default, app.cli_console) = saved
        for k, v in saved_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        if update_notice is not None:
            update_notice.check_once = check_once
        instance_guard.acquire = real_acquire
        winpnp.dji_assistant_processes = real_dji[0]
        if real_dji[1] is None:
            del winpnp.dji_named_processes
        else:
            winpnp.dji_named_processes = real_dji[1]
    text = app.start_notice_text()
    printed = sum(s == text for s in shown)
    kept = old.read_text(encoding='utf-8') == '{"accepted": true, "text_sha256": "from-1.2.x"}'
    ok = (r1 == r2 == 'reached service mode' and calls.count('service mode') == 2 and not asked and printed == 2 and kept
          and shown[0] == text)
    print(f'[simulation] start_notice: two starts -> {r1}, {r2}; notice printed {printed}x, questions '
          f'asked {len(asked)}, old consent.json untouched {kept} -> {"PASS" if ok else "FAIL"}', flush=True)
    return ok


def window_closed():
    """Lane t1-d: the stream runs, the user closes the window. The real deadman handler gets
    CTRL_CLOSE_EVENT and sends its one stop request to a recording adb; then the real
    natartos_watchdog.sh runs on made-up goggles (tests/watchdog_harness.py, needs a POSIX sh) that see
    the stop request and the PC gone, and brings them back: receiver stopped, stock dji_glasses,
    /vendor ro, one SELinux write. Nothing touches a device."""
    import tempfile

    import deadman
    import deploy_goggles3 as deploy
    sys.path.insert(0, str(REPO / 'tests'))
    import watchdog_harness as wh

    print('\n' + '=' * 30 + ' scene: window_closed ' + '=' * 30, flush=True)

    class RecordingAdb:
        calls = []

        def shell(self, cmd, check=False, timeout=60):
            self.calls.append(cmd)
            return ''
    adb, exits = RecordingAdb(), []
    dm = deadman.Deadman(lambda timeout: deploy.request_stop(adb, timeout=timeout), lambda: True,
                         log=lambda s: print(f'[pc] {s}', flush=True), exit=exits.append)
    t0 = time.monotonic()
    print('[window] the user closes the console window (CTRL_CLOSE_EVENT)', flush=True)
    dm.on_ctrl(deadman.CTRL_CLOSE)
    took = time.monotonic() - t0
    pc_ok = adb.calls == [deploy.WD_STOP_REQUEST] and exits == [deadman.EXIT_CODE] and took < deadman.EXIT_BUDGET_S
    print(f'[pc] commands to the goggles: {adb.calls}; exit {exits} after {took:.2f} s', flush=True)
    if wh.find_sh() is None:
        print('[simulation] window_closed: no POSIX shell here, goggles side skipped', flush=True)
        g_ok = True
    else:
        g = wh.Goggles(tempfile.mkdtemp(prefix='sgl-wd-'))
        g.put('tmp/natartos_watchdog.stop', '')          # what the PC's one command wrote
        g.hook(wh.drop_client_at(1))                     # the program is gone: adbd closes the connection
        r = g.run()
        for ln in g.log().splitlines():
            print(f'[goggles] {ln}', flush=True)
        g_ok = (r.returncode == 0 and 'the PC asked to stop' in g.log() and len(g.writes()) == 1
                and g.read('sim/word').strip() == wh.ENFORCING and g.read('sim/svc').strip() == 'running')
    ok = pc_ok and g_ok
    print(f'[simulation] window_closed: PC side {"ok" if pc_ok else "FAIL"}, goggles side '
          f'{"ok" if g_ok else "FAIL"} -> {"PASS" if ok else "FAIL"}', flush=True)
    return ok


def run_scene(name):
    if name == 'start_notice':
        return start_notice()
    if name == 'window_closed':
        return window_closed()
    scene = SCENES[name]()

    def fake_nodes(present=True):
        if scene.t() > scene.seconds:
            raise Done()
        return scene.extra(scene.t()) if present else []

    class FakeLink:
        driver = 'simulated'
        iface_summary = ['4 ff/43/01']
        adb_mode = False

        def detect(self):
            time.sleep(0.5)
            if scene.answers(scene.t()):
                return dict(handshake_ok=True, model='DJI Goggles 3', firmware='01.00.1400', device_id='zv902')
            return {}

        def enable(self, log=print):
            raise Done()

    class FakeAdb:
        def find_goggles(self):
            if scene.t() > scene.seconds:
                raise Done()
            return None

        def kill_server(self):
            pass

    def fake_open(cls, *args, **kwargs):
        if scene.per_node is not None:
            # These fixtures model Windows PnP. Linux would otherwise query the host's libusb.
            with patch.object(goggles_usb, 'sys', platform='win32'):
                return REAL_OPEN.__func__(cls, *args, **kwargs)
        if scene.no_driver is not None:
            raise goggles_usb.NoDriver(scene.no_driver or None, 'simulated: no driver on the control interface')
        if scene.device is not None:
            return REAL_GOGGLES([FakeDumlLink(scene.device)], ['4 ff/43/01'], driver='simulated', n_devices=1)
        return FakeLink()

    def fake_setup(instance_id, model, why):
        print('[simulation] the driver setup would run now for %s (%.0f s into the scene)'
              % (instance_id, scene.t()), flush=True)
        if getattr(scene, 'setups', None) is not None:
            scene.setups.append(instance_id)
        scene.no_driver = None
        return True

    parent_of = {n['id']: n['parent'] for n in scene.extra(0)}

    def fake_winusb_link(path):
        return FakeDumlLink(scene.per_node[parent_of[path]])

    import usb.core
    import usb.util
    real_usb0 = (usb.core.find, usb.util.get_string, goggles_usb._libusb0_backend, goggles_usb._system32,
                 goggles_usb.libusb0_dlls, goggles_usb.Libusb0Link)
    usb.core.find = lambda **kw: list(scene.usb0 or ()) if kw.get('find_all') else None
    if scene.usb0 is not None:
        usb.util.get_string = lambda dev, idx: dev.strings.get(idx)
        goggles_usb._libusb0_backend = lambda dll: type('Be', (), {'shramko_layout': {'name': 'simulated'}})()
        goggles_usb._system32 = lambda name: 'C:\\SIMULATED\\' + name
        goggles_usb.libusb0_dlls = lambda: []
        goggles_usb.Libusb0Link = lambda dev, iface, ep_out, ep_in, dll: FakeDumlLink(dev.fake)
    real_winusb = (winpnp.interface_guids, winpnp.interface_path, goggles_usb.WinUsbLink)
    real_assistant = winpnp.dji_assistant_processes
    winpnp.dji_assistant_processes = lambda: []        # the scenes do not depend on what runs on this PC
    # nor on what is plugged into it: the tinkerglass guard (top of every reach_service_mode round) reads the real
    # interfaces under tinkerglass' GUID (SetupAPI), so real goggles in tinkerglass' USB mode stopped every scene.
    # The scene's PC publishes none; the guard's hardware-ID check still runs, on the scene's nodes (fake_nodes).
    real_tg_paths = tinkerglass_guard._windows_paths
    tinkerglass_guard._windows_paths = lambda guid=tinkerglass_guard.TG_GUID: []
    winpnp.interface_guids = lambda inst: ['{SIMULATED}']
    winpnp.interface_path = lambda guid, inst: inst
    goggles_usb.WinUsbLink = fake_winusb_link
    winpnp.usb_nodes = fake_nodes
    winpnp.known_goggles = lambda: []
    goggles_usb.Goggles.open = classmethod(fake_open)
    app.setup_winusb = fake_setup
    real_sleep = time.sleep
    print('\n' + '=' * 30 + ' scene: %s ' % name + '=' * 30, flush=True)
    refused = False
    adb = getattr(scene, 'adb', None)
    env_before = os.environ.get('SHRAMKO_GOGGLES')
    if adb is not None:
        os.environ['SHRAMKO_GOGGLES'] = scene.env
    try:
        app.reach_service_mode(adb or FakeAdb())
        if adb is not None:
            ok = adb.transport == scene.want_transport
            print(f'[simulation] {name}: --goggles {scene.env}: adb device taken: {adb.serial} transport '
                  f'{adb.transport} (wanted transport {scene.want_transport}) -> {"PASS" if ok else "FAIL"}',
                  flush=True)
            return ok
    except Done:
        if adb is not None:
            print(f'[simulation] {name}: --goggles {scene.env}: not found in time -> FAIL', flush=True)
            return False
    except app.Fatal as e:
        refused = True
        print(f'[window] {e}', flush=True)
    finally:
        if adb is not None:
            os.environ.pop('SHRAMKO_GOGGLES', None)
            if env_before is not None:
                os.environ['SHRAMKO_GOGGLES'] = env_before
        time.sleep = real_sleep
        winpnp.usb_nodes = REAL_NODES
        winpnp.dji_assistant_processes = real_assistant
        tinkerglass_guard._windows_paths = real_tg_paths
        goggles_usb.Goggles.open = REAL_OPEN
        winpnp.interface_guids, winpnp.interface_path, goggles_usb.WinUsbLink = real_winusb
        (usb.core.find, usb.util.get_string, goggles_usb._libusb0_backend, goggles_usb._system32,
         goggles_usb.libusb0_dlls, goggles_usb.Libusb0Link) = real_usb0
    if adb is not None:     # refused instead of taken
        print(f'[simulation] {name}: --goggles {scene.env}: refused -> FAIL', flush=True)
        return False
    if scene.per_node is not None:
        g3 = next(d for d in scene.per_node.values() if 'ZV902' in d.identity)
        integra = next(d for d in scene.per_node.values() if d is not g3)
        opened_g3 = any(k != (0x00, 0xFF) for k in g3.got)
        forbidden = getattr(scene, 'forbidden_setup', None)
        bad_setup = forbidden is not None and forbidden in scene.setups
        ok = opened_g3 and integra.check() and not bad_setup
        print(f'[simulation] {name}: Goggles 3 node got: {g3.report()}; Integra node got: {integra.report()}'
              + (f'; driver setup on: {", ".join(scene.setups) or "nothing"}' if forbidden else '')
              + f' -> {"PASS" if ok else "FAIL"}', flush=True)
        return ok
    if scene.device is None:
        return True
    ok = refused and scene.device.check()
    print(f'[simulation] {name}: refusal shown: {"yes" if refused else "no"}; '
          f'packets the device got: {scene.device.report()} -> {"PASS" if ok else "FAIL"}', flush=True)
    return ok


REAL_GOGGLES = goggles_usb.Goggles
REAL_OPEN = goggles_usb.Goggles.__dict__['open']


def main():
    # compressed time: the hints come after 4 s and 6 s instead of 12 s and 25 s
    app.HINT_AFTER_S, app.REMIND_EVERY_S, app.SILENT_HINT_S = 4, 6, 6
    failed = [name for name in (sys.argv[1:] or [*SCENES, 'start_notice', 'window_closed']) if not run_scene(name)]
    if failed:
        print(f'[simulation] FAILED: {", ".join(failed)}', flush=True)
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
