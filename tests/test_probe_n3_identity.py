"""The active probe is tested with fake time, cached descriptors, and fake USB calls only."""
import contextlib
import copy
import ctypes as C
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import probe_n3_identity as probe
import duml

CAPTURE = json.loads((Path(__file__).parent / 'fixtures' / 'n3_usb_cache.json').read_text())
DEVICE = CAPTURE['devices'][0]
TARGET = {key: DEVICE[key] for key in ('sysfs_device', 'bus', 'address', 'model', 'vid', 'pid',
                                      'bcd_device', 'active_configuration', 'descriptor_sha256')}


def reply(index=0, payload=b'\0', *, source=None, destination=0x2a, sequence=None,
          flags=0x80, command=None):
    request = probe.REQUESTS[index]
    seq = request[6:8] if sequence is None else sequence.to_bytes(2, 'little')
    cmd = request[9:11] if command is None else command
    return duml.frame(bytes([request[5] if source is None else source, destination]) +
                      seq + bytes([flags]) + cmd + payload)


HEARTBEAT = reply()
IDENTITY = reply(1, b'\0UNKNOWN N3 ID FOR TEST\0')


class Clock:
    value = 0.0

    def __call__(self):
        return self.value


class FakeLink:
    def __init__(self, clock, chunks=()):
        self.clock, self.chunks = clock, list(chunks)
        self.writes, self.timeouts = [], []
        self.opened = self.claimed = self.closed = False
        self.write_result = None

    def open(self):
        self.opened = True

    def claim(self):
        self.claimed = True

    def write(self, packet, timeout_ms):
        self.writes.append(packet)
        self.timeouts.append(timeout_ms)
        self.clock.value += 0.001
        return self.write_result or (0, len(packet))

    def read(self, length, timeout_ms):
        self.timeouts.append(timeout_ms)
        if self.chunks:
            self.clock.value += 0.001
            chunk = self.chunks.pop(0)
            return chunk if isinstance(chunk, tuple) else (0, chunk)
        self.clock.value += timeout_ms / 1000
        return probe.TIMEOUT, b''

    def close(self):
        self.closed = True
        return []


def perform(chunks=(), inventory=None, configure=None):
    clock = Clock()
    link = FakeLink(clock, chunks)
    if configure:
        configure(link)
    result = probe.run_probe(inventory=inventory or (lambda: TARGET.copy()),
                             transport_factory=lambda _: link, clock=clock)
    return result, link


class SelectionTests(unittest.TestCase):
    def test_real_profile_is_accepted(self):
        self.assertEqual(probe.select_target(CAPTURE), DEVICE)

    def test_absent_multiple_incomplete_and_mismatched_profiles_are_blocked(self):
        changes = [lambda r: r.update(devices=[]),
                   lambda r: r['devices'].append(copy.deepcopy(DEVICE)),
                   lambda r: r['errors'].append('incomplete')]
        for key, value in (('model', 'DJI Goggles 3'), ('descriptor_sha256', 'different'),
                           ('pid', '1002'), ('active_configuration', 2), ('speed_mbps', 12),
                           ('sysfs_device', '../elsewhere'), ('address', 0)):
            changes.append(lambda r, k=key, v=value: r['devices'][0].update({k: v}))
        changes.append(lambda r: r['devices'][0]['configurations'][0]['interfaces'][4].update(driver='usbfs'))
        changes.append(lambda r: r['devices'][0]['configurations'][0]['interfaces'][4].update(alternate=1))
        changes.append(lambda r: r['devices'][0]['configurations'][0]['interfaces'][4]['endpoints'][0].update(address='0x05'))
        for change in changes:
            altered = copy.deepcopy(CAPTURE)
            change(altered)
            with self.assertRaises(probe.ProbeStopped):
                probe.select_target(altered)

    def test_actual_alternate_setting_is_read_before_acceptance(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            interface = root / (TARGET['sysfs_device'] + ':1.4')
            interface.mkdir()
            alternate = interface / 'bAlternateSetting'
            with patch.object(probe.probe_n3, 'collect', return_value=CAPTURE):
                alternate.write_text('0')
                self.assertEqual(probe.read_target(root), TARGET)
                alternate.write_text('1')
                with self.assertRaises(probe.ProbeStopped):
                    probe.read_target(root)

    def test_inventory_failure_never_constructs_a_transport(self):
        factory = Mock()
        with patch.object(probe, 'read_target', side_effect=probe.ProbeStopped('selection', 'absent')) as inventory:
            report = probe.run_probe(inventory=inventory, transport_factory=factory)
        self.assertEqual(report['result'], 'selection')
        factory.assert_not_called()

    def test_reenumeration_between_open_and_claim_stops_without_packets(self):
        changed = dict(TARGET, address=3)
        report, link = perform(inventory=Mock(side_effect=[TARGET, changed, changed]))
        self.assertEqual(report['result'], 'device_changed')
        self.assertFalse(link.claimed)
        self.assertEqual(link.writes, [])
        self.assertTrue(link.closed)


class ExchangeTests(unittest.TestCase):
    def test_reviewed_live_n3_replies_regress_the_actual_control_exchange(self):
        fixture = json.loads((Path(__file__).parent / 'fixtures' / 'n3_identity_exchange.json').read_text())
        self.assertEqual([packet.hex() for packet in probe.REQUESTS],
                         [fixture['heartbeat_request_hex'], fixture['identity_request_hex']])
        report, link = perform([bytes.fromhex(fixture['heartbeat_reply_hex']),
                                bytes.fromhex(fixture['identity_reply_hex'])])
        self.assertEqual(report['result'], 'identified')
        self.assertEqual(report['identity_text'], fixture['identity_text'])
        self.assertFalse(report['video_input_proven'])
        self.assertEqual(len(link.writes), 2)

    def test_success_is_exactly_two_packets_and_unknown_identity_is_data(self):
        report, link = perform([HEARTBEAT, IDENTITY])
        self.assertEqual(report['result'], 'identified')
        self.assertEqual(link.writes, list(probe.REQUESTS))
        self.assertEqual(report['identity_text'], 'UNKNOWN N3 ID FOR TEST')
        self.assertFalse(report['video_input_proven'])
        self.assertTrue(report['cached_state_matches'])
        self.assertTrue(link.closed)
        self.assertTrue(all(0 < timeout <= 500 for timeout in link.timeouts))

    def test_split_frames_at_every_boundary_and_coalesced_advertisement(self):
        advertisement = reply(source=0xbc, sequence=200, command=b'\0\x81', payload=b'\0advertisement')
        for offset in range(1, len(IDENTITY)):
            report, _ = perform([HEARTBEAT + advertisement, IDENTITY[:offset], IDENTITY[offset:]])
            self.assertEqual(report['result'], 'identified')
            self.assertEqual(report['unrelated_frames'], 1)

    def test_partial_bytes_returned_with_read_timeout_are_preserved(self):
        report, _ = perform([(probe.TIMEOUT, HEARTBEAT[:5]), HEARTBEAT[5:], IDENTITY])
        self.assertEqual(report['result'], 'identified')

    def test_heartbeat_deadline_sends_no_identity_and_no_retries(self):
        report, link = perform()
        self.assertEqual(report['result'], 'timeout')
        self.assertEqual(link.writes, [probe.REQUESTS[0]])
        self.assertLessEqual(report['exchange_elapsed_ms'], 1002)
        self.assertTrue(link.closed)

    def test_wrong_route_sequence_command_or_response_flag_cannot_unlock_identity(self):
        for frame in (reply(source=0x3c), reply(destination=0x0a), reply(sequence=1),
                      reply(flags=0x40), reply(command=b'\0\x81')):
            report, link = perform([frame])
            self.assertEqual(report['result'], 'timeout')
            self.assertEqual(len(link.writes), 1)

    def test_rejection_and_malformed_heartbeat_stop_immediately(self):
        bad_crc8 = bytearray(HEARTBEAT)
        bad_crc8[3] ^= 1
        bad_crc16 = bytearray(HEARTBEAT)
        bad_crc16[-1] ^= 1
        for frame, result in ((reply(payload=b'\xe0'), 'rejected'), (reply(payload=b''), 'malformed'),
                              (reply(flags=0x81), 'malformed'), (bytes(bad_crc8), 'malformed'),
                              (bytes(bad_crc16), 'malformed'), (b'garbage', 'malformed'),
                              (HEARTBEAT + b'bad', 'malformed')):
            report, link = perform([frame])
            self.assertEqual(report['result'], result)
            self.assertEqual(len(link.writes), 1)
            self.assertTrue(link.closed)

    def test_partial_or_failed_write_is_never_retried(self):
        for result in ((0, 3), (probe.TIMEOUT, 5), (-4, 0)):
            report, link = perform(configure=lambda link: setattr(link, 'write_result', result))
            self.assertEqual(report['result'], 'write_failed')
            self.assertEqual(len(link.writes), 1)
            self.assertEqual(report['read_calls'], 0)

    def test_disconnection_and_empty_identity_end_the_probe(self):
        for chunks, expected in (([(-4, b'')], 'read_failed'),
                                  ([HEARTBEAT, reply(1, b'\0')], 'malformed'),
                                  ([HEARTBEAT], 'timeout')):
            report, link = perform(chunks)
            self.assertEqual(report['result'], expected)
            self.assertLessEqual(len(link.writes), 2)
            self.assertTrue(link.closed)

    def test_absolute_deadline_includes_host_setup_and_never_passes_zero_timeout(self):
        def slow_open(link):
            link.open = lambda: setattr(link.clock, 'value', 3.1)
        report, link = perform(configure=slow_open)
        self.assertEqual(report['result'], 'timeout')
        self.assertFalse(link.claimed)
        self.assertEqual(link.writes, [])
        clock = Clock()
        for end in (0, 0.0001, 0.00099):
            with self.assertRaises(probe.ProbeStopped):
                probe.timeout_ms(end, 50, clock)

    def test_late_success_does_not_unlock_the_identity_request(self):
        def configure(link):
            def read(length, timeout_ms):
                link.clock.value += 1.1
                return 0, HEARTBEAT
            link.read = read
        report, link = perform(configure=configure)
        self.assertEqual(report['result'], 'timeout')
        self.assertEqual(len(link.writes), 1)

    def test_unsolicited_flood_and_zero_length_reads_have_bounds(self):
        advertisement = reply(source=0xbc, payload=b'X' * 1010)
        report, link = perform([advertisement * 4] * 64)
        self.assertEqual(report['result'], 'receive_limit')
        self.assertLessEqual(report['received_bytes'], 65536)
        self.assertEqual(len(link.writes), 1)
        report, _ = perform([b''] * 200)
        self.assertEqual(report['result'], 'receive_limit')
        self.assertEqual(report['read_calls'], 128)

    def test_cleanup_failure_is_reported_without_another_exchange(self):
        report, link = perform([HEARTBEAT, IDENTITY], configure=lambda l: setattr(l, 'close', lambda: ['release failed']))
        self.assertEqual(report['result'], 'cleanup_error')
        self.assertEqual(report['protocol_result'], 'identified')
        self.assertEqual(len(link.writes), 2)


class FakeLibrary:
    """Whitelist the native API surface; unexpected control/driver/reset calls fail the test."""
    NAMES = ('init', 'exit', 'get_device_list', 'free_device_list', 'get_bus_number',
             'get_device_address', 'get_device_descriptor', 'open', 'kernel_driver_active',
             'claim_interface', 'release_interface', 'close', 'bulk_transfer')

    def __init__(self):
        for name in self.NAMES:
            setattr(self, 'libusb_' + name, Mock(return_value=0))
        self.array = (C.c_void_p * 1)(200)
        self.libusb_init.side_effect = lambda out: setattr(out._obj, 'value', 100) or 0
        self.libusb_get_device_list.side_effect = self.devices
        self.libusb_get_bus_number.return_value = TARGET['bus']
        self.libusb_get_device_address.return_value = TARGET['address']
        self.libusb_get_device_descriptor.side_effect = self.descriptor
        self.libusb_open.side_effect = lambda dev, out: setattr(out._obj, 'value', 300) or 0

    def devices(self, context, out):
        C.cast(out, C.POINTER(C.POINTER(C.c_void_p)))[0] = self.array
        return 1

    def descriptor(self, dev, out):
        C.memmove(out, bytes.fromhex(DEVICE['descriptor_hex'])[:18], 18)
        return 0


class NativeBoundaryTests(unittest.TestCase):
    def test_native_lifecycle_and_buffers(self):
        library = FakeLibrary()
        with patch.object(probe.sys, 'platform', 'linux'):
            link = probe.LibusbLink(TARGET, library)
            link.open()
            link.claim()
            def bulk(handle, endpoint, buffer, length, transferred, timeout):
                self.assertGreater(timeout, 0)
                if endpoint == 0x04:
                    self.assertEqual(C.string_at(buffer, length), probe.REQUESTS[0])
                    transferred._obj.value = length
                else:
                    self.assertEqual(endpoint, 0x85)
                    C.memmove(buffer, HEARTBEAT, len(HEARTBEAT))
                    transferred._obj.value = len(HEARTBEAT)
                return 0
            library.libusb_bulk_transfer.side_effect = bulk
            self.assertEqual(link.write(probe.REQUESTS[0], 500), (0, len(probe.REQUESTS[0])))
            self.assertEqual(link.read(4096, 50), (0, HEARTBEAT))
            with self.assertRaises(probe.ProbeStopped):
                link.write(probe.REQUESTS[0], 500)
            self.assertEqual(link.close(), [])
            self.assertEqual(link.close(), [])
        library.libusb_free_device_list.assert_called_once()
        library.libusb_release_interface.assert_called_once()
        library.libusb_close.assert_called_once()
        library.libusb_exit.assert_called_once()

    def test_busy_permission_and_driver_failures_close_without_bulk_transfers(self):
        for method, code in (('open', -3), ('claim_interface', -6), ('kernel_driver_active', 1)):
            library = FakeLibrary()
            function = getattr(library, 'libusb_' + method)
            function.side_effect, function.return_value = None, code
            factory = lambda target: probe.LibusbLink(target, library)
            with patch.object(probe.sys, 'platform', 'linux'):
                report = probe.run_probe(inventory=lambda: TARGET, transport_factory=factory)
            self.assertIn(report['result'], ('usb_error', 'busy'))
            library.libusb_bulk_transfer.assert_not_called()
            library.libusb_release_interface.assert_not_called()
            library.libusb_exit.assert_called_once()


class CliTests(unittest.TestCase):
    def test_default_prints_plan_without_inventory_or_transport(self):
        with patch.object(probe, 'run_probe') as run, contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(probe.main([]), 0)
        run.assert_not_called()
        self.assertEqual(len(json.loads(output.getvalue())['requests']), 2)

    def test_missing_or_existing_report_prevents_execution(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(probe, 'run_probe') as run:
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                probe.main(['--execute'])
            path = Path(tmp) / 'already.json'
            path.write_text('preserve')
            with self.assertRaises(FileExistsError):
                probe.main(['--execute', '--output', str(path)])
            self.assertEqual(path.read_text(), 'preserve')
            run.assert_not_called()


if __name__ == '__main__':
    unittest.main()
