"""N3 activation lane: DUML packet bytes and the command-channel helpers."""
import base64
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))   # the repo root, for shramko_goggles_link

import device_profiles                                                       # noqa: E402
import duml                                                                   # noqa: E402
import n3_adb                                                                 # noqa: E402
import shramko_goggles_link as sl                                             # noqa: E402


SHELL_HEX = ('55c2049f0a5d0090401931010200b0666f6f3b287768696c65207472'
             '75653b20646f20666f72206220696e202f73797374656d2f7862696e'
             '2f62757379626f78202f73797374656d2f62696e2f62757379626f78'
             '202f73797374656d2f62696e2f746f79626f783b20646f205b202d78'
             '202462205d202626202462206e63202d6c202d702034343434202d65'
             '202f73797374656d2f62696e2f736820323e2f6465762f6e756c6c20'
             '262620627265616b3b20646f6e653b20646f6e65202629008d01')
STOP_HEX = ('552604d10a5d009040193101020014666f6f3b706b696c6c202d6620'
            '276e63202d6c27000c82')


class FakeLink:
    """DUML link: records writes, answers each write with one ack frame."""

    def __init__(self, ack=None):
        self.written = []
        self.ack = ack
        self._pending = []

    def read(self, size, timeout_ms=None):
        return self._pending.pop(0) if self._pending else b''

    def write(self, pkt, timeout_ms=None):
        self.written.append(bytes(pkt))
        if self.ack is not None:
            self._pending.append(self.ack)

    def close(self):
        pass


class FakeConn:
    """Socket over the command listener: canned output, then silence."""

    def __init__(self, output):
        self.sent = []
        self.queue = [output.encode('utf-8')] if output else []
        self.closed = False

    def sendall(self, data):
        self.sent.append(data.decode('utf-8', 'replace'))

    def recv(self, size):
        return self.queue.pop(0) if self.queue else b''

    def settimeout(self, seconds):
        pass

    def shutdown(self, how):
        pass

    def close(self):
        self.closed = True


def _log(text):
    pass


def _noop(seconds):
    pass


def test_shell_packet_bytes():
    assert bytes(duml.n3_cmd_pkt(duml.N3_SHELL_CMD)).hex() == SHELL_HEX


def test_stop_packet_bytes():
    assert bytes(duml.n3_cmd_pkt(duml.N3_STOP_CMD)).hex() == STOP_HEX


def test_reassemble_recovers_the_command_payload():
    pkt = bytes(duml.n3_cmd_pkt(duml.N3_SHELL_CMD))
    assert duml.reassemble(pkt) == pkt[4:-2]


def test_waking_spawned_listener():
    ack = bytes(duml.n3_cmd_pkt(duml.N3_SHELL_CMD))
    link = FakeLink(ack=ack)
    assert n3_adb.spawn_shell(link, log=_log, wait_ms=50, sleeper=_noop) is True
    assert len(link.written) == 2
    assert link.written[0] == bytes(duml.n3_cmd_pkt(duml.N3_STOP_CMD))
    assert link.written[1] == bytes(duml.n3_cmd_pkt(duml.N3_SHELL_CMD))


def test_waking_reports_silent_listener():
    link = FakeLink()
    assert n3_adb.spawn_shell(link, log=_log, wait_ms=50, sleeper=_noop) is False
    assert len(link.written) == 2


def test_one_shot_returns_output_before_marker():
    conn = FakeConn('uid=0(root) shell')
    opened = []

    def connector(addr, timeout=None):
        opened.append(addr)
        return conn

    out = n3_adb.one_shot('id', connector=connector, timeout=0.2)
    assert out == 'uid=0(root) shell'
    assert opened == [(n3_adb.SHELL_HOST, n3_adb.SHELL_PORT)]
    assert conn.sent and conn.sent[0].startswith('id\necho ')
    assert conn.closed is True


def test_one_shot_reports_refused_listener():
    def connector(addr, timeout=None):
        raise OSError(10061, 'refused')

    try:
        n3_adb.one_shot('id', connector=connector, timeout=0.2)
    except OSError:
        pass
    else:
        raise AssertionError('a refused listener must raise OSError')


def test_push_script_writes_and_checks_size():
    cmds = []

    def shot(cmd):
        cmds.append(cmd)
        return '4' if 'wc -c <' in cmd else ''

    dst = n3_adb.push_script('demo.sh', 'abcd', log=_log, one_shot=shot)
    assert dst == '%s/demo.sh' % n3_adb.TMP
    joined = '\n'.join(cmds)
    # /data/local/tmp may not exist on stock N3 firmware, so it is created first
    assert 'mkdir -p %s' % n3_adb.TMP in cmds[0]
    assert 'base64 -d %s/demo.sh.b64 > %s/demo.sh' % (n3_adb.TMP, n3_adb.TMP) in joined
    assert "printf '%%s' '%s' >> %s/demo.sh.b64" % (
        base64.b64encode(b'abcd').decode('ascii'), n3_adb.TMP) in joined


def test_push_script_reports_size_mismatch():
    assert n3_adb.push_script('demo.sh', 'abcd', log=_log,
                              one_shot=lambda cmd: '3') is None


def test_wait_for_shell_retries_until_answer(monkeypatch):
    monkeypatch.setattr(n3_adb.time, 'sleep', _noop)
    state = {'n': 0}

    def connector(addr, timeout=None):
        state['n'] += 1
        if state['n'] < 3:
            raise OSError(10061, 'not listening yet')
        return FakeConn('')

    assert n3_adb.wait_for_shell(connector=connector, log=_log, timeout=3.0) is True
    assert state['n'] == 3


def test_run_detached_starts_script():
    cmds = []

    def shot(cmd):
        cmds.append(cmd)
        return 'started'

    path = '%s/stop_root.sh' % n3_adb.TMP
    assert n3_adb.run_detached(path, log=_log, one_shot=shot) is True
    assert cmds[0].startswith('setsid sh %s' % path)


def test_the_module_never_changes_the_usb_composition():
    # bug B-063, decision 3: the `setprop sys.usb.config none` -> rebuild of the gadget under the one
    # DJI VID/PID was the Windows RNDIS surprise-removal bluescreen. It is gone from the whole module.
    with open(n3_adb.__file__, encoding='utf-8') as f:
        src = f.read()
    # the surprise-removal teardown `setprop sys.usb.config none` (and the rebuild after it) is gone;
    # only the doc comments still name the property, never as an executed command.
    assert 'sys.usb.config none' not in src
    assert not hasattr(n3_adb, 'USB_ADB_SH')
    assert not hasattr(n3_adb, 'STOCK_USB_SH')
    assert not hasattr(n3_adb, 'verify_adb')
    assert not hasattr(n3_adb, 'revert')
    # the one stock composition is kept for documentation, never written to the gadget
    assert n3_adb.USB_NO_ADB == 'rndis,mass_storage,bulk,acm'


def test_scripts_are_plain_readable_shell():
    # larynai's test-2 report: netstat -tlnp shows no PID for the listener (dji_services
    # namespace), so the stop scripts kill it by command line like the DUML stop command does.
    assert "pkill -9 -f 'nc -l'" in n3_adb.STOP_ROOT_SH and 'netstat' not in n3_adb.STOP_ROOT_SH
    assert '%s/stop_root.sh' % n3_adb.TMP in n3_adb.STOP_ROOT_SH
    # --stop kills the listener (nc + its respawn wrapper); it does NOT touch sys.usb.config (B-063)
    assert n3_adb.STOP_REVERT_SH.startswith('#!/system/bin/sh')
    assert "pkill -9 -f 'nc -l'" in n3_adb.STOP_REVERT_SH and 'netstat' not in n3_adb.STOP_REVERT_SH
    assert 'setprop sys.usb.config' not in n3_adb.STOP_REVERT_SH  # decision 3: no composition rebuild
    assert 'rm -f $D/stop_revert.sh' in n3_adb.STOP_REVERT_SH
    # review of #235: --stop must also restore the DJI screen the video path took over. The video path
    # is now our OpenN3Display-style receiver (n3_video0_rx), restored its way (setprop dji.glasses_service 1).
    # Lead decision 4 (review 39): the receiver is killed BY ITS FULL PATH, never a bare name and never a PID,
    # and only our own folder is removed, so a separately installed OpenN3Display is never touched.
    assert 'pkill -9 -f $D/shramko-n3/n3_video0_rx' in n3_adb.STOP_REVERT_SH
    assert 'pkill -9 -x n3_video0_rx' not in n3_adb.STOP_REVERT_SH
    assert 'odji' not in n3_adb.STOP_REVERT_SH
    assert 'setprop dji.glasses_service 1' in n3_adb.STOP_REVERT_SH
    assert 'rm -rf $D/shramko-n3' in n3_adb.STOP_REVERT_SH


def test_stop_listener_runs_its_script():
    cmds = []

    def shot(cmd):
        cmds.append(cmd)
        return 'started'

    assert n3_adb.stop_listener(log=_log, one_shot=shot) == 0
    path = '%s/stop_root.sh' % n3_adb.TMP
    assert any(path in c for c in cmds)
    assert any(c.startswith('setsid sh %s' % path) for c in cmds)


def test_stop_and_revert_requests_cleanup_of_its_own_output(monkeypatch):
    monkeypatch.setattr(n3_adb, 'ensure_host_ip', lambda **kw: None)
    cmds = []
    want = str(len(n3_adb.STOP_REVERT_SH.encode('utf-8')))

    def shot(cmd):
        cmds.append(cmd)
        return want if 'wc -c <' in cmd else 'started'

    messages = []
    assert n3_adb.stop_and_revert(log=messages.append, one_shot=shot) == 0
    assert 'remain unverified' in messages[-1]
    assert cmds[0] == 'id'                      # it checked the command channel first
    path = '%s/stop_revert.sh' % n3_adb.TMP
    assert any(path in c for c in cmds)
    launch, = (c for c in cmds if c.startswith('setsid sh %s' % path))
    output = launch.split('>', 1)[1].split()[0]
    assert output == path + '.out'
    cleanup = n3_adb.STOP_REVERT_SH.replace('$D/', n3_adb.TMP + '/')
    removed = {p for line in cleanup.splitlines() if line.startswith('rm -f ') for p in line.split()[2:]}
    assert output in removed
    assert n3_adb.TMP + '/stop_revert.out' not in removed
    assert n3_adb.TMP + '/stop_revert.log' not in removed


@pytest.mark.parametrize('reply', ['', 'not started', 'error\nstarted', 'started twice'])
def test_stop_requires_an_unambiguous_launch_reply(monkeypatch, reply):
    monkeypatch.setattr(n3_adb, 'ensure_host_ip', lambda **kw: None)
    messages = []

    def shot(cmd):
        if 'wc -c <' in cmd:
            return str(len(n3_adb.STOP_REVERT_SH.encode()))
        return 'ok' if cmd == 'id' else reply

    assert n3_adb.stop_and_revert(log=messages.append, one_shot=shot) == 1
    assert any('Cleanup is unconfirmed' in m for m in messages)


@pytest.mark.parametrize('stage', ['printf ', 'base64 -d ', 'setsid '])
def test_stop_reports_interrupted_cleanup(monkeypatch, stage):
    monkeypatch.setattr(n3_adb, 'ensure_host_ip', lambda **kw: None)
    messages = []

    def shot(cmd):
        if cmd.startswith(stage):
            raise ConnectionResetError
        return str(len(n3_adb.STOP_REVERT_SH.encode())) if 'wc -c <' in cmd else 'ok'

    assert n3_adb.stop_and_revert(log=messages.append, one_shot=shot) == 1
    assert 'Cleanup is unconfirmed' in messages[-1]


def test_stop_and_revert_reports_an_unreachable_listener(monkeypatch):
    messages = []
    monkeypatch.setattr(n3_adb, 'ensure_host_ip', lambda **kw: None)

    def shot(cmd):
        raise OSError(10061, 'refused')

    assert n3_adb.stop_and_revert(log=messages.append, one_shot=shot) == 1
    assert any('Cleanup is unconfirmed' in m and 'off and on' in m for m in messages)
    assert not any('nothing to stop' in m for m in messages)


def test_stop_device_script_stops_the_openn3display_receiver():
    # The N3 picture path is now our OpenN3Display-style receiver: --stop must stop it (n3_video0_rx) and
    # bring the DJI screen back OpenN3Display's way (setprop dji.glasses_service 1), not the old eyepiece_bridge.
    # Lead decision 4 (review 39): killed by full path, our own folder removed, OpenN3Display's `odji` untouched.
    script = n3_adb.STOP_REVERT_SH
    assert 'pkill -9 -f $D/shramko-n3/n3_video0_rx' in script
    assert 'pkill -9 -x n3_video0_rx' not in script   # never by bare process name
    assert 'setprop dji.glasses_service 1' in script
    assert 'rm -rf $D/shramko-n3' in script           # only our own folder is removed, nothing left behind
    assert 'odji' not in script                        # a separately installed OpenN3Display is never touched
    assert 'eyepiece_bridge' not in script             # the old adb-reverse bridge is gone from the N3 path
    assert 'start dji_glasses' not in script


def test_n3_stream_mode_follows_the_openn3display_path():
    # The launcher's N3 picture command must drive OpenN3Display's receiver over the stock-RNDIS channel,
    # not the old adb-reverse eyepiece_bridge: it calls n3_video0.run and never opens an adb reverse.
    import inspect
    src = inspect.getsource(sl.n3_stream_mode)
    assert 'n3_video0' in src
    assert 'eyepiece_bridge' not in src
    assert 'adb reverse' not in src
    assert 'in_adb_composition' not in src      # the picture no longer needs the adb composition


def test_n3_stream_mode_closes_the_command_channel_on_every_stop(monkeypatch):
    # Lead decision 1 (review 39): Stop, a dropped PC link and a window close must ALSO close the root
    # command channel the stream opened, exactly as --stop does. n3_stream_mode's finally runs
    # stop_and_revert even when the session ends with a KeyboardInterrupt (the GUI's / console's stop),
    # and it installs the console-close dead man (lead decision 3) before the stream runs.
    import n3_adb as m_adb
    import n3_video0 as m_video0
    import n3_firmware as m_fw
    import deadman as m_dead
    calls = []
    monkeypatch.setattr(m_fw, 'gate_refusal', lambda fw: '')                 # firmware allowed
    monkeypatch.setattr(m_adb, 'run', lambda **k: (calls.append('run'), 0)[1])
    monkeypatch.setattr(m_adb, 'stop_and_revert', lambda **k: (calls.append('stop_and_revert'), 0)[1])
    monkeypatch.setattr(m_dead, 'install', lambda *a, **k: calls.append('deadman'))

    def boom(**k):
        calls.append('video')
        raise KeyboardInterrupt

    monkeypatch.setattr(m_video0, 'run', boom)
    try:
        sl.n3_stream_mode(['--experimental-n3-stream', '--n3-firmware=01.00.0900'])
        raise AssertionError('the KeyboardInterrupt did not propagate')
    except KeyboardInterrupt:
        pass
    assert calls == ['run', 'deadman', 'video', 'stop_and_revert'], calls


def test_zv300_profile_stays_refused_until_measured_on_hardware():
    t = tuple(device_profiles.PROFILES['zv300'])
    assert t[0] == 'zv300'
    assert 'DJI Goggles N3' in t
    assert 'refused' in t
    assert t[3] is False and t[4] is False


def test_stop_flag_is_accepted_with_the_n3_lanes():
    # koderkolyok's v1.6.6-n3-test-2 report: --stop was missing from FLAGS, so check_argv refused
    # the whole command line ("unknown option '--stop'") before n3_adb_mode / n3_stream_mode saw it.
    assert sl.check_argv(['--experimental-n3-adb', '--stop']) is None
    assert sl.check_argv(['--experimental-n3-stream', '--stop']) is None
    assert sl.check_argv(['--experimental-n3-adb']) is None


def test_n3_adb_source_is_ascii_for_any_console():
    # koderkolyok's v1.6.6-n3-test-4 report: a Unicode arrow in an ActivationError crashed the
    # console print with a 'charmap' encode error on a cp852 codepage. n3_adb prints straight to
    # the console, so its whole source stays ASCII: nothing it can print crashes a non-UTF-8 window.
    with open(n3_adb.__file__, encoding='utf-8') as f:
        assert f.read().isascii()


# ---- review of #235: the activation goes to a DJI Goggles N3 and to nothing else ------------------------------------
class _Opened(Exception):
    pass


def _run_with(monkeypatch, usb, firmware='01.00.0900'):
    """n3_adb.run over this USB list: (exit code, what it said, whether the port was opened).
    firmware defaults to an allowed one so these device-selection tests reach open_link."""
    opened, said = [], []
    monkeypatch.setattr(n3_adb, 'open_link', lambda log: opened.append(1) or FakeLink())
    monkeypatch.setattr(n3_adb, 'activate', lambda link, log=None: 0)
    return n3_adb.run(log=said.append, usb=usb, firmware=firmware), '\n'.join(said), bool(opened)


# ---- the firmware gate (bug B-063): nothing on USB until the firmware is a confirmed-safe one ------
def test_blocked_firmware_refused_before_any_usb(monkeypatch):
    # 01.00.1100 is the firmware that blue-screened Windows for the user (B-063); the gate must refuse
    # it before open_link is ever called. On train-181 run() took no firmware and opened the port.
    opened = []
    monkeypatch.setattr(n3_adb, 'open_link', lambda log: opened.append(1) or FakeLink())
    said = []
    assert n3_adb.run(log=said.append, usb=[('Goggles_N3 -XXXX', 'zv300')], firmware='01.00.1100') == 1
    assert not opened
    joined = '\n'.join(said)
    assert 'B-063' in joined and '01.00.1100' in joined


def test_no_firmware_number_is_refused_before_any_usb(monkeypatch):
    opened = []
    monkeypatch.setattr(n3_adb, 'open_link', lambda log: opened.append(1) or FakeLink())
    said = []
    assert n3_adb.run(log=said.append, usb=[('Goggles_N3 -XXXX', 'zv300')], firmware=None) == 1
    assert not opened
    assert '--n3-firmware' in '\n'.join(said)


def test_allowed_firmware_reaches_the_port(monkeypatch):
    code, _said, opened = _run_with(monkeypatch, [('Goggles_N3 -XXXX', 'zv300')], firmware='01.00.0400')
    assert code == 0 and opened


def test_sweep_is_gated_too(monkeypatch):
    opened = []
    monkeypatch.setattr(n3_adb, 'open_link', lambda log: opened.append(1) or FakeLink())
    assert n3_adb.run_sweep(log=_log, usb=[('Goggles_N3 -XXXX', 'zv300')], firmware='01.00.1300') == 1
    assert not opened


# ---- decision 2: stop on an absent / disabled / Code-28 (INACTIVE) RNDIS adapter --------------------
def test_activate_stops_on_an_inactive_code28_adapter(monkeypatch):
    # The B-063 tester had Device Manager Code 28 on the RNDIS adapter (ensure_host_ip -> 'INACTIVE').
    # train-181 stopped only on NOTFOUND/ERROR and kept probing (wait_for_shell) a Code-28 adapter.
    reached = {'wait': False}
    monkeypatch.setattr(n3_adb, 'spawn_shell', lambda *a, **k: True)
    monkeypatch.setattr(n3_adb, 'ensure_host_ip', lambda log=None: 'INACTIVE')
    monkeypatch.setattr(n3_adb, 'wait_for_shell',
                        lambda **k: reached.__setitem__('wait', True) or True)
    assert n3_adb.activate(FakeLink(), log=_log, one_shot=lambda c: 'uid=0', sleeper=_noop) == 1
    assert reached['wait'] is False          # it never probed the Code-28 adapter


def test_the_port_is_opened_for_one_n3(monkeypatch):
    code, _said, opened = _run_with(monkeypatch, [('Goggles_N3 -XXXX', 'zv300')])
    assert code == 0 and opened


def test_no_packet_for_goggles_3_integra_or_an_unknown_device(monkeypatch):
    for usb in ([('Goggles3', 'zv902')], [('Goggles Integra', 'zv901')], [('something', None)], []):
        code, said, opened = _run_with(monkeypatch, usb)
        assert code == 1 and not opened, usb
        assert 'Nothing was sent' in said


def test_no_packet_when_another_dji_device_is_connected_too(monkeypatch):
    code, said, opened = _run_with(monkeypatch, [('Goggles_N3 -XXXX', 'zv300'), ('Goggles3', 'zv902')])
    assert code == 1 and not opened and 'disconnect' in said


def test_an_unreadable_usb_list_is_a_refusal(monkeypatch):
    import winpnp

    def broken(*a, **k):
        raise OSError('no SetupAPI')
    monkeypatch.setattr(winpnp, 'dji_devices', broken)
    assert 'could not be read' in n3_adb.refuse_usb()


def test_stop_is_not_held_back_by_the_usb_list(monkeypatch):
    monkeypatch.setattr(n3_adb, 'stop_and_revert', lambda log=None: 7)
    assert n3_adb.run(log=_log, stop=True, usb=[]) == 7     # undoing must work whatever the list says


# ---- the fw 11/13 d6 wall probe: the payload sweep -------------------------------------------------------------
def _reply_frame(body_code, seq=0xa001):
    """A blackbox reply frame whose payload starts with body_code, the way the device answers."""
    return duml.make_pkt(duml.N3_DST, duml.N3_CMD_SET, duml.N3_CMD_ID,
                         bytes([body_code]), duml.N3_ACK, seq, sender=duml.N3_SENDER)


def test_sweep_payloads_reports_the_d6_wall():
    # A link that answers every probe with d6: the whole sweep is the wall, nothing gets through.
    link = FakeLink(ack=_reply_frame(0xd6))
    rejected, accepted = n3_adb.sweep_payloads(link, log=_log, sleeper=_noop,
                                               wait_s=0.01, gap_s=0)
    assert rejected == [label for label, _ in n3_adb.SWEEP_CASES]
    assert accepted == []
    assert len(link.written) == len(n3_adb.SWEEP_CASES)


def test_sweep_payloads_reports_accepted_probes():
    # A link that answers every probe with e8 (the handler ran it literally): nothing is rejected.
    link = FakeLink(ack=_reply_frame(0xe8))
    rejected, accepted = n3_adb.sweep_payloads(link, log=_log, sleeper=_noop,
                                               wait_s=0.01, gap_s=0)
    assert rejected == []
    assert accepted == [label for label, _ in n3_adb.SWEEP_CASES]


def test_run_sweep_goes_to_an_n3_and_to_nothing_else(monkeypatch):
    opened = []
    monkeypatch.setattr(n3_adb, 'open_link', lambda log: opened.append(1) or FakeLink())
    monkeypatch.setattr(n3_adb, 'sweep_payloads', lambda link, log=None: ([], []))
    assert n3_adb.run_sweep(log=_log, usb=[('Goggles_N3 -XXXX', 'zv300')], firmware='01.00.0900') == 0
    assert len(opened) == 1
    assert n3_adb.run_sweep(log=_log, usb=[('Goggles3', 'zv902')], firmware='01.00.0900') == 1
    assert len(opened) == 1          # the Goggles 3 was refused before the port was opened
