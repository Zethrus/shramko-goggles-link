"""Bounded N3 address-resolution check. Default: print the plan without device access.

Linux only; --execute sends at most three ARP probes to the fixed stock-address candidate.
No IP assignment, DHCP, port scan, USB commands, ADB, or video. AGPL-3.0-or-later.
Evidence and authorization scope: docs/N3_USB_NETWORK.md.
"""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import select
import socket
import struct
import sys
import time

import probe_n3
from probe_n3_identity import ProbeStopped, select_target

ETH_P_ARP = 0x0806
TARGET_IP = bytes((192, 168, 60, 2))
ZERO_IP = bytes(4)
BROADCAST = b'\xff' * 6
MAX_SENDS = 3
DEADLINE_SECONDS = 5.0
MAX_FRAMES = 64
MAX_BYTES = 65536
PLAN = {
    'mode': 'offline-plan-only', 'target_ipv4': '192.168.60.2', 'sender_ipv4': '0.0.0.0',
    'protocol': 'Ethernet/IPv4 ARP request (RFC 5227 probe format)',
    'max_requests': MAX_SENDS, 'minimum_interval_seconds': 1,
    'transfer_deadline_seconds': DEADLINE_SECONDS,
    'max_received_frames': MAX_FRAMES, 'max_received_bytes': MAX_BYTES,
    'stop_on_first_matching_reply': True, 'host_network_configuration_changes': False,
    'follow_up_requests': False, 'goggles_root_or_modification': False,
    'scope': 'One owner-approved reachability check; a reply does not establish video support.',
}


def unicast_mac(value):
    return len(value) == 6 and value != bytes(6) and not value[0] & 1


def make_request(mac):
    if not unicast_mac(mac):
        raise ProbeStopped('profile_mismatch', 'Need a nonzero unicast host MAC.')
    ethernet = BROADCAST + mac + struct.pack('!H', ETH_P_ARP)
    arp = struct.pack('!HHBBH', 1, 0x0800, 6, 4, 1) + mac + ZERO_IP + bytes(6) + TARGET_IP
    return (ethernet + arp).ljust(60, b'\0')  # Ethernet minimum, excluding the NIC's FCS.


def match_reply(frame, address, target):
    """Accept only an incoming reply to our exact request on the pinned interface."""
    if (len(address) < 5 or address[0] != target['interface'] or
            address[1] != ETH_P_ARP or address[2] not in (0, 1) or address[3] != 1 or
            not 42 <= len(frame) <= 2048):
        return None
    mac = bytes.fromhex(target['mac_hex'])
    if frame[:6] not in (mac, BROADCAST) or frame[12:14] != b'\x08\x06':
        return None
    if struct.unpack('!HHBBH', frame[14:22]) != (1, 0x0800, 6, 4, 2):
        return None
    peer = frame[22:28]
    if (not unicast_mac(peer) or peer == mac or frame[6:12] != peer or address[4] != peer or
            frame[28:32] != TARGET_IP or frame[32:38] != mac or frame[38:42] != ZERO_IP):
        return None
    return {'sender_ipv4': '192.168.60.2', 'sender_mac_hex': peer.hex(),
            'frame_hex': frame.hex()}


def read_target(usb_root=Path('/sys/bus/usb/devices'), net_root=Path('/sys/class/net')):
    """Cached sysfs only; inherit the existing exact N3 model/descriptor guard."""
    if sys.platform != 'linux':
        raise ProbeStopped('platform', 'This diagnostic requires Linux sysfs and packet sockets.')
    device = select_target(probe_n3.collect(usb_root))
    interfaces = device['configurations'][0]['interfaces']
    for number in (0, 1):
        matches = [i for i in interfaces if i['number'] == number]
        node = usb_root / ('%s:1.%d' % (device['sysfs_device'], number))
        if (len(matches) != 1 or matches[0]['driver'] != 'rndis_host' or
                matches[0]['alternate'] != 0 or int((node / 'bAlternateSetting').read_text()) != 0):
            raise ProbeStopped('profile_mismatch', 'RNDIS must already use its expected driver and alternate.')
    usb_path = (usb_root / device['sysfs_device']).resolve(strict=True)
    usb_interface = (usb_root / (device['sysfs_device'] + ':1.0')).resolve(strict=True)
    if usb_path not in usb_interface.parents:
        raise ProbeStopped('profile_mismatch', 'USB interface parent does not match the selected N3.')
    candidates = [net for net in net_root.iterdir()
                  if (net / 'device').exists() and
                  (net / 'device').resolve(strict=True) == usb_interface]
    if len(candidates) != 1:
        raise ProbeStopped('selection', 'Need exactly one network interface on the selected N3 RNDIS function.')
    net = candidates[0]
    if (net / 'master').exists() or (net / 'master').is_symlink() or (net / 'brport').exists():
        raise ProbeStopped('profile_mismatch', 'Refusing a bridged or enslaved network interface.')
    flags = int((net / 'flags').read_text().strip(), 16)
    mac = bytes.fromhex((net / 'address').read_text().strip().replace(':', ''))
    if (not flags & 1 or (net / 'carrier').read_text().strip() != '1' or
            int((net / 'type').read_text()) != 1 or not unicast_mac(mac)):
        raise ProbeStopped('profile_mismatch', 'Need an already-up Ethernet interface with carrier and a valid MAC.')
    ifindex = int((net / 'ifindex').read_text())
    if ifindex <= 0:
        raise ProbeStopped('profile_mismatch', 'Invalid cached network interface index.')
    return {key: device[key] for key in ('sysfs_device', 'bus', 'address', 'model', 'vid', 'pid',
                                       'active_configuration', 'descriptor_sha256')} | {
        'interface': net.name, 'ifindex': ifindex, 'mac_hex': mac.hex(),
        'network_path': str(net.resolve(strict=True)), 'usb_interface_path': str(usb_interface),
        'flags': flags, 'carrier': 1,
    }


class PacketLink:
    """One nonblocking ARP-only socket, bound to the prevalidated N3 network interface."""
    def __init__(self, target):
        self.target = target
        self.request = make_request(bytes.fromhex(target['mac_hex']))
        self.sock = None
        self.attempts = 0

    def open(self):
        # Protocol zero receives nothing until bind restricts both interface and EtherType.
        self.sock = socket.socket(socket.AF_PACKET, socket.SOCK_RAW | socket.SOCK_NONBLOCK, 0)
        if socket.if_nametoindex(self.target['interface']) != self.target['ifindex']:
            raise ProbeStopped('device_changed', 'Network interface index changed before bind.')
        self.sock.bind((self.target['interface'], ETH_P_ARP))
        bound = self.sock.getsockname()
        if (bound[0] != self.target['interface'] or bound[1] != ETH_P_ARP or bound[3] != 1 or
                bound[4] != bytes.fromhex(self.target['mac_hex']) or
                socket.if_nametoindex(bound[0]) != self.target['ifindex']):
            raise ProbeStopped('device_changed', 'Bound socket no longer matches the selected interface.')

    def send(self, frame):
        if self.attempts >= MAX_SENDS or frame != self.request:
            raise ProbeStopped('internal_guard', 'Only three copies of the fixed ARP probe are permitted.')
        self.attempts += 1  # A failed or partial send consumes its attempt; no transport retry.
        return self.sock.send(frame)

    def receive(self, maximum, timeout):
        if not 0 < maximum <= 2048 or not 0 < timeout <= 0.1:
            raise ProbeStopped('internal_guard', 'Receive buffer or wait exceeds its bound.')
        if not select.select([self.sock], [], [], timeout)[0]:
            return None
        try:
            data, ancillary, flags, address = self.sock.recvmsg(maximum)
        except BlockingIOError:
            return None
        if flags & socket.MSG_TRUNC:
            raise ProbeStopped('truncated_frame', 'Oversized ARP frame; stop without further sends.')
        return data, address

    def close(self):
        if self.sock is not None:
            self.sock.close()
            self.sock = None


def run_probe(inventory=read_target, transport_factory=PacketLink, clock=time.monotonic):
    report = {'schema_version': 1, 'utc': datetime.now(timezone.utc).isoformat(),
              'result': 'not_started', 'target_ipv4': '192.168.60.2', 'writes': [],
              'received_frames': 0, 'received_bytes': 0, 'receive_polls': 0,
              'ignored_frames': 0, 'cleanup_errors': [], 'socket_closed': False,
              'video_input_proven': False, 'network_configuration_changed_by_probe': False}
    started = clock()
    transfer_started = None
    target = link = None
    try:
        report['device'] = target = inventory()
        request = make_request(bytes.fromhex(target['mac_hex']))
        link = transport_factory(target)
        transfer_started = clock()
        deadline = transfer_started + DEADLINE_SECONDS
        link.open()
        next_send = clock()
        report['result'] = 'no_reply'
        while clock() < deadline:
            if report['received_frames'] >= MAX_FRAMES or report['received_bytes'] >= MAX_BYTES:
                raise ProbeStopped('receive_limit', 'Receive budget exhausted; no further requests.')
            if report['receive_polls'] >= 256:
                raise ProbeStopped('receive_limit', 'Polling budget exhausted; no further requests.')
            if len(report['writes']) < MAX_SENDS and clock() >= next_send:
                if inventory() != target:
                    raise ProbeStopped('device_changed', 'Cached USB/network identity changed before transmission.')
                if clock() >= deadline:
                    break
                event = {'elapsed_ms': round((clock() - transfer_started) * 1000, 3),
                         'frame_hex': request.hex()}
                report['writes'].append(event)
                count = link.send(request)
                event['transferred'] = count
                if count != len(request):
                    raise ProbeStopped('send_failed', 'Partial ARP send; no retry.')
                next_send = clock() + 1.0
            remaining = deadline - clock()
            if remaining <= 0:
                break
            wait = min(0.1, remaining)
            if len(report['writes']) < MAX_SENDS:
                wait = min(wait, max(0.0, next_send - clock()))
            if wait <= 0:
                continue
            report['receive_polls'] += 1
            packet = link.receive(min(2048, MAX_BYTES - report['received_bytes']), wait)
            if packet is None:
                continue
            frame, address = packet
            report['received_frames'] += 1
            report['received_bytes'] += len(frame)
            if clock() >= deadline:
                break
            reply = match_reply(frame, address, target)
            if reply is not None:
                report.update(result='reachable', reply=reply)
                break
            report['ignored_frames'] += 1
    except ProbeStopped as exc:
        report.update(result=exc.code, detail=str(exc))
    except PermissionError:
        report.update(result='permission_denied', detail='Host raw-socket access denied; no permission changes attempted.')
    except KeyboardInterrupt:
        report.update(result='interrupted', detail='Operator interrupted; no further requests.')
    except Exception as exc:
        report.update(result='host_error', detail=type(exc).__name__)
    finally:
        if transfer_started is not None:
            report['transfer_elapsed_ms'] = round((clock() - transfer_started) * 1000, 3)
        if link is not None:
            try:
                link.close()
                report['socket_closed'] = True
            except Exception as exc:
                report['cleanup_errors'].append(type(exc).__name__)
                report['protocol_result'] = report['result']
                report['result'] = 'cleanup_error'
        if target is not None:
            try:
                report['post_device'] = inventory()
                report['cached_state_matches'] = target == report['post_device']
            except Exception as exc:
                report['cached_state_matches'] = False
                report['post_check_error'] = type(exc).__name__
        report['total_elapsed_ms'] = round((clock() - started) * 1000, 3)
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--execute', action='store_true', help='perform one approved bounded check')
    parser.add_argument('--output', type=Path, help='new local JSON report; contains MAC addresses')
    args = parser.parse_args(argv)
    if not args.execute:
        print(json.dumps(PLAN, indent=2))
        return 0
    if args.output is None:
        parser.error('--execute requires --output for a local evidence record')
    with args.output.open('x', encoding='utf-8') as output:
        report = run_probe()
        json.dump(report, output, indent=2)
        output.write('\n')
    summary = {key: report.get(key) for key in ('result', 'detail', 'transfer_elapsed_ms',
               'received_frames', 'cached_state_matches', 'socket_closed', 'cleanup_errors')}
    summary['request_attempts'] = len(report['writes'])
    print(json.dumps(summary, indent=2))
    return 0 if (report['result'] == 'reachable' and report.get('cached_state_matches') and
                 report['socket_closed'] and not report['cleanup_errors']) else 1


if __name__ == '__main__':
    raise SystemExit(main())
