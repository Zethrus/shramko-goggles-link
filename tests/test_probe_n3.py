"""Descriptor parsing and offline request preparation, using a redacted real N3 capture."""
import contextlib
import hashlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / 'scripts'))
import probe_n3

FIXTURE = json.loads((Path(__file__).parent / 'fixtures' / 'n3_usb_cache.json').read_text())
N3 = FIXTURE['devices'][0]
DESCRIPTORS = bytes.fromhex(N3['descriptor_hex'])


def fake_cache(root, name='3-1', product='Goggles_N3-PRIVATE-SUFFIX'):
    node = root / name
    node.mkdir()
    for key, value in {'idVendor': '2ca3', 'idProduct': '0020', 'product': product,
                       'bcdDevice': '0504', 'version': '2.10', 'speed': '480',
                       'busnum': '3', 'devnum': '2', 'bConfigurationValue': '1',
                       'serial': 'DO-NOT-READ-THIS'}.items():
        (node / key).write_text(value)
    (node / 'descriptors').write_bytes(DESCRIPTORS)
    return node


class DescriptorTests(unittest.TestCase):
    def test_real_n3_capture_and_control_interface(self):
        self.assertEqual(len(DESCRIPTORS), 231)
        self.assertEqual(hashlib.sha256(DESCRIPTORS).hexdigest(),
                         '467f73edfc4665762ab3c3633aff7cd25a03483d3ae7d340e4a51098147f9ee0')
        configs = probe_n3.parse_descriptors(DESCRIPTORS)
        self.assertEqual(len(configs), 1)
        self.assertEqual(configs[0]['interface_count'], 8)
        interface = configs[0]['interfaces'][4]
        self.assertEqual((interface['number'], interface['alternate'], interface['class']), (4, 0, 'ff/43/01'))
        self.assertEqual([(e['address'], e['transfer'], e['max_packet_size']) for e in interface['endpoints']],
                         [('0x04', 'bulk', 512), ('0x85', 'bulk', 512)])
        for expected, actual in zip(N3['configurations'][0]['interfaces'], configs[0]['interfaces']):
            self.assertEqual({k: v for k, v in expected.items() if k != 'driver'}, actual)

    def test_every_truncated_prefix_is_rejected(self):
        for length in range(len(DESCRIPTORS)):
            with self.subTest(length=length), self.assertRaises(ValueError):
                probe_n3.parse_descriptors(DESCRIPTORS[:length])

    def test_invalid_lengths_and_counts_are_rejected(self):
        for offset, value in ((18, 0), (20, 0), (21, 255), (27, 0), (27, 255),
                              (22, 7), (17, 2), (39, 4)):
            data = bytearray(DESCRIPTORS)
            data[offset] = value
            with self.subTest(offset=offset), self.assertRaises(ValueError):
                probe_n3.parse_descriptors(data)

    def test_alternate_settings_are_preserved(self):
        data = bytearray(DESCRIPTORS)
        alternate = bytes.fromhex('09040101010a00000607058102000200')
        data.extend(alternate)
        data[20:22] = (213 + len(alternate)).to_bytes(2, 'little')
        interfaces = probe_n3.parse_descriptors(data)[0]['interfaces']
        self.assertEqual(len(interfaces), 9)
        self.assertEqual((interfaces[-1]['number'], interfaces[-1]['alternate']), (1, 1))


class CollectorTests(unittest.TestCase):
    def test_reads_only_allowlisted_cache_files_and_redacts_identifiers(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fake_cache(root)
            driver = root / 'drivers' / 'rndis_host'
            driver.mkdir(parents=True)
            interface = root / '3-1:1.0'
            interface.mkdir()
            (interface / 'driver').symlink_to(driver)
            opened = []
            original = Path.open

            def only_cached_reads(path, mode='r', *args, **kwargs):
                self.assertIn(mode, ('r', 'rb'))
                self.assertTrue(path.is_relative_to(root))
                self.assertIn(path.name, ('idVendor', 'idProduct', 'product', 'bcdDevice', 'version',
                                          'speed', 'busnum', 'devnum', 'bConfigurationValue', 'descriptors'))
                opened.append(path.name)
                return original(path, mode, *args, **kwargs)

            with patch.object(Path, 'open', only_cached_reads), \
                    patch('subprocess.run', side_effect=AssertionError('no subprocess')), \
                    patch('socket.socket', side_effect=AssertionError('no network')):
                report = probe_n3.collect(root)
            self.assertEqual(report['errors'], [])
            self.assertEqual(report['selection'], 'single')
            self.assertEqual(report['devices'][0]['model'], 'DJI Goggles N3')
            self.assertEqual(report['devices'][0]['configurations'][0]['interfaces'][0]['driver'], 'rndis_host')
            self.assertNotIn('serial', opened)
            self.assertNotIn('PRIVATE', json.dumps(report))
            self.assertNotIn('DO-NOT-READ', json.dumps(report))

    def test_unknown_product_is_redacted_and_not_guessed(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake_cache(Path(tmp), product='PRIVATE_IDENTIFIER')
            report = probe_n3.collect(Path(tmp))
            self.assertIsNone(report['devices'][0]['model'])
            self.assertNotIn('PRIVATE_IDENTIFIER', json.dumps(report))

    def test_absent_multiple_and_incomplete_results_have_nonzero_exit(self):
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()):
            root = Path(tmp)
            args = ['--sysfs-root', str(root)]
            self.assertEqual(probe_n3.main(args), 1)
            node = fake_cache(root)
            self.assertEqual(probe_n3.main(args), 0)
            fake_cache(root, name='3-2')
            self.assertEqual(probe_n3.main(args), 2)
            (node / 'descriptors').unlink()
            report = probe_n3.collect(root)
            self.assertTrue(report['errors'])
            self.assertEqual(probe_n3.main(args), 2)

    def test_unavailable_cache_reports_an_error_without_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            report = probe_n3.collect(Path(tmp) / 'missing')
            self.assertTrue(report['errors'])
            self.assertEqual(report['devices'], [])

    def test_mismatched_cached_vidpid_is_not_an_accepted_capture(self):
        with tempfile.TemporaryDirectory() as tmp:
            node = fake_cache(Path(tmp))
            (node / 'idProduct').write_text('1002')
            report = probe_n3.collect(Path(tmp))
            self.assertTrue(report['errors'])
            self.assertNotIn('descriptor_hex', report['devices'][0])


class RequestPlanTests(unittest.TestCase):
    def test_request_plan_is_offline_and_bounded(self):
        with patch.object(probe_n3, 'collect', side_effect=AssertionError('must not inspect a device')), \
                patch('subprocess.run', side_effect=AssertionError('no subprocess')), \
                contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(probe_n3.main(['--request-plan']), 0)
        plan = json.loads(output.getvalue())
        self.assertFalse(plan['transport_implemented'])
        self.assertEqual([r['frame_hex'] for r in plan['requests']], [
            '551304032a1c0000400000000020000000b5b2',
            '550e04662a3c01004000ff002b4b'])
        self.assertEqual([r['command'] for r in plan['requests']], ['00/00', '00/ff'])
        self.assertEqual(plan['limits']['out_packets'], 2)
        self.assertEqual(plan['limits']['total_deadline_ms'], 3000)


if __name__ == '__main__':
    unittest.main()
