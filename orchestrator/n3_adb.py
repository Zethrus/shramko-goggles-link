"""Lane n3-b / 181-n3: wake the N3 up over USB and open a root command channel
over the STOCK RNDIS composition, without ever changing the USB composition.

The N3 answers the DUML port but refuses the bridge (`device_profiles.py`
keeps it `refused` until this lane has been measured on real hardware). It
does expose a command channel: the log-export service runs a shell command
that arrives in a `0x19/0x31` packet, so this module

  1. refuses before any USB activity unless the user's firmware is one where a
     user got the picture (`n3_firmware.gate_refusal`, bug B-063),
  2. opens the DUML port through libusb once (any driver),
  3. starts a command listener on 192.168.60.2:4444 over the stock RNDIS link,
  4. stops if the Windows RNDIS adapter is absent, disabled or Code 28.

It does NOT run `setprop sys.usb.config`: the gadget teardown/rebuild under the
one DJI VID/PID was the Windows RNDIS surprise-removal bluescreen (bug B-063).
Streaming the picture over this stock RNDIS link is the E420Z / plisek98 path;
what still has to be built for it is in docs/wip/181-n3-gate.md. Nothing is
written outside /data.
"""
import base64
import os
import socket
import sys
import time

import duml
import n3_firmware


SHELL_HOST = '192.168.60.2'
SHELL_PORT = 4444
DUML_EPS = (0x04, 0x85)          # the log-export port of the N3
TMP = '/data/local/tmp'

# The stock N3 boot script sets this composition. We never change it (bug B-063): the
# gadget teardown/rebuild under the same VID/PID was the Windows RNDIS bluescreen.
USB_NO_ADB = 'rndis,mass_storage,bulk,acm'

REACH_S = 20.0        # wait for the command port to answer
CHUNK = 700           # base64 bytes per command; the listener line-buffers

STOP_ROOT_SH = """#!/system/bin/sh
# Close the command listener: kill the "nc -l" listener AND its respawn wrapper, so the
# listener does not come back. They run in the dji_services PID namespace, where their
# PID is not visible (the column is '-'), so they are matched by command line, exactly
# like the DUML stop command does; the loop covers re-arming nc mid-kill. Then remove itself.
i=0
while [ "$i" -lt 3 ]; do
    pkill -9 -f 'nc -l' 2>/dev/null
    sleep 1
    i=$((i + 1))
done
rm -f %s/stop_root.sh
""" % TMP

STOP_REVERT_SH = """#!/system/bin/sh
D=%s
# --stop: kill the command listener (nc + its respawn wrapper) and bring the stock screen
# back. It does NOT touch sys.usb.config: we never changed the USB composition (bug B-063),
# so there is nothing to put back there. The leading sleep lets the "started" reply reach
# the PC first. The listener and its wrapper run in the dji_services PID namespace, where
# their PID is not visible (the column is '-'), so they are killed by command line, exactly
# like the DUML stop command does; the loop covers re-arming nc mid-kill.
sleep 2
i=0
while [ "$i" -lt 3 ]; do
    pkill -9 -f 'nc -l' 2>/dev/null
    sleep 1
    i=$((i + 1))
done
# The video path (--experimental-n3-stream) leaves our receiver holding the screen: SIGKILL it BY ITS
# FULL PATH (lead decision 4, review 39: never a bare process name, never a guessed PID, so a user's
# separately installed OpenN3Display in its own folder is never touched), bring the DJI screen
# back the way OpenN3Display does (set the dji.glasses_service property back to 1, not the old service
# start), and remove our own folder so nothing of ours is left behind. --stop never stopped the DJI
# service before, so it could not recover a stopped video.
pkill -9 -f $D/shramko-n3/n3_video0_rx 2>/dev/null
setprop dji.glasses_service 1
rm -rf $D/shramko-n3
# Confirm the DJI screen came back (larynai: --stop must not leave a black eye). If dji_glasses is not
# "running", leave a one-line verdict an N3 tester can read that tells the user to power-cycle.
sleep 1
if [ "$(getprop init.svc.dji_glasses)" != "running" ]; then
    echo "the DJI screen did not come back; switch the goggles off and on" >> $D/stop_revert.log
fi
# run_detached appends .out to the full script name. Keep the failure report.
rm -f $D/stop_root.sh $D/stop_root.sh.b64 $D/stop_revert.sh.b64 $D/stop_revert.sh.out
rm -f $D/stop_revert.sh
""" % TMP


N3 = 'zv300'


class ActivationError(RuntimeError):
    pass


def say(text):
    print(text, flush=True)


def push_script(name, text, log=say, one_shot=None):
    """Write a script into TMP with base64 (no quoting hazards, no dd)."""
    shot = one_shot or (lambda c: globals()['one_shot'](c))
    raw = '%s/%s.b64' % (TMP, name)
    dst = '%s/%s' % (TMP, name)
    # /data/local/tmp does not exist on some stock N3 firmware; mkdir -p is a no-op
    # when it is already there.
    shot('mkdir -p %s; rm -f %s %s' % (TMP, dst, raw))
    b64 = base64.b64encode(text.encode('utf-8')).decode('ascii')
    for i in range(0, len(b64), CHUNK):
        shot("printf '%s' '%s' >> %s" % ('%s', b64[i:i + CHUNK], raw))
    out = shot('base64 -d %s > %s && chmod 755 %s && wc -c < %s'
               % (raw, dst, dst, dst))
    want = len(text.encode('utf-8'))
    got = ''
    for line in out.splitlines():
        line = line.strip()
        if line.isdigit():
            got = line
    if not got or int(got) != want:
        log('[n3] %s: expected %d bytes, the goggles wrote %r'
            % (name, want, got or '?'))
        return None
    log('[n3] %s: %d bytes -> %s' % (name, want, dst))
    return dst


def spawn_shell(link, log=say, drain_ms=250, wait_ms=2500, sleeper=time.sleep):
    """Ask the log-export service for a command listener on TCP 4444.

    Sends the stop command first so two listener loops never compete for the
    same port, exactly like the reference tools do. The reply bytes are logged
    (ack + payload hex) so a failure is self-diagnosing: the handler answers 00
    when system() returned 0 (the command ran), e8 when the "busybox df | grep"
    probe found no usable SD (the shell still ran), e0 when there is no handler.
    """
    for _ in range(64):
        if not link.read(65536, drain_ms):
            break

    def send_and_collect(cmd, ms):
        link.write(duml.n3_cmd_pkt(cmd), timeout_ms=1500)
        deadline = time.monotonic() + ms / 1000.0
        raw = b''
        while time.monotonic() < deadline:
            chunk = link.read(65536, 250)
            if not chunk:
                continue
            raw += chunk
        return raw

    stop_reply = duml.describe_n3_replies(send_and_collect(duml.N3_STOP_CMD, wait_ms))
    log('[n3] stop command: %s' % (stop_reply or 'no reply'))
    sleeper(0.6)
    shell_reply = duml.describe_n3_replies(send_and_collect(duml.N3_SHELL_CMD, wait_ms))
    log('[n3] listener command: %s' % (shell_reply or 'no reply (still listening?)'))
    return bool(shell_reply)


def one_shot(cmd, host=SHELL_HOST, port=SHELL_PORT, timeout=8.0, connector=None):
    """Run one command on the command listener, return what it printed."""
    open_it = connector or (lambda a, timeout: socket.create_connection(a, timeout=timeout))
    conn = open_it((host, port), timeout=timeout)
    marker = '__GGL_DONE_%d_' % (int(time.time() * 1000) % 100000000)
    want = marker.encode('utf-8')
    buf = b''
    try:
        conn.sendall(('%s\necho %s\n' % (cmd, marker)).encode('utf-8'))
        deadline = time.monotonic() + timeout
        while want not in buf:
            left = deadline - time.monotonic()
            if left <= 0:
                break
            try:
                conn.settimeout(left)
                chunk = conn.recv(4096)
            except (socket.timeout, OSError):
                break
            if not chunk:
                break
            buf += chunk
    finally:
        try:
            conn.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        conn.close()
    return buf.decode('utf-8', 'replace').split(marker)[0].strip()


def wait_for_shell(host=SHELL_HOST, timeout=REACH_S, connector=None, log=say):
    """Wait until the command listener accepts a connection."""
    open_it = connector or (lambda a, timeout: socket.create_connection(a, timeout=timeout))
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            conn = open_it((host, SHELL_PORT), timeout=4)
            conn.close()
            return True
        except OSError:
            time.sleep(1.0)
    log('[n3] %s:%d did not answer in %d s' % (host, SHELL_PORT, int(timeout)))
    return False


def run_detached(path, log=say, one_shot=None):
    """Start a script so it survives the connection closing."""
    shot = one_shot or globals()['one_shot']
    out = shot('setsid sh %s >%s.out 2>&1 < /dev/null & sleep 1; echo started' % (path, path))
    log('[n3] %s: %s' % (path, out or 'no reply'))
    return out.strip() == 'started'


# fw 06 does not DHCP the host, so the goggles' RNDIS link stays at APIPA (169.254.x.x) and
# 192.168.60.2 is unreachable; fw 09 hands the PC a 192.168.60.x address by itself. Give the DJI
# adapter 192.168.60.1/24 when the PC has no address on that subnet, so activation works on both
# firmware lines. Adapted from Prepare-Usb.ps1 of goggle-3-liveview by knpuma (MIT License, Copyright (c) 2026
# Goggle 3 LiveView contributors; https://github.com/knpuma/goggle-3-liveview, the notice is in THIRD_PARTY.md).
_PS_HOST_IP = r'''
$ErrorActionPreference = 'Stop'
try {
    $devices = @(Get-CimInstance Win32_NetworkAdapter | Where-Object {
        $_.PNPDeviceID -match '^USB\\VID_2CA3&PID_0020(?:&|\\)'
    })
    if ($devices.Count -eq 0) { Write-Output 'RESULT=NOTFOUND'; exit 0 }
    if ($devices.Count -gt 1) { Write-Output 'RESULT=MULTIPLE'; exit 0 }
    $device = $devices[0]
    if ($device.ConfigManagerErrorCode -ne 0) { Write-Output 'RESULT=INACTIVE'; exit 0 }
    $adapter = Get-NetAdapter -IncludeHidden | Where-Object { $_.InterfaceGuid.ToString().Trim('{}') -eq $device.GUID.Trim('{}') }
    if (@($adapter).Count -ne 1) { Write-Output 'RESULT=NOTREADY'; exit 0 }
    $index = $adapter.ifIndex
    $has = @(Get-NetIPAddress -InterfaceIndex $index -AddressFamily IPv4 -ErrorAction SilentlyContinue |
        Where-Object { $_.IPAddress -like '192.168.60.*' })
    if ($has.Count -gt 0) { Write-Output 'RESULT=HASIP'; exit 0 }
    $conflict = Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue |
        Where-Object { $_.IPAddress -eq '192.168.60.1' -and $_.InterfaceIndex -ne $index }
    if ($conflict) { Write-Output 'RESULT=CONFLICT'; exit 0 }
    New-NetIPAddress -InterfaceIndex $index -IPAddress '192.168.60.1' -PrefixLength 24 -AddressFamily IPv4 | Out-Null
    Write-Output 'RESULT=SET'
    exit 0
}
catch {
    Write-Output 'RESULT=ERROR'
    exit 0
}
'''


def ensure_host_ip(log=say):
    """Make the PC reachable on the goggles' 192.168.60.x subnet before the command port is used.

    fw 09 DHCPs the host an address there by itself; fw 06 does not, so the RNDIS link stays at
    APIPA and 192.168.60.2:4444 is unreachable. This gives the DJI adapter 192.168.60.1/24 only
    when the PC has no address on that subnet. Returns the outcome ('SET', 'HASIP', 'NOTFOUND',
    'ERROR', ...) so the caller can stop early on a dead end with the specific hint it just
    logged; never raises."""
    if sys.platform != 'win32':
        return 'SKIP'
    try:
        import subprocess
        encoded = base64.b64encode(_PS_HOST_IP.encode('utf-16-le')).decode('ascii')
        out = subprocess.run(['powershell', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-EncodedCommand', encoded],
                             capture_output=True, timeout=60)
        # Decode the bytes ourselves with errors='replace' instead of text=True: a cp852 German or
        # Hungarian console (issue #7, Timon-sys; koderkolyok) can hand back bytes the locale decoder
        # rejects, and text=True would raise UnicodeDecodeError before the plain-ASCII RESULT= line is
        # even read, so the host address was silently never set.
        stdout = (out.stdout or b'').decode('utf-8', 'replace')
        result = ''
        for line in stdout.splitlines():
            if line.startswith('RESULT='):
                result = line.strip()[len('RESULT='):]
        if result == 'SET':
            log('[n3] the PC had no 192.168.60.x address (fw 06 does not DHCP one); set 192.168.60.1/24 on the goggles adapter')
        elif result == 'NOTFOUND':
            log('[n3] no DJI network adapter was found: the RNDIS interface of the goggles has no network driver. Device Manager must list a "Remote NDIS based Internet Sharing Device" for the goggles (Windows installs that driver by itself); fix it, then run again')
        elif result == 'ERROR':
            log('[n3] the host address was not set: giving the DJI adapter 192.168.60.1/24 needs Administrator. Run again as Administrator, or set that address on the DJI adapter by hand')
        elif result == 'INACTIVE':
            log('[n3] the DJI network adapter is disabled or in error (Device Manager Code 28): Windows could not start its "Remote NDIS based Internet Sharing Device" driver for the goggles. Stopping so the goggles are not driven further (this is what crashed Windows for a user, bug B-063). Fix the adapter in Device Manager, or power-cycle the goggles, then run again')
        elif result not in ('HASIP', ''):
            log('[n3] the host address was not set automatically (%s); if the port below does not answer, run as Administrator or set 192.168.60.1/24 on the DJI adapter by hand' % result)
        return result
    except Exception as exc:  # noqa: BLE001 - a host-side nicety never breaks the activation
        log('[n3] host address check skipped (%s)' % type(exc).__name__)
        return ''


def activate(link, log=say, connector=None, one_shot=None, sleeper=time.sleep):
    """Open a root command channel on the N3 over the STOCK RNDIS composition, changing nothing
    about the USB composition (bug B-063: the `setprop sys.usb.config` teardown/rebuild under the
    one DJI VID/PID was the Windows RNDIS surprise-removal bluescreen). Returns 0 once the root
    channel answers, else 1. The PC picture over this stock RNDIS link is built on top of this
    channel by n3_video0 (the OpenN3Display path); see docs/wip/181-n3-gate.md.

    181-n3-onebutton (review F2): spawn_shell has started the `nc -l` listener on the goggles, so a failure after it
    (no RNDIS adapter / Code 28, no answer on the port, no reply) is not "nothing to undo": the same DUML stop
    command spawn_shell sends first (`foo;pkill -f 'nc -l'`) goes once over the still-open log-export port before
    it is closed, so no root listener is left behind. The RNDIS adapter is not probed again for it (B-063)."""
    spawn_shell(link, log=log, sleeper=sleeper)
    code = 1
    try:
        code = _after_spawn(log, connector, one_shot, sleeper)
        return code
    finally:
        if code:
            close_spawned_listener(link, log=log)
        try:
            link.close()
        except Exception:
            pass


def close_spawned_listener(link, log=say):
    """Review F2: one DUML stop command over the log-export port (the one spawn_shell sends before its start), so a
    listener this activation started is closed when the channel did not come up. Best effort, one write."""
    try:
        link.write(duml.n3_cmd_pkt(duml.N3_STOP_CMD), timeout_ms=1500)
        log('[n3] the command listener this start opened was closed again over the log-export port.')
    except Exception as exc:  # noqa: BLE001 - the port may be gone already; a power-cycle closes it too
        log('[n3] could not close the command listener (%s); switch the goggles off and on.' % type(exc).__name__)


def _after_spawn(log, connector, one_shot, sleeper):
    """activate's steps after the listener start: host address, the port, the uid. 0 = the root channel answers."""
    # NOTFOUND = no DJI network adapter; ERROR = the host IP could not be set; INACTIVE = the DJI
    # RNDIS adapter is absent, disabled or Device Manager Code 28, i.e. Windows could not start its
    # Remote NDIS driver for the goggles (bug B-063). All three are dead ends: stop here, do not
    # drive the device further, and let the specific hint ensure_host_ip just logged be the answer.
    # (train-181 stopped only on NOTFOUND/ERROR and kept probing a Code-28 adapter, which is what
    # the B-063 tester hit; INACTIVE is now a stop too.)
    if ensure_host_ip(log=log) in ('NOTFOUND', 'ERROR', 'INACTIVE'):
        return 1
    if not wait_for_shell(connector=connector, log=log):
        log('[n3] the command port never answered. Is the PC on 192.168.60.1?')
        return 1
    shot = one_shot or (lambda c: globals()['one_shot'](c, connector=connector))
    # The listener shell can need a moment after nc comes up and wait_for_shell's probe connection
    # closed; retry so the channel line shows the uid, not a misleading "no reply" (koderkolyok).
    who = ''
    for _ in range(3):
        try:
            who = shot('id')
        except OSError:
            who = ''
        if who:
            break
        sleeper(0.5)
    log('[n3] command channel: %s' % (who.splitlines()[0] if who else 'no reply'))
    if not who:
        return 1
    log('[n3] root command channel is up over the stock RNDIS composition; the USB composition was '
        'not changed (bug B-063). It stays open for this session; --stop (or a power-cycle) closes it '
        'again. See docs/n3-firmware.md.')
    return 0


def stop_listener(log=say, connector=None, one_shot=None):
    shot = one_shot or (lambda c: globals()['one_shot'](c, connector=connector))
    push_script('stop_root.sh', STOP_ROOT_SH, log=log, one_shot=shot)
    run_detached('%s/stop_root.sh' % TMP, log=log, one_shot=shot)
    return 0


def stop_and_revert(log=say, connector=None, one_shot=None):
    """Request session cleanup. Acknowledgment only covers dispatch of the helper."""
    ensure_host_ip(log=log)
    shot = one_shot or (lambda c: globals()['one_shot'](c, connector=connector))
    try:
        who = shot('id')
        log('[n3] command channel: %s' % (who.splitlines()[0] if who else 'no reply'))
        if push_script('stop_revert.sh', STOP_REVERT_SH, log=log, one_shot=shot) is None:
            log('[n3] Stop helper transfer failed. Cleanup is unconfirmed.')
            return 1
        acknowledged = run_detached('%s/stop_revert.sh' % TMP, log=log, one_shot=shot)
    except OSError as exc:
        log('[n3] Stop request interrupted (%s). Cleanup is unconfirmed. '
            'Switch the goggles off and on and check the DJI screen. Files may remain.' % type(exc).__name__)
        return 1
    if not acknowledged:
        log('[n3] No clear reply to the stop request. Cleanup is unconfirmed.')
        return 1
    log('[n3] Stop request acknowledged. File removal and screen recovery remain unverified.')
    return 0


def _libusb0_dlls(log=say):
    """The libusb0 driver DLLs to try, the device's own driver first. open_link and
    in_adb_composition share this so both look at the same set of drivers."""
    import goggles_usb
    dlls = []
    try:
        import winpnp
        node = winpnp.pick_device(winpnp.usb_nodes())
        service = (node.get('service') or '').lower()
        found = goggles_usb._system32(service + '.dll') if service else ''
        if found:
            dlls.append(found)
    except Exception as exc:
        log('[n3] looking for the driver ourselves: %s' % exc)
    for path in goggles_usb.libusb0_dlls():
        if os.path.basename(path).lower() not in [os.path.basename(d).lower() for d in dlls]:
            dlls.append(path)
    return dlls


def in_adb_composition(log=say):
    """True when the N3 is already in the USB composition that carries adb. The activation command
    is not needed then, and the video path (--experimental-n3-stream) can talk to it over adb right away."""
    if sys.platform != 'win32':
        return False
    import goggles_usb
    wanted = {DUML_EPS}
    for dll in _libusb0_dlls(log):
        try:
            _links, _summary, adb_links, _count, _layout = goggles_usb._libusb0_links(dll, wanted)
        except Exception:
            continue
        if adb_links:
            return True
    return False


def open_link(log=say):
    """Open the N3 log-export port on Windows, whatever driver it has.

    `Goggles.open()` refuses the N3 on purpose (the bridge is not verified
    there), so this lane picks the port out of libusb itself: every libusb0
    driver DLL that is installed gets a look, and the interface with
    endpoints 0x04/0x85 is the one we need.
    """
    if sys.platform != 'win32':
        raise ActivationError('run this on Windows: the N3 libusb driver must be installed there')
    import goggles_usb
    wanted = {DUML_EPS}
    for dll in _libusb0_dlls(log):
        try:
            links, _summary, adb_links, _count, _layout = goggles_usb._libusb0_links(dll, wanted)
        except Exception as exc:
            log('[n3] %s: %s' % (os.path.basename(dll), type(exc).__name__))
            continue
        if adb_links:
            raise ActivationError(
                'the goggles are already in the USB composition with adb, so the command is not needed; see python orchestrator/status.py')
        for link in links:
            log('[n3] port %s' % link.label)
            link.open()
            return link
    raise ActivationError(
        'the N3 does not answer over DUML. Check the cable and the driver (Zadig -> libusb0), '
        'then repeat. The goggles must be turned on.')


NOT_ALONE_N3 = ('This mode is only for a DJI Goggles N3 that is the one DJI device on USB. %s '
                'Nothing was sent to it.')


def refuse_usb(usb=None):
    """None when the one DJI device on USB is a DJI Goggles N3, by its name on the bus; otherwise the refusal.

    The Goggles 3, the Integra and the N3 share the USB id and some interface layouts, so `open_link`, which finds
    the port by its endpoints, cannot tell them apart. Asked before the port is opened: until it says None, no packet
    leaves (review of #235)."""
    if usb is None:
        try:
            import winpnp
            usb = [(d.get('bus_name') or '', d.get('code')) for d in winpnp.dji_devices()]
        except Exception as exc:  # noqa: BLE001 - an unreadable USB list is a refusal, never a guess
            return NOT_ALONE_N3 % ('The USB list could not be read (%s).' % type(exc).__name__)
    if not usb:
        return NOT_ALONE_N3 % 'No DJI device was found.'
    import device_profiles
    names = [device_profiles.lookup(code).name if code else 'an unknown DJI device' for _name, code in usb]
    if len(usb) > 1:
        return NOT_ALONE_N3 % ('%d DJI devices were found (%s): disconnect the others.' % (len(usb), ', '.join(names)))
    return None if usb[0][1] == N3 else NOT_ALONE_N3 % ('Found: %s.' % names[0])


def run(log=say, stop=False, usb=None, firmware=None):
    """Entry point for --experimental-n3-adb. `usb`: [(bus name, model code)] instead of the Windows
    list (tests). `firmware`: the N3 firmware the user gave (console --n3-firmware= / the window's
    pick); the gate refuses before any USB activity on every firmware but the confirmed-safe ones."""
    log('[n3] wake-up: 0x%04x -> 0x%04x' % (duml.VID, duml.PID))
    if stop:
        # --stop goes over the command listener (TCP), not the DUML port, and is always allowed:
        # undoing must work whatever the firmware is.
        return stop_and_revert(log=log)
    # The firmware gate runs before ANY USB activity (no libusb open, no RNDIS traffic): bug B-063.
    refusal = n3_firmware.gate_refusal(firmware)
    if refusal:
        log('[n3] %s' % refusal)
        return 1
    why = refuse_usb(usb)
    if why:
        log('[n3] %s' % why)
        return 1
    try:
        link = open_link(log)
    except ActivationError as exc:
        log('[n3] %s' % exc)
        return 1
    except Exception as exc:
        log('[n3] %s: %s' % (type(exc).__name__, exc))
        return 1
    try:
        return activate(link, log=log)
    except OSError as exc:
        log('[n3] connection lost: %s' % exc)
        return 1
    finally:
        try:
            link.close()
        except Exception:
            pass


# --- fw 11/13 d6 wall probe: the payload sweep -------------------------------
# Adapted from E420Z/DJI-GOGGLE-N3-ADB-ROOT-SHELL-APP exploit/probe_payload_sweep.py
# (its PR #4, unmerged). On fw 0900 and 1300 a benign 'foo' answers e8 (the handler
# ran it), while the injection payloads answered d6 on fw 1300 before the app-side
# fixes. This sends a short list of candidate strings, in increasing "suspicion"
# order, to find which feature triggers the rejection: length, the ';' character
# specifically, or shell metacharacters in general. Every candidate is READ-ONLY or a
# no-op if it ran (touches nothing outside the blackbox dir, never /system or
# /vendor); the d6 vs non-d6 boundary is the finding, and nothing is escalated from
# it. See docs/research/n3/N3_D6_FW11_WALL.md, "Next probes" item 2.
SWEEP_CASES = (
    ('plain-short', 'foo'),
    ('plain-long', 'foo' + 'x' * 40),          # isolates length alone
    ('dot', 'foo.bar'),
    ('slash', 'foo/bar'),
    ('space', 'foo bar'),
    ('semicolon-noop', 'foo;true'),            # ';' present, harmless command
    ('semicolon-empty', 'foo;'),               # ';' with nothing after
    ('pipe-noop', 'foo|true'),
    ('ampersand-noop', 'foo&true'),
    ('dollar-paren-noop', 'foo$(true)'),
    ('backtick-noop', 'foo`true`'),
    ('redirect-devnull', 'foo>/dev/null'),
    ('double-amp-noop', 'foo&&true'),
)

SWEEP_KNOWN = {
    0x00: 'success (system() ran)',
    0xe8: 'ran literally (no SD / expected benign result)',
    0xe0: 'no handler here',
    0xd7: 'exporter busy',
    0xd6: 'rejected (the d6 wall)',
}


def sweep_payloads(link, log=say, sleeper=time.sleep, wait_s=1.2, gap_s=0.6):
    """Send the payload sweep over the blackbox command channel and log what each
    candidate is answered with. Returns (rejected, accepted) label lists. Nothing is
    written to the goggles: every case is a no-op even if the handler runs it."""
    log('[n3] payload sweep: %d candidates over the blackbox command channel; each is a no-op if it runs'
        % len(SWEEP_CASES))
    for _ in range(64):
        if not link.read(65536, 150):
            break
    seq = 0xa000
    rejected, accepted = [], []
    for label, path in SWEEP_CASES:
        seq += 1
        for _ in range(2):
            if not link.read(65536, 75):       # clear stale traffic before each send
                break
        link.write(duml.n3_cmd_pkt(path, seq), timeout_ms=800)
        deadline = time.monotonic() + wait_s
        raw = b''
        while time.monotonic() < deadline:
            chunk = link.read(65536, 250)
            if chunk:
                raw += chunk
        replies = [(ack, payload) for ack, cs, cid, payload in duml.iter_frames(raw)
                   if (cs, cid) == (duml.N3_CMD_SET, duml.N3_CMD_ID)]
        if not replies:
            log('[n3] sweep %-18s path=%-22r -> no reply' % (label, path))
            sleeper(gap_s)
            continue
        for ack, payload in replies:
            body = payload[0] if payload else None
            desc = SWEEP_KNOWN.get(body, 'unknown code') if body is not None else 'no body byte'
            log('[n3] sweep %-18s path=%-22r -> ack=%02x body=%s (%s)'
                % (label, path, ack, ('%02x' % body) if body is not None else '--', desc))
            if body == 0xd6:
                rejected.append(label)
            elif body is not None:
                accepted.append(label)
        sleeper(gap_s)
    log('[n3] sweep rejected (d6): %s' % (', '.join(rejected) or 'none'))
    log('[n3] sweep not rejected: %s' % (', '.join(accepted) or 'none'))
    return rejected, accepted


def run_sweep(log=say, usb=None, firmware=None):
    """Entry point for --experimental-n3-sweep: the fw 11/13 d6 wall probe. Opens the N3 log-export
    port and sends the payload sweep over it; nothing is written. The firmware gate still applies
    (bug B-063): the probe opens libusb on the N3, so it runs only on the confirmed-safe firmware,
    never on 1100/1300 -- which means the d6 wall can no longer be probed on hardware from here."""
    log('[n3] wake-up: 0x%04x -> 0x%04x' % (duml.VID, duml.PID))
    refusal = n3_firmware.gate_refusal(firmware)
    if refusal:
        log('[n3] %s' % refusal)
        return 1
    why = refuse_usb(usb)
    if why:
        log('[n3] %s' % why)
        return 1
    try:
        link = open_link(log)
    except ActivationError as exc:
        log('[n3] %s' % exc)
        return 1
    except Exception as exc:
        log('[n3] %s: %s' % (type(exc).__name__, exc))
        return 1
    try:
        sweep_payloads(link, log=log)
        return 0
    except OSError as exc:
        log('[n3] connection lost: %s' % exc)
        return 1
    finally:
        try:
            link.close()
        except Exception:
            pass
