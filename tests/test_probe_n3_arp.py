"""N3 ARP diagnostics: fake time, fake sockets, and synthetic cached state only."""
import contextlib
import copy
import io
import json
from pathlib import Path
import socket
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import probe_n3_arp as probe

HOST = bytes.fromhex('020000000001')
PEER = bytes.fromhex('021122334455')
TARGET = {'interface': 'n3test', 'ifindex': 22, 'mac_hex': HOST.hex(), 'address': 15}
CAPTURE = json.loads((Path(__file__).parent / 'fixtures' / 'n3_usb_cache.json').read_text())
REPLY = bytes.fromhex(
    '0200000000010211223344550806'  # Ethernet destination/source/type.
    '0001080006040002'              # Ethernet/IPv4, lengths 6/4, ARP reply.
    '021122334455c0a83c02'          # Peer MAC and 192.168.60.2.
    '02000000000100000000')         # Our MAC and request sender IP 0.0.0.0.
ADDRESS = ('n3test', 0x0806, 0, 1, PEER)


class Clock:
    value = 0.0

    def __call__(self):
        return self.value


class FakeLink:
    def __init__(self, clock, packets=()):
        self.clock, self.packets = clock, list(packets)
        self.sends = []
        self.closed = False
        self.open_delay = 0
        self.send_result = 60
        self.open_error = None

    def open(self):
        self.clock.value += self.open_delay
        if self.open_error:
            raise self.open_error

    def send(self, frame):
        self.sends.append((self.clock(), frame))
        return self.send_result

    def receive(self, maximum, timeout):
        if self.packets:
            self.clock.value += min(timeout, 0.001)
            return self.packets.pop(0)
        self.clock.value += timeout
        return None

    def close(self):
        self.closed = True


def perform(packets=(), inventory=None, configure=None):
    clock = Clock()
    link = FakeLink(clock, packets)
    if configure:
        configure(link)
    report = probe.run_probe(inventory=inventory or (lambda: TARGET.copy()),
                             transport_factory=lambda _: link, clock=clock)
    return report, link


class PacketTests(unittest.TestCase):
    def test_request_matches_fixed_rfc_probe_layout_and_contains_no_ip_claim(self):
        expected = bytes.fromhex('ffffffffffff02000000000108060001080006040001'
                                 '02000000000100000000000000000000c0a83c02') + bytes(18)
        self.assertEqual(probe.make_request(HOST), expected)
        self.assertEqual(len(expected), 60)
        for bad in (bytes(6), b'\xff' * 6, bytes.fromhex('010000000001'), b'short'):
            with self.assertRaises(probe.ProbeStopped):
                probe.make_request(bad)

    def test_exact_unicast_and_broadcast_replies_are_accepted(self):
        for frame, address in ((REPLY, ADDRESS),
                               (b'\xff' * 6 + REPLY[6:] + bytes(18),
                                ('n3test', 0x0806, 1, 1, PEER))):
            self.assertEqual(probe.match_reply(frame, address, TARGET)['sender_mac_hex'], PEER.hex())

    def test_truncated_wrong_route_spoofed_and_unrelated_frames_are_rejected(self):
        for size in range(42):
            self.assertIsNone(probe.match_reply(REPLY[:size], ADDRESS, TARGET))
        for offset in (0, 6, 12, 14, 16, 18, 19, 20, 22, 28, 32, 38):
            altered = bytearray(REPLY)
            altered[offset] ^= 1
            self.assertIsNone(probe.match_reply(bytes(altered), ADDRESS, TARGET), offset)
        for address in (('other', *ADDRESS[1:]), ('n3test', 0x0800, 0, 1, PEER),
                        ('n3test', 0x0806, 4, 1, PEER), ('n3test', 0x0806, 0, 2, PEER),
                        ('n3test', 0x0806, 0, 1, HOST), ('n3test',)):
            self.assertIsNone(probe.match_reply(REPLY, address, TARGET))


class BoundTests(unittest.TestCase):
    def test_silence_is_three_spaced_requests_then_deadline_and_cleanup(self):
        report, link = perform()
        self.assertEqual(report['result'], 'no_reply')
        self.assertEqual(len(link.sends), 3)
        self.assertTrue(all(b[0] - a[0] >= 1 for a, b in zip(link.sends, link.sends[1:])))
        self.assertTrue(all(packet == probe.make_request(HOST) for _, packet in link.sends))
        self.assertLessEqual(report['transfer_elapsed_ms'], 5000.001)
        self.assertTrue(report['socket_closed'] and link.closed and report['cached_state_matches'])

    def test_first_matching_reply_stops_without_follow_up(self):
        report, link = perform([(REPLY, ADDRESS)])
        self.assertEqual(report['result'], 'reachable')
        self.assertEqual(len(link.sends), 1)
        self.assertFalse(report['video_input_proven'])
        self.assertTrue(link.closed)

    def test_outgoing_copies_do_not_count_as_replies(self):
        report, link = perform([(REPLY, ('n3test', 0x0806, 4, 1, PEER)), (REPLY, ADDRESS)])
        self.assertEqual(report['ignored_frames'], 1)
        self.assertEqual(report['result'], 'reachable')
        self.assertEqual(len(link.sends), 1)

    def test_changed_identity_stops_before_any_send_or_before_second_send(self):
        changed = dict(TARGET, ifindex=23)
        for sequence, count in (([TARGET, changed, changed], 0),
                                ([TARGET, TARGET, changed, changed], 1)):
            report, link = perform(inventory=Mock(side_effect=sequence))
            self.assertEqual(report['result'], 'device_changed')
            self.assertEqual(len(link.sends), count)
            self.assertTrue(link.closed)

    def test_initial_inventory_failure_never_opens_a_socket(self):
        factory = Mock()
        report = probe.run_probe(inventory=Mock(side_effect=probe.ProbeStopped('selection', 'absent')),
                                 transport_factory=factory)
        self.assertEqual(report['result'], 'selection')
        factory.assert_not_called()

    def test_receive_frame_and_byte_budgets_stop_noise_before_more_requests(self):
        for size, count in ((42, 64), (2048, 32)):
            report, link = perform([(bytes(size), ADDRESS)] * 100)
            self.assertEqual(report['result'], 'receive_limit')
            self.assertEqual(report['received_frames'], count)
            self.assertLessEqual(report['received_bytes'], 65536)
            self.assertEqual(len(link.sends), 1)
            self.assertTrue(link.closed)

    def test_open_delay_and_slow_revalidation_cannot_send_after_deadline(self):
        report, link = perform(configure=lambda x: setattr(x, 'open_delay', 5))
        self.assertEqual(report['result'], 'no_reply')
        self.assertEqual(link.sends, [])
        clock = Clock()
        link = FakeLink(clock)
        calls = 0

        def inventory():
            nonlocal calls
            calls += 1
            if calls == 2:
                clock.value = 6
            return TARGET.copy()

        probe.run_probe(inventory=inventory, transport_factory=lambda _: link, clock=clock)
        self.assertEqual(link.sends, [])
        self.assertTrue(link.closed)

    def test_partial_send_permission_error_and_interrupt_close_without_retry(self):
        for configure, result, count in (
                (lambda x: setattr(x, 'send_result', 20), 'send_failed', 1),
                (lambda x: setattr(x, 'open_error', PermissionError()), 'permission_denied', 0),
                (lambda x: setattr(x, 'open_error', KeyboardInterrupt()), 'interrupted', 0)):
            report, link = perform(configure=configure)
            self.assertEqual(report['result'], result)
            self.assertEqual(len(link.sends), count)
            self.assertTrue(link.closed)


class SocketTests(unittest.TestCase):
    def test_socket_starts_with_no_receive_protocol_then_binds_only_n3_arp(self):
        raw = Mock()
        raw.getsockname.return_value = ('n3test', 0x0806, 0, 1, HOST)
        raw.send.return_value = 60
        with patch.object(probe.socket, 'socket', return_value=raw) as factory, \
                patch.object(probe.socket, 'if_nametoindex', return_value=22):
            link = probe.PacketLink(TARGET)
            link.open()
            factory.assert_called_once_with(socket.AF_PACKET, socket.SOCK_RAW | socket.SOCK_NONBLOCK, 0)
            raw.bind.assert_called_once_with(('n3test', 0x0806))
            raw.setsockopt.assert_not_called()
            for _ in range(3):
                link.send(probe.make_request(HOST))
            for frame in (probe.make_request(HOST), b'wrong'):
                with self.assertRaises(probe.ProbeStopped):
                    link.send(frame)
            self.assertEqual(raw.send.call_count, 3)
            link.close()
            raw.close.assert_called_once()

    def test_bound_identity_mismatch_and_oversized_receive_fail_closed(self):
        raw = Mock()
        raw.getsockname.return_value = ('other', 0x0806, 0, 1, HOST)
        with patch.object(probe.socket, 'socket', return_value=raw), \
                patch.object(probe.socket, 'if_nametoindex', return_value=22):
            link = probe.PacketLink(TARGET)
            with self.assertRaises(probe.ProbeStopped):
                link.open()
            raw.send.assert_not_called()
            raw.recvmsg.return_value = (bytes(2048), [], socket.MSG_TRUNC, ADDRESS)
            with patch.object(probe.select, 'select', return_value=([raw], [], [])):
                with self.assertRaises(probe.ProbeStopped):
                    link.receive(2048, 0.1)
            link.close()


class InventoryTests(unittest.TestCase):
    def test_cached_mapping_and_link_guards(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            usb = root / 'usb'
            usb.mkdir()
            device = usb / CAPTURE['devices'][0]['sysfs_device']
            device.mkdir()
            for number in (0, 1):
                interface = device / (device.name + ':1.%d' % number)
                interface.mkdir()
                (interface / 'bAlternateSetting').write_text('0')
                (usb / interface.name).symlink_to(interface)
            nets = root / 'nets'
            net = nets / 'n3test'
            net.mkdir(parents=True)
            (net / 'device').symlink_to(usb / (device.name + ':1.0'))
            values = {'address': '02:00:00:00:00:01', 'ifindex': '22', 'type': '1',
                      'flags': '0x1003', 'carrier': '1'}
            for key, value in values.items():
                (net / key).write_text(value)
            with patch.object(probe.probe_n3, 'collect', return_value=CAPTURE):
                target = probe.read_target(usb, nets)
                self.assertEqual(target['interface'], 'n3test')
                for key, value in (('carrier', '0'), ('flags', '0x1002'), ('type', '772'),
                                   ('address', '00:00:00:00:00:00'), ('ifindex', '0')):
                    (net / key).write_text(value)
                    with self.assertRaises(probe.ProbeStopped):
                        probe.read_target(usb, nets)
                    (net / key).write_text(values[key])
                (net / 'master').symlink_to(root / 'missing_bridge')
                with self.assertRaises(probe.ProbeStopped):
                    probe.read_target(usb, nets)
                (net / 'master').unlink()
                (nets / 'duplicate').symlink_to(net)
                with self.assertRaises(probe.ProbeStopped):
                    probe.read_target(usb, nets)
            altered = copy.deepcopy(CAPTURE)
            altered['devices'][0]['configurations'][0]['interfaces'][0]['driver'] = None
            with patch.object(probe.probe_n3, 'collect', return_value=altered):
                with self.assertRaises(probe.ProbeStopped):
                    probe.read_target(usb, nets)


class CommandTests(unittest.TestCase):
    def test_default_has_no_inventory_or_socket_access(self):
        with patch.object(probe.probe_n3, 'collect') as collect, \
                patch.object(probe.socket, 'socket') as factory, contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(probe.main([]), 0)
        collect.assert_not_called()
        factory.assert_not_called()

    def test_existing_report_refuses_execution(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(probe, 'run_probe') as run:
            report = Path(tmp) / 'existing.json'
            report.write_text('existing evidence')
            with self.assertRaises(FileExistsError):
                probe.main(['--execute', '--output', str(report)])
            self.assertEqual(report.read_text(), 'existing evidence')
            run.assert_not_called()


if __name__ == '__main__':
    unittest.main()
