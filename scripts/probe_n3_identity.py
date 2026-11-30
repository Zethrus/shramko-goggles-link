"""One bounded N3 heartbeat/identity experiment. Default: print the plan, send nothing.

Linux only. --execute explicitly enables the two approved requests; --output is then required.
Uses the installed libusb through ctypes, with no driver/configuration changes or retries.
AGPL-3.0-or-later. Protocol provenance: docs/GOGGLES_N3.md.
"""
import argparse
import ctypes as C
import ctypes.util
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import sys
import time

import probe_n3
import duml

DESCRIPTOR_SHA256 = '467f73edfc4665762ab3c3633aff7cd25a03483d3ae7d340e4a51098147f9ee0'
PLAN = probe_n3.request_plan()
REQUESTS = tuple(bytes.fromhex(item['frame_hex']) for item in PLAN['requests'])
TIMEOUT = -7
RECEIVE_LIMIT = 65536


class ProbeStopped(RuntimeError):
    def __init__(self, code, detail):
        super().__init__(detail)
        self.code = code


def select_target(report):
    if report['errors'] or len(report['devices']) != 1:
        raise ProbeStopped('selection', 'Need exactly one completely inventoried DJI device.')
    device = report['devices'][0]
    if (device.get('model') != 'DJI Goggles N3' or device.get('vid') != '2ca3' or
            device.get('pid') != '0020' or device.get('descriptor_sha256') != DESCRIPTOR_SHA256 or
            device.get('active_configuration') != 1 or device.get('speed_mbps') != 480):
        raise ProbeStopped('profile_mismatch', 'Device does not match the approved N3 descriptor profile.')
    configs = device.get('configurations', [])
    if len(configs) != 1 or configs[0]['value'] != 1:
        raise ProbeStopped('profile_mismatch', 'Unexpected USB configuration.')
    interfaces = [i for i in configs[0]['interfaces'] if i['number'] == 4]
    if len(interfaces) != 1:
        raise ProbeStopped('profile_mismatch', 'Expected one alternate setting on interface 4.')
    interface = interfaces[0]
    endpoints = sorted((e['address'], e['transfer'], e['max_packet_size']) for e in interface['endpoints'])
    if (interface['class'] != 'ff/43/01' or interface['alternate'] != 0 or interface['driver'] or
            endpoints != [('0x04', 'bulk', 512), ('0x85', 'bulk', 512)]):
        raise ProbeStopped('profile_mismatch', 'Interface 4 is changed or has a bound driver.')
    if (not re.fullmatch(r'\d+-\d+(?:\.\d+)*', device['sysfs_device']) or
            not 1 <= device['bus'] <= 255 or not 1 <= device['address'] <= 127):
        raise ProbeStopped('profile_mismatch', 'Invalid cached USB location.')
    return device


def read_target(root=Path('/sys/bus/usb/devices')):
    device = select_target(probe_n3.collect(root))
    interface = root / (device['sysfs_device'] + ':1.4')
    if int((interface / 'bAlternateSetting').read_text()) != 0:
        raise ProbeStopped('profile_mismatch', 'Interface 4 must already be in alternate setting 0.')
    # Retain only redacted identity and routing data in the active report.
    return {key: device[key] for key in ('sysfs_device', 'bus', 'address', 'model', 'vid', 'pid',
                                       'bcd_device', 'active_configuration', 'descriptor_sha256')}


class DeviceDescriptor(C.Structure):
    _fields_ = [(name, typ) for name, typ in (
        ('length', C.c_uint8), ('type', C.c_uint8), ('usb', C.c_uint16),
        ('cls', C.c_uint8), ('subclass', C.c_uint8), ('protocol', C.c_uint8),
        ('packet0', C.c_uint8), ('vid', C.c_uint16), ('pid', C.c_uint16),
        ('revision', C.c_uint16), ('manufacturer', C.c_uint8), ('product', C.c_uint8),
        ('serial', C.c_uint8), ('configurations', C.c_uint8))]


class LibusbLink:
    """A single Linux handle, opened by cached bus/address, with only MI04 bulk I/O."""
    def __init__(self, target, library=None):
        if sys.platform != 'linux':
            raise ProbeStopped('platform', 'This bounded probe is implemented for Linux only.')
        self.target = target
        self.context, self.handle = C.c_void_p(), C.c_void_p()
        self.initialized = self.claimed = False
        self.out_count = 0
        if library is None:
            name = ctypes.util.find_library('usb-1.0')
            if not name:
                raise ProbeStopped('dependency', 'System libusb is unavailable; no packages were installed.')
            library = C.CDLL(name)
        self.lib = library
        pointer = C.c_void_p
        signatures = {
            'init': (C.c_int, [C.POINTER(pointer)]),
            'exit': (None, [pointer]),
            'get_device_list': (C.c_ssize_t, [pointer, C.POINTER(C.POINTER(pointer))]),
            'free_device_list': (None, [C.POINTER(pointer), C.c_int]),
            'get_bus_number': (C.c_uint8, [pointer]),
            'get_device_address': (C.c_uint8, [pointer]),
            'get_device_descriptor': (C.c_int, [pointer, C.POINTER(DeviceDescriptor)]),
            'open': (C.c_int, [pointer, C.POINTER(pointer)]),
            'kernel_driver_active': (C.c_int, [pointer, C.c_int]),
            'claim_interface': (C.c_int, [pointer, C.c_int]),
            'release_interface': (C.c_int, [pointer, C.c_int]),
            'close': (None, [pointer]),
            'bulk_transfer': (C.c_int, [pointer, C.c_uint8, pointer, C.c_int, C.POINTER(C.c_int), C.c_uint]),
        }
        for name, (result, args) in signatures.items():
            function = getattr(self.lib, 'libusb_' + name)
            function.restype, function.argtypes = result, args

    @staticmethod
    def check(code, operation):
        if code < 0:
            raise ProbeStopped('usb_error', '%s failed (libusb %d); no retry.' % (operation, code))

    def open(self):
        self.check(self.lib.libusb_init(C.byref(self.context)), 'initialize')
        self.initialized = True
        devices = C.POINTER(C.c_void_p)()
        try:
            count = self.lib.libusb_get_device_list(self.context, C.byref(devices))
            self.check(count, 'enumerate')
            matches = [devices[i] for i in range(count)
                       if self.lib.libusb_get_bus_number(devices[i]) == self.target['bus'] and
                       self.lib.libusb_get_device_address(devices[i]) == self.target['address']]
            if len(matches) != 1:
                raise ProbeStopped('selection', 'Cached USB location is no longer uniquely present.')
            descriptor = DeviceDescriptor()
            self.check(self.lib.libusb_get_device_descriptor(matches[0], C.byref(descriptor)), 'descriptor')
            if (descriptor.vid, descriptor.pid, descriptor.revision) != (0x2ca3, 0x0020, 0x0504):
                raise ProbeStopped('profile_mismatch', 'Handle descriptor differs from the cached N3.')
            self.check(self.lib.libusb_open(matches[0], C.byref(self.handle)), 'open')
        finally:
            if devices:
                self.lib.libusb_free_device_list(devices, 1)

    def claim(self):
        active = self.lib.libusb_kernel_driver_active(self.handle, 4)
        self.check(active, 'inspect interface driver')
        if active:
            raise ProbeStopped('busy', 'Interface 4 has a driver; it will not be detached.')
        # Auto-detach is disabled on a new libusb handle. Never enable it.
        self.check(self.lib.libusb_claim_interface(self.handle, 4), 'claim interface 4')
        self.claimed = True

    def _transfer(self, endpoint, buffer, timeout_ms):
        if not self.claimed or not 1 <= timeout_ms <= 500:
            raise ProbeStopped('internal_guard', 'Transfer requires the claimed interface and a finite timeout.')
        transferred = C.c_int()
        code = self.lib.libusb_bulk_transfer(self.handle, endpoint, buffer, len(buffer),
                                             C.byref(transferred), timeout_ms)
        if not 0 <= transferred.value <= len(buffer):
            raise ProbeStopped('transfer_count', 'USB library returned an invalid transfer length.')
        return code, transferred.value

    def write(self, packet, timeout_ms):
        if self.out_count >= 2 or packet != REQUESTS[self.out_count]:
            raise ProbeStopped('internal_guard', 'Only the two approved packets, once in order, are allowed.')
        self.out_count += 1  # A failed/partial write also consumes its one attempt.
        return self._transfer(0x04, C.create_string_buffer(packet, len(packet)), timeout_ms)

    def read(self, length, timeout_ms):
        if not 512 <= length <= 4096 or length % 512 or not 1 <= timeout_ms <= 50:
            raise ProbeStopped('internal_guard', 'Read exceeds the approved buffer or timeout bound.')
        buffer = C.create_string_buffer(length)
        code, count = self._transfer(0x85, buffer, timeout_ms)
        return code, buffer.raw[:count]

    def close(self):
        errors = []
        try:
            if self.claimed:
                code = self.lib.libusb_release_interface(self.handle, 4)
                if code < 0:
                    errors.append('release interface: libusb %d' % code)
                self.claimed = False
        finally:
            try:
                if self.handle:
                    self.lib.libusb_close(self.handle)
                    self.handle = C.c_void_p()
            finally:
                if self.initialized:
                    self.lib.libusb_exit(self.context)
                    self.initialized = False
        return errors


class ReplyStream:
    """Strict V1 framing: preserve partial frames, reject corruption without resynchronizing."""
    def __init__(self):
        self.buffer = bytearray()

    def feed(self, data):
        self.buffer.extend(data)
        packets = []
        while self.buffer:
            if self.buffer[0] != 0x55:
                raise ProbeStopped('malformed', 'Unexpected V1 frame marker.')
            if len(self.buffer) < 4:
                break
            word = int.from_bytes(self.buffer[1:3], 'little')
            length = word & 0x3ff
            if word >> 10 != 1 or length < 13 or duml.crc8(self.buffer[:3]) != self.buffer[3]:
                raise ProbeStopped('malformed', 'Invalid V1 header, length, version, or CRC8.')
            if len(self.buffer) < length:
                break
            packet = bytes(self.buffer[:length])
            if duml.crc16(packet[:-2]) != int.from_bytes(packet[-2:], 'little') or packet[8] & 0x1f:
                raise ProbeStopped('malformed', 'Invalid CRC16 or encrypted/reserved framing.')
            packets.append(packet)
            del self.buffer[:length]
        return packets


def timeout_ms(deadline, maximum, clock):
    remaining = int((deadline - clock()) * 1000)
    if remaining < 1:
        raise ProbeStopped('timeout', 'Reply or experiment deadline reached; no retry.')
    return min(maximum, remaining)  # libusb timeout 0 would mean unlimited: never pass it.


def exchange(link, report, deadline, clock):
    stream = ReplyStream()
    for request, definition in zip(REQUESTS, PLAN['requests']):
        wait_ms = timeout_ms(deadline, 500, clock)
        event = {'name': definition['name'], 'frame_hex': request.hex(), 'timeout_ms': wait_ms}
        report['writes'].append(event)
        code, count = link.write(request, wait_ms)
        event.update(code=code, transferred=count)
        if code != 0 or count != len(request):
            raise ProbeStopped('write_failed', 'Request write failed, timed out, or was partial; no retry.')
        reply_deadline = min(deadline, clock() + 1.0)
        matched = None
        while matched is None:
            wait_ms = timeout_ms(reply_deadline, 50, clock)
            remaining = (RECEIVE_LIMIT - report['received_bytes']) // 512 * 512
            if remaining < 512 or report['read_calls'] >= 128:
                raise ProbeStopped('receive_limit', 'Receive-byte or read-call limit reached.')
            report['read_calls'] += 1
            code, data = link.read(min(4096, remaining), wait_ms)
            report['received_bytes'] += len(data)
            if data:
                report['read_chunks'].append({'code': code, 'hex': data.hex()})
            if code not in (0, TIMEOUT):
                raise ProbeStopped('read_failed', 'USB read failed (libusb %d); no retry.' % code)
            if clock() >= reply_deadline:
                raise ProbeStopped('timeout', 'Reply arrived after its deadline; no further request.')
            # libusb may return bytes with a timeout: keep them, without retrying the request.
            for packet in stream.feed(data):
                if (packet[8] & 0x80 and packet[4] == request[5] and packet[5] == request[4] and
                        packet[6:8] == request[6:8] and packet[9:11] == request[9:11]):
                    payload = packet[11:-2]
                    if not payload:
                        raise ProbeStopped('malformed', 'Matching reply has no status byte.')
                    if payload[0] != 0:
                        raise ProbeStopped('rejected', 'Request rejected with status 0x%02x.' % payload[0])
                    if matched is not None and matched != packet:
                        raise ProbeStopped('malformed', 'Conflicting replies to the same request.')
                    matched = packet
                else:
                    report['unrelated_frames'] += 1
        report['responses'].append({'name': definition['name'], 'frame_hex': matched.hex()})
        if definition['name'] == 'identity':
            identity = matched[12:-2].rstrip(b'\0')
            if not identity:
                raise ProbeStopped('malformed', 'Successful identity reply contains no identity.')
            report['identity_hex'] = identity.hex()
            report['identity_text'] = identity.decode('ascii', errors='backslashreplace')


def run_probe(*, inventory=read_target, transport_factory=LibusbLink, clock=time.monotonic):
    report = {'schema_version': 1, 'started_utc': datetime.now(timezone.utc).isoformat(),
              'result': 'not_started', 'writes': [], 'responses': [], 'read_chunks': [],
              'read_calls': 0, 'received_bytes': 0, 'unrelated_frames': 0,
              'video_input_proven': False}
    link = None
    started = clock()
    try:
        report['device'] = target = inventory()
        deadline = started + 3.0
        timeout_ms(deadline, 500, clock)
        link = transport_factory(target)
        link.open()
        if inventory() != target:
            raise ProbeStopped('device_changed', 'Cached identity changed before claiming the interface.')
        timeout_ms(deadline, 500, clock)
        link.claim()
        exchange(link, report, deadline, clock)
        report['result'] = 'identified'
    except ProbeStopped as exc:
        report.update(result=exc.code, detail=str(exc))
    except KeyboardInterrupt:
        report.update(result='interrupted', detail='Operator interrupted; no further requests.')
    except Exception as exc:
        report.update(result='host_error', detail=type(exc).__name__ + ': ' + str(exc))
    finally:
        report['exchange_elapsed_ms'] = round((clock() - started) * 1000, 3)
        if link is not None:
            try:
                report['cleanup_errors'] = link.close()
            except Exception as exc:
                report['cleanup_errors'] = [type(exc).__name__ + ': ' + str(exc)]
            if report['cleanup_errors']:
                report['protocol_result'] = report['result']
                report['result'] = 'cleanup_error'
        try:
            report['post_device'] = inventory()
            report['cached_state_matches'] = report.get('device') == report['post_device']
        except Exception as exc:
            report['post_check_error'] = type(exc).__name__ + ': ' + str(exc)
            report['cached_state_matches'] = False
        report['total_elapsed_ms'] = round((clock() - started) * 1000, 3)
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--execute', action='store_true', help='send the approved exchange once, on Linux')
    parser.add_argument('--output', type=Path, help='new local JSON report path (never overwritten)')
    args = parser.parse_args(argv)
    if not args.execute:
        print(json.dumps(PLAN, indent=2))
        return 0
    if args.output is None:
        parser.error('--execute requires --output so the experiment has a local record')
    # Open exclusively before USB access. Existing evidence cannot be overwritten by a repeat run.
    with args.output.open('x', encoding='utf-8') as output:
        report = run_probe()
        json.dump(report, output, indent=2)
        output.write('\n')
    print(json.dumps({key: report.get(key) for key in
                      ('result', 'detail', 'exchange_elapsed_ms', 'cached_state_matches')}, indent=2))
    print('Local report: %s' % args.output)
    return 0 if report['result'] == 'identified' and report['cached_state_matches'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
