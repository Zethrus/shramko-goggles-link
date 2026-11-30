"""Host-only regression tests: blocked devices must never reach privileged operations."""
import contextlib
import io
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

REPO = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(REPO), str(REPO / 'orchestrator')]
import shramko_goggles_link as app
import deploy_goggles3 as deploy
import duml
import goggles_usb
import winpnp
from device_profiles import (GOGGLES3, GOGGLES_N3, UnsupportedDevice, adb_model,
                             product_model, select_adb_goggles3)


def usb_nodes(product='Goggles3-REDACTED', serial='FAKE', adb=False):
    parent = 'USB\\VID_2CA3&PID_0020\\' + serial
    base = dict(vid=0x2ca3, pid=0x0020, problem=0, cls='USB', name='USB Composite Device')
    return [dict(base, id=parent, mi=None, parent='USB\\ROOT', bus_name=product, service='usbccgp'),
            dict(base, id=parent.replace('\\' + serial, '&MI_02\\' + serial) if adb else
                 parent.replace('\\' + serial, '&MI_04\\' + serial), mi=2 if adb else 4,
                 parent=parent, bus_name='', service='WinUSB')]


G3_DESCRIPTION = 'product:e3t_zv902 model:DJI_Goggles_3 device:e3t_zv902 transport_id:1'


class ModelTests(unittest.TestCase):
    def test_exact_identities(self):
        for identity in ('zv902', 'E3T ZV902', 'e3t_zv902'):
            self.assertEqual(duml.model_name(identity), GOGGLES3)
        for identity in ('zv9020', 'not_zv902', 'zv902_unknown', 'E3T ZV902 N3', 'E3T ZV300', None):
            self.assertIsNone(duml.model_name(identity))
        self.assertEqual(product_model('Goggles_N3-PRIVATE'), GOGGLES_N3)
        self.assertEqual(product_model('Goggles3-PRIVATE'), GOGGLES3)
        self.assertIsNone(product_model('DJI device 2ca3:0020'))

    def test_adb_conflicts_and_broad_matches_are_not_goggles3(self):
        self.assertEqual(adb_model(G3_DESCRIPTION), GOGGLES3)
        for description in ('product:DJI model:e3t', 'product:zv9020', 'model:Goggles3-unknown',
                            'product:e3t_zv300 model:Goggles_N3',
                            'product:e3t_zv902 model:Goggles_N3'):
            self.assertNotEqual(adb_model(description), GOGGLES3)
            with self.assertRaises(UnsupportedDevice):
                select_adb_goggles3([('FAKE', 'device', description)])

    def test_adb_selects_only_g3_and_never_switches_a_pinned_serial(self):
        rows = [('PHONE', 'device', 'product:pixel model:Pixel device:pixel'),
                ('G3', 'device', G3_DESCRIPTION)]
        self.assertEqual(select_adb_goggles3(rows), 'G3')
        self.assertIsNone(select_adb_goggles3(rows, serial='DISCONNECTED'))
        with self.assertRaises(UnsupportedDevice):
            select_adb_goggles3(rows, serial='PHONE')
        self.assertIsNone(select_adb_goggles3([('G3', 'offline', G3_DESCRIPTION)]))
        self.assertIsNone(select_adb_goggles3(rows[:1]))

    def test_multiple_adb_candidates_block_even_if_one_is_offline(self):
        for state in ('device', 'offline', 'unauthorized'):
            rows = [('G3', 'device', G3_DESCRIPTION),
                    ('N3', state, 'model:Goggles_N3')]
            with self.assertRaises(UnsupportedDevice):
                select_adb_goggles3(rows)

    def test_multiple_physical_usb_devices_are_not_silently_selected(self):
        for other in ('Goggles_N3-FAKE', 'Goggles3-FAKE', 'Avata-FAKE', ''):
            with self.assertRaises(UnsupportedDevice):
                winpnp.list_goggles(usb_nodes() + usb_nodes(other, serial='SECOND'))
        self.assertEqual(len(winpnp.list_goggles(usb_nodes())), 2)
        self.assertEqual(winpnp.list_goggles(usb_nodes('Avata-FAKE')), [])


class UsbGuardTests(unittest.TestCase):
    def test_libusb_path_rejects_n3_and_multiple_devices_before_selecting_interfaces(self):
        usb = types.ModuleType('usb')
        usb.core = types.ModuleType('usb.core')
        usb.util = types.ModuleType('usb.util')
        for products in (['Goggles_N3-X'], ['Goggles3-X', 'Goggles3-Y'], ['unknown']):
            devices = [Mock(product=product) for product in products]
            usb.core.find = Mock(return_value=devices)
            with patch.dict(sys.modules, {'usb': usb, 'usb.core': usb.core, 'usb.util': usb.util}):
                with self.assertRaises(UnsupportedDevice):
                    goggles_usb.Goggles._open_libusb1({(0x04, 0x85)})
            for device in devices:
                device.get_active_configuration.assert_not_called()

    def test_windows_open_blocks_n3_before_driver_or_transport_work(self):
        for service in (False, True):
            with patch.object(goggles_usb.sys, 'platform', 'win32'), \
                    patch.object(winpnp, 'usb_nodes', return_value=usb_nodes('Goggles_N3-X', adb=service)), \
                    patch.object(winpnp, 'interface_guids') as guids, \
                    patch.object(goggles_usb, '_libusb0_links') as links:
                with self.assertRaises(UnsupportedDevice):
                    goggles_usb.Goggles.open()
                guids.assert_not_called()
                links.assert_not_called()

    def test_direct_detect_and_enable_require_product_identity_before_opening_links(self):
        for model in (GOGGLES_N3, None, 'DJI Goggles 2'):
            for method in ('detect', 'enable'):
                g = goggles_usb.Goggles([], model=model)
                with patch.object(g, '_each_open_link') as opened:
                    with self.assertRaises(UnsupportedDevice):
                        getattr(g, method)()
                    opened.assert_not_called()

    def test_enable_revalidates_the_identity_on_its_live_link(self):
        for identity in ('zv900', 'unknown', 'zv9020', 'E3T ZV902'):
            g = goggles_usb.Goggles([], model=GOGGLES3)
            reply = ('<dji id="%s" formal="01.00.1400"></dji>' % identity).encode()
            with patch.object(g, '_each_open_link', return_value=iter([Mock(label='fake')])), \
                    patch.object(g, '_drain'), patch.object(g, '_handshake', return_value=reply), \
                    patch.object(g, '_run_enable', return_value=True) as enable:
                if identity == 'E3T ZV902':
                    self.assertTrue(g.enable(log=lambda _: None))
                    enable.assert_called_once()
                else:
                    with self.assertRaises(UnsupportedDevice):
                        g.enable(log=lambda _: None)
                    enable.assert_not_called()


class LauncherGuardTests(unittest.TestCase):
    def test_elevated_driver_binding_revalidates_model_and_interface(self):
        for product, wrong_interface in (('Goggles_N3-X', False), ('Goggles3-X', True),
                                          ('Goggles3-X', False)):
            nodes = usb_nodes(product)
            instance = nodes[0 if wrong_interface else 1]['id']
            with tempfile.TemporaryDirectory() as tmp, \
                    patch.object(winpnp, 'usb_nodes', return_value=nodes), \
                    patch.object(winpnp, 'bind_winusb') as bind:
                result = app.bind_winusb_elevated([instance, 'WinUsb Device', str(Path(tmp) / 'result')])
                if product.startswith('Goggles3') and not wrong_interface:
                    self.assertEqual(result, 0)
                    bind.assert_called_once()
                else:
                    self.assertEqual(result, 1)
                    bind.assert_not_called()

    def test_unsupported_usb_model_stops_before_adb_handshake_or_driver_setup(self):
        for product in ('Goggles_N3-FAKE', 'Goggles2-FAKE', '', 'unknown'):
            for service in (False, True):
                adb = Mock()
                with patch.object(winpnp, 'usb_nodes', return_value=usb_nodes(product, adb=service)), \
                        patch.object(goggles_usb.Goggles, 'open') as opened, \
                        patch.object(app, 'setup_winusb') as setup:
                    with self.assertRaises(UnsupportedDevice):
                        app.reach_service_mode(adb)
                    adb.find_goggles.assert_not_called()
                    opened.assert_not_called()
                    setup.assert_not_called()

    def test_g3_launcher_reaches_enable_and_then_the_identified_adb_path(self):
        adb = Mock()
        adb.find_goggles.side_effect = [None, 'G3']
        g = Mock(adb_mode=False, driver='fake', iface_summary=[])
        g.detect.return_value = dict(handshake_ok=True, device_id='E3T ZV902',
                                     model=GOGGLES3, firmware='01.00.1400')
        g.enable.return_value = True
        with patch.object(winpnp, 'usb_nodes', return_value=usb_nodes()), \
                patch.object(goggles_usb.Goggles, 'open', return_value=g), \
                patch.object(app.time, 'sleep'), contextlib.redirect_stdout(io.StringIO()):
            app.reach_service_mode(adb)
        g.enable.assert_called_once()

    def test_launcher_does_not_enable_a_mismatched_manifest(self):
        adb = Mock()
        adb.find_goggles.return_value = None
        g = Mock(adb_mode=False, driver='fake', iface_summary=[])
        g.detect.return_value = dict(handshake_ok=True, device_id='unknown', model=GOGGLES3)
        with patch.object(winpnp, 'usb_nodes', return_value=usb_nodes()), \
                patch.object(goggles_usb.Goggles, 'open', return_value=g):
            with self.assertRaises(UnsupportedDevice):
                app.reach_service_mode(adb)
        g.enable.assert_not_called()

    def test_existing_adb_route_rejects_n3_with_no_shell_probe(self):
        adb = deploy.Adb('never-execute-adb')
        result = subprocess.CompletedProcess([], 0, 'List of devices attached\nN3 device model:Goggles_N3\n', '')
        with patch.object(winpnp, 'usb_nodes', return_value=[]), \
                patch.object(deploy.subprocess, 'run', return_value=result) as run:
            with self.assertRaises(UnsupportedDevice):
                app.reach_service_mode(adb)
        self.assertEqual(run.call_args.args[0], ['never-execute-adb', 'devices', '-l'])
        self.assertEqual(run.call_count, 1)


class DeploymentGuardTests(unittest.TestCase):
    def test_direct_deploy_rechecks_model_before_selinux_shell_push_or_forward(self):
        for desc in ('model:Goggles_N3', 'product:zv900', 'product:DJI', ''):
            adb = deploy.Adb('never-execute-adb', serial='PINNED')
            with patch.object(adb, 'devices', return_value=[('PINNED', 'device', desc)]), \
                    patch.object(adb, 'shell') as shell, patch.object(adb, 'push') as push, \
                    patch.object(adb, 'forward') as forward, \
                    patch.object(deploy, 'selinux_permissive') as selinux:
                with self.assertRaises(UnsupportedDevice):
                    deploy.deploy(adb)
                for operation in (shell, push, forward, selinux):
                    operation.assert_not_called()

    def test_g3_deploy_passes_model_guard(self):
        adb = deploy.Adb('never-execute-adb', serial='G3')
        with patch.object(adb, 'devices', return_value=[('G3', 'device', G3_DESCRIPTION)]), \
                patch.object(deploy, 'selinux_permissive', return_value=False) as selinux:
            # Stop at the first mocked deployment step; no device operation is executed.
            with self.assertRaises(SystemExit):
                deploy.deploy(adb, log=lambda _: None)
            selinux.assert_called_once()


if __name__ == '__main__':
    unittest.main()
