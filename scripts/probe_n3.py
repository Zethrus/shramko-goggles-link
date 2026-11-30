"""Report Linux's cached DJI USB descriptors, or print an OFFLINE request proposal.

This tool never opens a USB device, claims an interface, uses ADB, or sends packets.
It needs only Python's standard library. AGPL-3.0-or-later.
"""
import argparse
import hashlib
import json
import platform
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / 'orchestrator'))
from device_profiles import product_model  # noqa: E402
import duml  # noqa: E402


def parse_descriptors(data):
    """Parse cached device/configuration/interface/endpoint descriptors with bounds checks."""
    if len(data) < 18 or data[:2] != b'\x12\x01':
        raise ValueError('missing or truncated USB device descriptor')
    configs = []
    offset = 18
    while offset < len(data):
        if offset + 9 > len(data) or data[offset:offset + 2] != b'\x09\x02':
            raise ValueError('missing or truncated configuration descriptor')
        total = int.from_bytes(data[offset + 2:offset + 4], 'little')
        end = offset + total
        if total < 9 or end > len(data):
            raise ValueError('invalid configuration total length')
        config = {'value': data[offset + 5], 'interface_count': data[offset + 4],
                  'total_length': total, 'interfaces': []}
        offset += 9
        interface = None
        while offset < end:
            if offset + 2 > end:
                raise ValueError('truncated descriptor header')
            length, kind = data[offset:offset + 2]
            if length < 2 or offset + length > end:
                raise ValueError('invalid descriptor length')
            desc = data[offset:offset + length]
            if kind == 4:
                if length < 9:
                    raise ValueError('truncated interface descriptor')
                interface = {'number': desc[2], 'alternate': desc[3], 'endpoint_count': desc[4],
                             'class': '%02x/%02x/%02x' % tuple(desc[5:8]), 'endpoints': []}
                config['interfaces'].append(interface)
            elif kind == 5:
                if length < 7 or interface is None:
                    raise ValueError('truncated endpoint or endpoint without interface')
                packet = int.from_bytes(desc[4:6], 'little')
                interface['endpoints'].append({
                    'address': '0x%02x' % desc[2], 'direction': 'in' if desc[2] & 0x80 else 'out',
                    'transfer': ('control', 'isochronous', 'bulk', 'interrupt')[desc[3] & 3],
                    'max_packet_size': packet & 0x7ff, 'interval': desc[6]})
            elif kind in (1, 2, 3):
                raise ValueError('unexpected device/configuration/string descriptor inside configuration')
            offset += length
        if len({i['number'] for i in config['interfaces']}) != config['interface_count']:
            raise ValueError('interface count mismatch')
        identities = [(i['number'], i['alternate']) for i in config['interfaces']]
        if len(set(identities)) != len(identities):
            raise ValueError('duplicate interface alternate setting')
        for interface in config['interfaces']:
            endpoints = interface['endpoints']
            if len(endpoints) != interface['endpoint_count']:
                raise ValueError('endpoint count mismatch')
            if len({e['address'] for e in endpoints}) != len(endpoints):
                raise ValueError('duplicate endpoint address')
        configs.append(config)
    if len(configs) != data[17]:
        raise ValueError('configuration count mismatch')
    return configs


def collect(sysfs_root=Path('/sys/bus/usb/devices')):
    """Read allowlisted cached attributes only; report incomplete reads without a USB fallback."""
    root = Path(sysfs_root)
    report = {'schema_version': 1, 'source': 'linux-sysfs-cache',
              'host': {'system': platform.system(), 'release': platform.release(),
                       'machine': platform.machine()},
              'devices': [], 'errors': [], 'selection': 'none'}
    try:
        entries = sorted(root.iterdir())
    except OSError as exc:
        report['errors'].append('USB cache unavailable: %s' % type(exc).__name__)
        return report
    for node in entries:
        if ':' in node.name or node.name.startswith('usb'):
            continue
        try:
            if (node / 'idVendor').read_text().strip().lower() != '2ca3':
                continue
        except FileNotFoundError:
            continue  # non-device entry, or disconnected during inventory
        except OSError as exc:
            report['errors'].append('%s: cannot read vendor (%s)' % (node.name, type(exc).__name__))
            continue
        device = {'sysfs_device': node.name}
        report['devices'].append(device)
        try:
            def read(name):
                return (node / name).read_text(encoding='utf-8', errors='replace').strip()

            product = read('product')
            model = product_model(product)
            device.update(vid=read('idVendor').lower(), pid=read('idProduct').lower(),
                          model=model, product=product.split('-', 1)[0].strip() if model else '[unrecognized product redacted]',
                          product_suffix_redacted='-' in product, bcd_device=read('bcdDevice'),
                          usb_version=read('version'), speed_mbps=float(read('speed')),
                          bus=int(read('busnum')), address=int(read('devnum')),
                          active_configuration=int(read('bConfigurationValue')))
            data = (node / 'descriptors').read_bytes()
            configs = parse_descriptors(data)
            if (int.from_bytes(data[8:10], 'little') != int(device['vid'], 16) or
                    int.from_bytes(data[10:12], 'little') != int(device['pid'], 16)):
                raise ValueError('cached VID/PID and descriptors disagree')
            for config in configs:
                for interface in config['interfaces']:
                    driver = root / ('%s:%d.%d' % (node.name, config['value'], interface['number'])) / 'driver'
                    interface['driver'] = driver.resolve(strict=True).name if driver.is_symlink() else None
            device.update(descriptor_hex=data.hex(), descriptor_bytes=len(data),
                          descriptor_sha256=hashlib.sha256(data).hexdigest(), configurations=configs)
        except (OSError, ValueError) as exc:
            # Do not print raw exception text: device-controlled product strings may contain identifiers.
            report['errors'].append('%s: incomplete or invalid cached descriptors (%s)' %
                                    (node.name, type(exc).__name__))
    report['selection'] = ('none' if not report['devices'] else
                           'single' if len(report['devices']) == 1 else 'multiple')
    return report


def request_plan():
    """Serialize two proposed identity-session packets offline. This is not a sender."""
    source = ('https://github.com/Ammaar-Alam/goggles-bridge/blob/'
              'b307f4d08f3c361a5b823094d487328dd7d08738/goggles_bridge/control.py')
    requests = []
    for name, dst, command, payload, seq in (
            ('heartbeat', 0x1c, 0x00, bytes.fromhex('000020000000'), 0),
            ('identity', 0x3c, 0xff, b'\0', 1)):
        requests.append({'name': name, 'destination': '28/%d' % (dst >> 5),
                         'command': '00/%02x' % command, 'sequence': seq,
                         'payload_hex': payload.hex(),
                         'frame_hex': duml.make_pkt(dst, 0, command, payload, 0x40, seq).hex()})
    return {'mode': 'offline-proposal-only', 'source': source, 'transport_implemented': True,
            'active_tool': 'scripts/probe_n3_identity.py --execute --output <new-local-report.json>',
            'interface': 4, 'out_endpoint': '0x04', 'in_endpoint': '0x85',
            'source_route': '10/1', 'requests': requests,
            'execution_rule': 'Send identity only after a valid matching successful heartbeat reply. '
                              'One attempt per request; no retries or ongoing heartbeat.',
            'limits': {'out_packets': 2, 'write_timeout_ms': 500, 'reply_deadline_ms': 1000,
                       'read_timeout_ms': 50, 'total_deadline_ms': 3000, 'total_receive_bytes': 65536,
                       'read_calls': 128},
            'approval': 'Active USB requests require separate approval; this command sends nothing.'}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--sysfs-root', type=Path, default=Path('/sys/bus/usb/devices'),
                        help='Linux USB cache directory (or a saved fixture directory)')
    parser.add_argument('--request-plan', action='store_true', help='print proposed request bytes OFFLINE')
    parser.add_argument('--output', type=Path, help='write the JSON report to a local file')
    args = parser.parse_args(argv)
    report = request_plan() if args.request_plan else collect(args.sysfs_root)
    output = json.dumps(report, indent=2) + '\n'
    if args.output:
        args.output.write_text(output, encoding='utf-8')
    else:
        print(output, end='')
    if args.request_plan:
        return 0
    return 2 if report['errors'] or report.get('selection') == 'multiple' else (0 if report['devices'] else 1)


if __name__ == '__main__':
    raise SystemExit(main())
