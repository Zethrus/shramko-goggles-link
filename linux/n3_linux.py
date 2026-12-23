#!/usr/bin/env python3
"""Local N3 video and hardware tests. Only --ping-test and --flight-test send ICMP to the N3.

Part of Shramko Goggles Link (AGPL-3.0-or-later).
"""
import argparse
import ipaddress
import json
import os
import re
import select
import signal
import socket
import statistics
import struct
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'orchestrator'), str(ROOT / 'eyepiece-pc')]
import capture_pipewire as capture  # noqa: E402
import device_profiles  # noqa: E402
import duml  # noqa: E402
from annexb import nal_types  # noqa: E402
from flvdemux import FlvDemuxer  # noqa: E402
import n3_firmware as firmware  # noqa: E402
import n3_video0 as video  # noqa: E402

FPS = video.DEFAULT_FPS
FRAMES = FPS * 6
ENDURANCE_FRAMES = FPS * 300
RECONNECT_SECONDS = 3  # GRACE_MS_DEFAULT in the pinned VIDEO0 receiver.
SIZE = (video.DEFAULT_WIDTH, video.DEFAULT_HEIGHT)


def storage_status(dev, mountinfo=Path('/proc/self/mountinfo')):
    """Match direct mounts by device number without reading the card or printing paths."""
    try:
        numbers = set()
        for disk in dev.glob(f'{dev.name}:*/host*/target*/*/block/*'):
            numbers.add((disk / 'dev').read_bytes().strip())
            numbers.update((p.parent / 'dev').read_bytes().strip() for p in disk.glob('*/partition'))
        if numbers:
            rows = mountinfo.read_bytes().splitlines()
            if not rows:
                return 'mount status unknown'
            modes = {row[5].split(b',')[0] for row in map(bytes.split, rows) if row[2] in numbers}
            if not modes:
                return 'no direct mount visible here'
            if b'rw' in modes:
                return 'mounted read/write'
            if modes == {b'ro'}:
                return 'mounted read-only'
    except (OSError, IndexError):
        pass
    return 'mount status unknown'


def inspect_adapter(usb=Path('/sys/bus/usb/devices'), nodes=Path('/dev/bus/usb')):
    """Inspect only kernel metadata for the single named N3 and its own network adapter."""
    devices = [p.parent for p in usb.glob('*/idVendor') if p.read_text().strip() == f'{duml.VID:04x}']
    if not devices:
        raise ValueError('No DJI device found. Check power and the USB data cable.')
    if len(devices) != 1:
        raise ValueError('Multiple DJI devices found. Connect only the N3 for this check.')
    dev = devices[0]
    product = (dev / 'product').read_text(errors='replace').strip() if (dev / 'product').exists() else ''
    if device_profiles.classify_usb(product, {})[0] != 'zv300':
        raise ValueError('The USB product name does not identify Goggles N3.')
    pid = (dev / 'idProduct').read_text().strip()
    speed = (dev / 'speed').read_text().strip()
    count = (dev / 'bNumInterfaces').read_text().strip()
    print(f'DJI Goggles N3 (zv300)  USB {duml.VID:04x}:{pid}  port {dev.name}  {speed} Mbit/s  {count} interfaces')
    print('USB and ping can work while charging. Check the DJI screen to confirm normal startup.')
    try:
        configurations = int((dev / 'bNumConfigurations').read_text())
        active = int((dev / 'bConfigurationValue').read_text())
    except (OSError, ValueError):
        print('USB configuration information unavailable')
    else:
        print(f'USB configurations  {configurations} advertised, active value {active}')
    if any(p.read_text().strip() == '08' for p in dev.glob(f'{dev.name}:*/bInterfaceClass')):
        print(f'USB storage interface present, {storage_status(dev)}. Album may be unavailable over USB. '
              'Unmount any mounted N3 storage before unplugging or powering off.')
    bus, number = (int((dev / key).read_text()) for key in ('busnum', 'devnum'))
    node = nodes / f'{bus:03d}' / f'{number:03d}'
    if node.exists():
        print('USB node permissions  read %s  write %s' %
              ('yes' if os.access(node, os.R_OK) else 'no', 'yes' if os.access(node, os.W_OK) else 'no'))
    else:
        print('USB node permissions unavailable')

    adapters = list(dev.glob(f'{dev.name}:*/net/*'))
    if len(adapters) != 1:
        raise ValueError(f'Expected one network adapter on this N3, found {len(adapters)}.')
    nic = adapters[0]
    driver = nic.parent.parent / 'driver'
    bound = driver.resolve().name if driver.exists() else 'unbound'
    try:
        carrier = {'0': 'down', '1': 'up'}.get((nic / 'carrier').read_text().strip(), 'unknown')
    except OSError:  # Linux can return EINVAL for a disabled interface.
        carrier = 'unknown'
    print(f'Adapter {nic.name}  driver {bound}  carrier {carrier}')
    try:
        result = subprocess.run(['ip', '-j', '-4', 'address', 'show', 'dev', nic.name],
                                capture_output=True, timeout=5, check=True)
    except (OSError, subprocess.SubprocessError) as exc:
        raise ValueError('Cannot read local IPv4 status. Check iproute2 and host permissions.') from exc
    try:
        rows = json.loads(result.stdout)
        if not isinstance(rows, list) or any(row['ifname'] != nic.name for row in rows):
            raise ValueError
        addresses = [ipaddress.IPv4Interface(f"{a['local']}/{a['prefixlen']}")
                     for row in rows for a in row['addr_info'] if a['family'] == 'inet']
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError('Unexpected IPv4 status from iproute2. Retry the check.') from exc
    if not nic.exists() or int((dev / 'devnum').read_text()) != number:
        raise ValueError('USB connection changed during inspection. Retry the check.')
    print('Host IPv4  ' + (', '.join(map(str, addresses)) or 'none'))
    if bound != 'rndis_host' or carrier != 'up':
        raise ValueError('The N3 RNDIS link is not confirmed up.')
    return nic, addresses, number, product, pid


def hardware(usb=Path('/sys/bus/usb/devices'), nodes=Path('/dev/bus/usb')):
    print('Read-only host check. Firmware and headset connectivity are untested.')
    _, addresses, *_ = inspect_adapter(usb, nodes)
    if not addresses or all(a.ip.is_link_local for a in addresses):
        print('No IPv4 beyond link-local on this adapter. Retry after automatic configuration finishes. '
              'If it still fails, use --network-test to try a temporary address with rollback '
              'before considering manual addressing.')
        return 1
    print('Existing IPv4 configuration detected. Temporary address and ping tests will skip this adapter.')
    return 0


def synthetic_input():
    return ['-f', 'lavfi', '-i', 'testsrc2=size=%dx%d:rate=%d,format=nv12' % (*SIZE, FPS)]


def command(portal=None, frames=FRAMES, *, recovery=False):
    if portal:
        source = portal.input_args()
        if portal.size != SIZE:
            target = '%d:%d' % SIZE
            source += ['-vf', f'scale={target}:force_original_aspect_ratio=decrease:force_divisible_by=2,'
                       f'pad={target}:(ow-iw)/2:(oh-ih)/2']
    else:
        # FFmpeg treats a zero burst as its default half-second head start.
        source = ['-re', '-readrate_initial_burst', '0.001', *synthetic_input()]
    # FLV gives the recovery sender each picture's length without waiting for the next AUD.
    output = ['-f', 'flv', '-flvflags', 'no_duration_filesize+no_sequence_end'] if recovery else ['-f', 'h264']
    return ['timeout', '-k', '2', str(max(20, frames // FPS + 15)), 'ffmpeg', '-v', 'error', '-nostdin', *source,
            *video.nvenc_output(), '-frames:v', str(frames), '-fps_mode', 'passthrough',
            '-an', '-flush_packets', '1', *output, 'pipe:1']


def read_frame(stream):
    header = stream.read(4)
    if not header:
        return None
    if len(header) != 4:
        raise ValueError('Truncated frame header')
    length, = struct.unpack('<I', header)
    if not 0 < length <= video.MAX_AU_BYTES:
        raise ValueError('Invalid N3 frame length')
    frame = stream.read(length)
    if len(frame) != length or not frame.startswith(video.AUD):
        raise ValueError('Truncated or malformed frame')
    return frame


def receive(stream, frames=FRAMES, arrivals=None, sink=None):
    data = bytearray()
    for i in range(frames):
        frame = read_frame(stream)
        if frame is None:
            raise ValueError('Expected %d frames, received %d' % (frames, i))
        if i == 0 and not video.analyze_au(frame)[1]:
            raise ValueError('First frame is not a keyframe')
        if arrivals is not None:
            arrivals.append(time.monotonic())
        if sink is None:
            data.extend(frame)
        else:
            sink(frame)
    if stream.read(1):
        raise ValueError('Unexpected bytes after last frame')
    return data


class DesktopFeed:
    """Track the NV12 boundary across encoder restarts on one PipeWire share."""

    def __init__(self, portal):
        width, height = portal.size
        if width % 4:
            raise capture.PortalError('Desktop recovery needs an NV12 width aligned to four pixels.')
        self.portal = portal
        self.size = width * height * 3 // 2
        self.offset = 0

    def start(self, frames):
        # FFmpeg may have exited partway through a frame. Never feed its tail to the next encoder.
        self.skip = (-self.offset) % self.size
        self.left = frames * self.size
        self.blocked = False
        self.inputs = []
        self.source_wait = 0.0

    def wait(self, sock, proc, deadline):
        """Pump raw pictures until feedback, encoded bytes or an encoder timeout."""
        source = self.portal.stdout
        while True:
            reads, writes = [sock, proc.stdout], []
            if not proc.stdin.closed:
                if self.blocked:
                    writes.append(proc.stdin)
                else:
                    reads.append(source)
            before = time.monotonic()
            timeout = deadline - before
            if timeout <= 0:
                return []
            ready, writable, _ = select.select(reads, writes, [], timeout)
            # FFmpeg output can wake select several times before the next raw frame arrives.
            if self.offset == 0 and source in reads:
                self.source_wait += time.monotonic() - before
            if sock in ready or proc.stdout in ready or not (ready or writable):
                return ready
            if self.skip:
                moved = len(os.read(source.fileno(), min(self.skip, 65536)))
                self.skip -= moved
            else:
                try:
                    moved = os.splice(source.fileno(), proc.stdin.fileno(), self.size - self.offset,
                                      flags=os.SPLICE_F_NONBLOCK)
                except BlockingIOError:
                    # Only one of the two pipes was ready. Wait for the other end.
                    self.blocked = not self.blocked
                    continue
                except BrokenPipeError:
                    proc.stdin.close()
                    continue
                self.blocked = False
                if self.offset == 0:
                    self.began = time.monotonic()
                if self.offset + moved == self.size:
                    self.inputs.append((self.began, time.monotonic(), self.source_wait))
                    self.source_wait = 0.0
                self.left -= moved
                if not self.left:
                    proc.stdin.close()
            if not moved:
                raise self.portal.ended() or capture.PortalError('The monitor share ended.')
            self.offset = (self.offset + moved) % self.size


@contextmanager
def recovery_encoder(frames, portal=None):
    # Isolate GNU timeout and its FFmpeg child so an interrupted test can reap both.
    cmd = command(portal, frames, recovery=True)
    with tempfile.TemporaryFile() as errors, subprocess.Popen(
            cmd, stdin=subprocess.PIPE if portal else subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=errors, start_new_session=True) as proc:
        try:
            yield proc
        finally:
            # Wake blocked rawvideo reads and encoded writes before waiting for FFmpeg.
            if proc.stdin:
                proc.stdin.close()
            proc.stdout.close()
            if proc.poll() is None:
                os.killpg(proc.pid, signal.SIGTERM)
                try:
                    proc.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    os.killpg(proc.pid, signal.SIGKILL)
            elif proc.returncode:
                errors.seek(max(0, errors.tell() - 1000))
                detail = errors.read().decode(errors='replace').strip()
                if detail:
                    print(detail, file=sys.stderr)


def link_timeout(deadline, stage='Receiver reconnect'):
    if deadline is None:
        return 2
    left = deadline - time.monotonic()
    if left <= 0:
        raise ValueError(f'{stage} deadline expired')
    return min(2, left)


def feedback(sock, deadline=None, *, stage='Receiver reconnect'):
    message = bytearray()
    while len(message) < 4:
        if deadline is not None:
            sock.settimeout(link_timeout(deadline, stage))
        part = sock.recv(4 - len(message))
        if not part:
            raise ConnectionError('receiver disconnected')
        message.extend(part)
    if deadline is not None:
        link_timeout(deadline, stage)
    return message


def run_offline_session(portal, frames, connect, *, network, receiver):
    """Run one local capture against supplied network and receiver simulations."""
    with ExitStack() as cleanup:
        try:
            portal.start()
            # The size header precedes the pixels. Discard exactly one complete NV12 frame.
            left = DesktopFeed(portal).size
            deadline = time.monotonic() + 3
            while left:
                timeout = deadline - time.monotonic()
                if timeout <= 0 or not select.select([portal.stdout], [], [], timeout)[0]:
                    raise capture.PortalError('Timed out waiting for the first complete picture.')
                chunk = os.read(portal.stdout.fileno(), min(left, 65536))
                if not chunk:
                    raise capture.PortalError('Capture ended before the first complete picture.')
                left -= len(chunk)

            link = cleanup.enter_context(network())
            if link is None:
                raise ValueError('No simulated network available')
            _, configured, maintain = link

            def check_ready():
                if not configured() or portal.proc.poll() is not None:
                    raise ValueError('Capture or simulated network unavailable at receiver startup')

            def stream():
                check_ready()
                return send_recovering(connect, frames, portal, check_session=maintain)

            # The receiver finishes its display check before the network context rolls back.
            check_ready()
            return receiver(stream)
        finally:
            portal.stop()


def recovery_packet(au, *, first):
    """A fresh decoder must be able to start at any IDR without prior headers."""
    packet = video.frame_au(au)
    types = nal_types(au)
    slices = {t for t in types if 1 <= t <= 5}
    if not slices or (first and 5 not in slices):
        raise ValueError('Expected an initial H.264 IDR and a slice in every picture')
    if 5 in slices and (slices != {5} or 7 not in types or 8 not in types
                        or not types.index(7) < types.index(8) < types.index(5)):
        raise ValueError('Expected H.264 SPS and PPS followed by IDR slices')
    return packet


def send_recovering(connect, frames, portal=None, profile=None, *, endurance=False, check_session=None):
    """Send a bounded stream. Only the local test supplies a connection."""
    feed = DesktopFeed(portal) if portal else None
    sock = None
    sent = 0
    reconnect_by = None

    def forward(sock, proc):
        nonlocal sent
        demux = FlvDemuxer()
        first = True
        picture_by = time.monotonic() + 3
        pending = None
        base = sent
        if feed:
            feed.start(frames - sent)
        while sent < frames:
            if feed:
                ready = feed.wait(sock, proc, picture_by)
            else:
                ready = select.select([sock, proc.stdout], [], [], max(0, picture_by - time.monotonic()))[0]
            if not ready:
                return 'encoder stalled'
            if sock in ready:
                message = feedback(sock, picture_by, stage='Keyframe request')
                sock.settimeout(2)
                if message[:3] != b'N3I' or message[3] not in (1, 2, 3, 4):
                    raise ValueError('Invalid N3 keyframe request')
                # Queued requests all precede the pending IDR. Don't restart its encoder again.
                if first and not endurance:
                    continue
                return f'keyframe request {message[3]}'
            chunk = os.read(proc.stdout.fileno(), 65536)
            read_at = time.monotonic()
            if read_at >= picture_by:
                return 'encoder stalled'
            if not chunk:
                # Discard any incomplete tag with this encoder instance.
                try:
                    proc.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    return 'encoder hung after closing its output'
                if proc.returncode:
                    return f'encoder exited with code {proc.returncode}'
                return 'encoder ended early'
            for au, _ in demux.feed(chunk):
                packet = recovery_packet(au, first=first)
                if check_session is not None:
                    check_session()
                sending = time.monotonic()
                sock.sendall(packet)
                picture_by = time.monotonic() + 3
                if profile is not None:
                    # No B-frames or rate conversion. Input order matches output within this encoder run.
                    if feed is None or sent - base >= len(feed.inputs):
                        raise ValueError('Missing input timing for encoded frame')
                    start, end, wait = feed.inputs[sent - base]
                    profile.record(first, start, end, pending or read_at, sending, wait)
                pending = None
                first = False
                sent += 1
                if sent == frames:
                    if proc.wait(timeout=2):
                        raise ValueError('Encoder failed after the final frame')
                    return
            # Count the first read of a split tag, including time spent waiting for its tail.
            if not demux.buf:
                pending = None
            elif pending is None and demux.header_done:
                pending = read_at

    try:
        for attempt in range(4):
            try:
                if sock is None:
                    sock = connect(link_timeout(reconnect_by))
                    if sock.getpeername()[0] != '127.0.0.1':
                        raise ValueError('Recovery tests require localhost')
                    sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                    if feedback(sock, reconnect_by or time.monotonic() + 2) != b'N3H\x01':
                        raise ValueError('Unsupported N3 receiver greeting')
                    reconnect_by = None
                    sock.settimeout(2)
                with recovery_encoder(frames - sent, portal) as proc:
                    try:
                        reason = forward(sock, proc)
                    except (ConnectionError, TimeoutError):
                        # Encoder shutdown also consumes the receiver's grace period.
                        reconnect_by = time.monotonic() + RECONNECT_SECONDS
                        raise
                if sent == frames:
                    return sent
            except (ConnectionError, TimeoutError) as exc:
                if sock is not None:
                    sock.close()
                    sock = None
                reason = str(exc)
            if endurance:
                raise ValueError(f'Endurance interrupted after {sent} frames ({reason})')
            if attempt == 3:
                raise ValueError(f'Recovery limit reached after {sent} frames ({reason})')
            print(f'Restarting at frame {sent + 1} after {reason}', flush=True)
            if sock is None:
                time.sleep(min(0.1, link_timeout(reconnect_by)))
    finally:
        if sock is not None:
            sock.close()


class RecoveryProfile:
    """Host observations on a single monotonic clock. No frame data is retained here."""

    def __init__(self):
        self.restarts = set()
        self.inputs = []
        self.source_waits = []
        self.handoff = []
        self.encode = []
        self.framing = []
        self.sends = []
        self.arrivals = []

    def record(self, first, start, end, encoded, sending, wait):
        if first:
            self.restarts.add(len(self.inputs))
        self.inputs.append(start)
        self.source_waits.append(wait)
        self.handoff.append(end - start)
        self.encode.append(encoded - end)
        self.framing.append(sending - encoded)
        self.sends.append(sending)

    def report(self, capture_gaps=()):
        if len(self.arrivals) != len(self.inputs) or len(self.arrivals) < 2:
            raise ValueError('Incomplete desktop timing samples')
        elapsed = self.arrivals[-1] - self.arrivals[0]
        if elapsed <= 0:
            raise ValueError('Invalid desktop timing interval')
        print('First to last received frame  %.3f s  %.2f fps' %
              (elapsed, (len(self.arrivals) - 1) / elapsed))
        print('Frame timings within each run (ms)     median      p95      max')

        def line(label, values, rate=False):
            if not values:
                return
            ms = [v * 1000 for v in values]
            extra = ''
            if rate and sum(ms) > 0:
                extra = '  %.2f fps  over 50 ms %d' % (1000 / statistics.mean(ms), sum(v > 50 for v in ms))
            print('%-36s %7.2f %8.2f %8.2f%s' %
                  (label, statistics.median(ms), statistics.quantiles(ms, n=100, method='inclusive')[94]
                   if len(ms) > 1 else ms[0], max(ms), extra))

        for label, times in [('PipeWire input gaps', self.inputs), ('Receiver gaps', self.arrivals)]:
            gaps = [times[i] - times[i - 1] for i in range(1, len(times)) if i not in self.restarts]
            line(label, gaps, rate=True)
        line('Raw frame transfer to FFmpeg', self.handoff)
        line('FFmpeg input complete to FLV tag', self.encode)
        line('First tag read to packet send', self.framing)
        line('FFmpeg input complete to send', [a + b for a, b in zip(self.encode, self.framing)])
        line('Packet send to localhost read', [b - a for a, b in zip(self.sends, self.arrivals)])
        self.report_gaps(capture_gaps)

    def report_gaps(self, capture_gaps=()):
        """Compare consecutive frames at each checkpoint within one encoder run."""
        rows = []
        previous = None
        base = 0
        for i, start in enumerate(self.inputs):
            end = start + self.handoff[i]
            current = (start, end, end + self.encode[i], self.sends[i], self.arrivals[i])
            if previous is None or i in self.restarts:
                base = i
            else:
                gaps = [(a - b) * 1000 for a, b in zip(current, previous)]
                if max(gaps) > 50:
                    rows.append((i + 1, i + 1 - base, self.source_waits[i] * 1000, *gaps))
            previous = current
        if not rows:
            return
        # Keep the largest receiver gaps visible even when capture stalls repeatedly.
        shown = sorted(rows, key=lambda row: row[-1], reverse=True)[:20]
        shown.sort()
        print(f'Gaps over 50 ms at any stage ({len(shown)} of {len(rows)} frames, excluding restarts)')
        print(' Frame  In run  Wait ms    Start   Filled      Tag     Send  Receive')
        for row in shown:
            print('%6d %7d %8.2f %8.2f %8.2f %8.2f %8.2f %8.2f' % row)
        waits = [row[0] for row in shown if row[2] > 50]
        if waits:
            print('Capture gaps over 50 ms ending during input waits (ms, - means none recorded)')
            print(' Frame   Source  Before rate  After rate')
            for frame in waits:
                longest = self.capture_gaps_for(frame - 1, capture_gaps)
                values = [f'{longest[s]:.2f}' if s in longest else '-' for s in ('source', 'before', 'after')]
                print('%6d %8s %12s %11s' % (frame, *values))

    def capture_gaps_for(self, i, capture_gaps):
        # Map by monotonic time. Rate conversion and encoder restarts change frame numbers.
        since = self.inputs[i - 1] + self.handoff[i - 1]
        longest = {}
        for stage, start, end in capture_gaps:
            if since < end <= self.inputs[i]:
                longest[stage] = max(longest.get(stage, 0), (end - start) * 1000)
        return longest


def recovery_stream(portal, frames, *, endurance=False, check_session=None, interruptions=None):
    """Run one uninterrupted stream or exercise early IDR and reconnect on localhost."""
    request_at, disconnect_at = interruptions or ((FPS * 5, frames // 2) if portal else (12, 13))
    next_idr = ((request_at - 1) // video.DEFAULT_GOP + 1) * video.DEFAULT_GOP + 1
    disconnected = None
    profile = RecoveryProfile() if portal or endurance else None

    def receiver(sock, interrupt):
        nonlocal disconnected
        data = bytearray()
        count = 0
        with sock, sock.makefile('rb') as stream:
            sock.settimeout(8)
            sock.sendall(b'N3H\x01')
            if endurance:
                return verify_live(stream, frames, profile.arrivals)
            requested = None
            while (au := read_frame(stream)) is not None:
                if profile is not None:
                    profile.arrivals.append(time.monotonic())
                key = video.analyze_au(au)[1]
                if not count and not key:
                    raise ValueError('Missing keyframe on connection')
                if not count and disconnected is not None:
                    print('First IDR after reconnect in %.1f ms' % ((time.monotonic() - disconnected) * 1000),
                          flush=True)
                count += 1
                data.extend(au)
                if interrupt and count == request_at:
                    requested = time.monotonic()
                    sock.sendall(b'N3I\x03')
                elif requested is not None and key:
                    if count >= next_idr:
                        raise ValueError('Only a scheduled keyframe arrived')
                    print('Recovery IDR at frame %d after %.1f ms' % (count, (time.monotonic() - requested) * 1000),
                          flush=True)
                    requested = None
                if interrupt and count >= disconnect_at and requested is None:
                    disconnected = time.monotonic()
                    break
            else:
                if interrupt:
                    raise ValueError('No recovery keyframe')
        return data, count

    sessions = []
    with socket.socket() as listener, ThreadPoolExecutor(2) as pool:
        listener.bind(('127.0.0.1', 0))
        listener.listen(1)
        listener.settimeout(3)

        def connect(timeout):
            sender = socket.create_connection(listener.getsockname(), timeout=timeout)
            try:
                peer, address = listener.accept()
                if address != sender.getsockname():
                    peer.close()
                    raise ValueError('Unexpected local connection')
                sessions.append(pool.submit(receiver, peer, not sessions))
                return sender
            except BaseException:
                sender.close()
                raise

        sent = send_recovering(connect, frames, portal, profile if portal else None,
                               endurance=endurance, check_session=check_session)
    if endurance:
        sessions[0].result()
        return profile
    return sent, [session.result() for session in sessions], profile


def check_recovery(sent, sessions, profile=None, capture_gaps=()):
    started = time.monotonic()
    received = 0
    for data, count in sessions:
        if not count:
            raise ValueError('Empty recovery stream')
        decode(data, count)
        received += count
    if len(sessions) != 2:
        raise ValueError('Expected exactly one reconnect')
    if sent != received:
        raise ValueError(f'Decoded {received} of {sent} sent frames across reconnect')
    if profile is not None:
        print('Offline FFprobe decode and verification  %.3f s' % (time.monotonic() - started))
        profile.report(capture_gaps)
    print(f'PASS  Early IDR and reconnect. Decoded {received} of {sent} sent frames on localhost.')


def probe_command(codec, *, live=False):
    # The live stream starts with an IDR and headers. Long format probing blocks the receiver.
    options = ['-probesize', '32', '-analyzeduration', '1'] if live else []
    return ['ffprobe', '-v', 'error', *options, '-f', codec, '-count_frames', '-show_entries',
            'stream=codec_name,width,height,has_b_frames,nb_read_frames', '-of', 'json', 'pipe:0']


def check_decode(output, frames, codec, **extra):
    streams = json.loads(output).get('streams')
    if streams != [dict(codec_name=codec, width=SIZE[0], height=SIZE[1], has_b_frames=0,
                        nb_read_frames=str(frames), **extra)]:
        raise ValueError('Unexpected decoded video: %s' % streams)


def decode(data, frames=FRAMES, codec='h264'):
    result = subprocess.run(probe_command(codec), input=data, capture_output=True, timeout=20, check=True)
    if result.stderr:
        raise ValueError(result.stderr.decode(errors='replace')[:300])
    check_decode(result.stdout, frames, codec)


def verify_live(stream, frames, arrivals):
    """Feed one picture at a time to FFprobe without accumulating video or writing a recording."""
    with subprocess.Popen(probe_command('h264', live=True), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE) as probe:
        slowest = (0, 0)

        def write(frame):
            nonlocal slowest
            remaining = memoryview(frame)
            start = time.monotonic()
            deadline = start + 2
            while remaining:
                timeout = deadline - time.monotonic()
                if timeout <= 0 or not select.select([], [probe.stdin], [], timeout)[1]:
                    raise ValueError('Live FFprobe stopped accepting frames')
                remaining = remaining[os.write(probe.stdin.fileno(), remaining):]
            count = len(arrivals)
            slowest = max(slowest, (time.monotonic() - start, count))
            if count % (60 * FPS) == 0:
                print(f'Endurance  {count}/{frames} frames received in {arrivals[-1] - arrivals[0]:.1f} s', flush=True)

        try:
            os.set_blocking(probe.stdin.fileno(), False)
            receive(stream, frames, arrivals, write)
            output, errors = probe.communicate(timeout=10)
            if probe.returncode or errors:
                raise ValueError('Live FFprobe failed ' + errors.decode(errors='replace')[:300])
            check_decode(output, frames, 'h264')
            print('Longest write to live FFprobe  %.2f ms after receiving frame %d' % (slowest[0] * 1000, slowest[1]))
        finally:
            if probe.poll() is None:
                probe.kill()


def check_h264_restart(data):
    units = video.split_aus(bytearray(data), flush=True)
    if len(units) != FRAMES or sum(map(len, units)) != len(data):
        raise ValueError('Unexpected H.264 frame boundaries')
    for unit in units:
        video.frame_au(unit)
    keys = [i for i, unit in enumerate(units) if video.analyze_au(unit)[1]]
    if len(keys) < 2 or keys[0] != 0:
        raise ValueError('Missing initial or subsequent H.264 keyframe')
    # Isolate each group so the decoder cannot read headers from a later keyframe.
    for start, end in zip(keys, keys[1:] + [FRAMES], strict=True):
        decode(b''.join(units[start:end]), end - start)
    print(f'H.264 restart OK at zero-based frames {keys}. Largest frame {max(map(len, units))} bytes.')


def codec_trial_command(codec):
    options = video.nvenc_output()
    options[options.index('-c:v') + 1] = codec + '_nvenc'
    return ['ffmpeg', '-v', 'error', '-nostdin', *synthetic_input(), *options,
            '-frames:v', str(FRAMES), '-an', '-f', codec, 'pipe:1']


def album_clip(*, desktop=False, recovery=False):
    """Stage one verified MP4 in the checkout. Never select or mount removable storage."""
    work = ROOT / 'work'
    folder_name, filename = ('n3-album', 'DJI_0001.MP4')
    if desktop:
        folder_name, filename = 'n3-desktop-clip', 'DJI_0002.MP4'
    elif recovery:
        folder_name, filename = 'n3-recovery-clip', 'DJI_0003.MP4'
    target = work / folder_name
    if work.is_symlink() or os.path.lexists(target):
        raise ValueError(f'Need a local work directory and an unused work/{target.name} path.')
    if desktop:
        print('Recording six seconds of the selected monitor, including notifications, to a local MP4.', flush=True)
        with share_monitor() as portal:
            data = loopback(portal, FRAMES)
    elif recovery:
        # Space out the two encoder restarts so both are visible in Album.
        sent, sessions, _ = recovery_stream(None, FRAMES, interruptions=(FRAMES // 4, FRAMES // 2))
        check_recovery(sent, sessions)
        data = b''.join(video for video, _ in sessions)
    else:
        data = subprocess.run(codec_trial_command('h264'), stdout=subprocess.PIPE, check=True, timeout=30).stdout
    check_h264_restart(data)
    work.mkdir(exist_ok=True)
    relative = Path('DCIM/100MEDIA') / filename
    with tempfile.TemporaryDirectory(dir=work) as folder:
        stage = Path(folder) / target.name
        stage.mkdir(mode=0o700)
        clip = stage / relative
        clip.parent.mkdir(parents=True)
        subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-xerror', '-n', '-r', str(FPS),
                        '-f', 'h264', '-i', 'pipe:0', '-c:v', 'copy', '-movflags', '+faststart', str(clip)],
                       input=data, check=True, timeout=30)
        fields = 'codec_name,width,height,has_b_frames,nb_read_frames,avg_frame_rate,codec_tag_string,pix_fmt'
        probe = subprocess.run(['ffprobe', '-v', 'error', '-count_frames', '-show_entries', 'stream=' + fields,
                                '-of', 'json', str(clip)], capture_output=True, check=True, timeout=20)
        if probe.stderr:
            raise ValueError(probe.stderr.decode(errors='replace')[:300])
        check_decode(probe.stdout, FRAMES, 'h264', avg_frame_rate=f'{FPS}/1', codec_tag_string='avc1',
                     pix_fmt='yuv420p')
        stage.rename(target)
    print(f'PC decoded {FRAMES} frames at 1080p{FPS}. Verify this clip in Album separately.\n{target / relative}')


def compare_codecs():
    """Run unpaced NVENC trials in memory, independent of N3 framing and transport."""
    print(f'PC only, {FRAMES} generated frames per trial at 1080p{FPS}, target {video.DEFAULT_BITRATE}.')
    results = {'h264': [], 'hevc': []}
    for trial in range(3):
        for codec in (reversed(results) if trial % 2 else results):
            cmd = codec_trial_command(codec)
            start = time.monotonic()
            data = subprocess.run(cmd, stdout=subprocess.PIPE, check=True, timeout=30).stdout
            elapsed = time.monotonic() - start
            decode(data, FRAMES, codec)
            rate = FRAMES / elapsed
            results[codec].append(rate)
            mbit = len(data) * 8 * FPS / FRAMES / 1e6
            print(f'{codec} trial {trial + 1}  {rate:.1f} fps  {mbit:.2f} Mbit/s  decode OK')
            if trial == 0 and codec == 'h264':
                check_h264_restart(data)
    for codec, rates in results.items():
        print(f'{codec} median throughput including startup and pattern generation  {statistics.median(rates):.1f} fps')


def report_timing(arrivals, size):
    gaps = [(b - a) * 1000 for a, b in zip(arrivals, arrivals[1:])]
    # The sender releases the final access unit only when FFmpeg closes stdout.
    final = gaps.pop()
    worst = max(gaps)
    print('Frame gaps (ms)  median %.2f  p95 %.2f  max %.2f before frame %d  over 50 ms %d' %
          (statistics.median(gaps), statistics.quantiles(gaps, n=100, method='inclusive')[94],
           worst, gaps.index(worst) + 2, sum(g > 50 for g in gaps)))
    print('Final frame gap at encoder shutdown %.2f ms' % final)
    print('Video payload %.2f Mbit/s' % (size * 8e-6 / (arrivals[-1] - arrivals[0])))


def report_gpu(output):
    samples = []
    for line in output.splitlines():
        try:
            gpu, encoder = map(float, line.split(','))
        except ValueError:
            continue
        samples.append((gpu, encoder))
    if not samples:
        print('GPU counters unavailable')
        return
    gpu, encoder = zip(*samples)
    print('GPU 0 (%d samples)  average %.1f%%  peak %.1f%%  NVENC average %.1f%%  peak %.1f%%' %
          (len(samples), statistics.mean(gpu), max(gpu), statistics.mean(encoder), max(encoder)))


def loopback(portal=None, frames=FRAMES):
    cmd = command(portal, frames)
    arrivals = []
    with socket.socket() as listener:
        listener.bind(('127.0.0.1', 0))
        listener.listen(1)
        listener.settimeout(5)
        with socket.create_connection(listener.getsockname(), timeout=5) as sender:
            receiver, peer = listener.accept()
            with receiver, receiver.makefile('rb') as stream, ThreadPoolExecutor(1) as pool:
                if peer != sender.getsockname():
                    raise ValueError('Unexpected local connection')
                receiver.settimeout(25)
                future = pool.submit(receive, stream, frames, arrivals)
                monitor = None
                if frames > FRAMES:
                    try:
                        monitor = subprocess.Popen(
                            ['nvidia-smi', '-i', '0', '--query-gpu=utilization.gpu,utilization.encoder',
                             '--format=csv,noheader,nounits', '-l', '1'],
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
                    except OSError:
                        print('GPU counters unavailable')
                start = time.monotonic()
                try:
                    sent = video.send_video(cmd, sender, stdin=portal.stdout if portal else None)
                    data = future.result()
                    elapsed = time.monotonic() - start
                finally:
                    if monitor:
                        monitor.terminate()
                        report_gpu(monitor.communicate()[0])
    if sent != frames:
        raise ValueError('Sender stopped after %d frames' % sent)
    print('Received %d frames over localhost in %.2f s (%.1f fps including startup)' %
          (sent, elapsed, sent / elapsed))
    report_timing(arrivals, len(data))
    return data


def compatibility(version):
    print('Linux N3 video is limited to localhost on every firmware.')
    if not version:
        print('Firmware unknown. Use --n3-firmware with the version from Settings > About.')
        return
    print(f'Owner-reported firmware {version}  |  Community result  {firmware.verdict(version)}')
    if firmware.note(version):
        print(firmware.note(version))
    if not firmware.is_allowed(version):
        print('The main launcher blocks experimental video on this firmware.')


def report(version):
    print('Goggles Link N3  |  Omarchy host report')
    compatibility(version)
    print('\nPC video dependencies', flush=True)
    pc = main(['--check'])
    print('\nUSB and host network', flush=True)
    adapter = main(['--hardware'])
    print('\nPC video dependencies  ' + ('FAILED' if pc else 'PASS'))
    print('USB and host IPv4      ' + ('INCOMPLETE' if adapter else 'PASS'))
    print('These checks do not verify headset connectivity or display.')
    return int(bool(pc or adapter))


def menu(version):
    report_args = ['--report', '--n3-firmware', version] if version else ['--report']
    actions = {
        '1': ('Compatibility report (read-only)', report_args),
        '2': ('Check Wayland, FFmpeg and NVIDIA encoding', ['--check']),
        '3': ('Inspect N3 USB and host IPv4 (read-only)', ['--hardware']),
        '4': ('Test generated video locally (6 s)', ['--selftest']),
        '5': ('Share simulator monitor locally (6 s)', ['--desktop']),
        '6': ('Benchmark simulator monitor locally (30 s)', ['--desktop', '--benchmark']),
        '7': ('Compare H.264 and H.265 on generated video', ['--compare-codecs']),
        '8': ('Test temporary N3 host IPv4 and roll back', ['--network-test']),
        '9': ('Test temporary IPv4, ping the N3 and roll back', ['--ping-test']),
        '10': ('Test automatic video recovery locally', ['--recovery-test']),
        '11': ('Test recovery with a shared simulator monitor locally (30 s)', ['--desktop-recovery']),
        '12': ('Test uninterrupted simulator capture locally (5 min)', ['--desktop-endurance']),
    }
    print('Goggles Link N3  |  Omarchy')
    compatibility(version)
    try:
        while True:
            print('\nGoggles Link N3  |  No video sent to goggles')
            for key, (label, _) in actions.items():
                print(f'  {key}  {label}')
            choice = input('  Q  Quit\nChoose an action > ').strip().lower()
            if choice == 'q':
                return 0
            if choice not in actions:
                continue
            label, options = actions[choice]
            network = options[0] in ('--network-test', '--ping-test')
            if network:
                print('Only use this after automatic addressing fails. NetworkManager may temporarily '
                      'assign 192.168.60.1/24 on the N3 adapter and then restore the connection.')
                if '--ping-test' in options:
                    print(f'This sends three ICMP echo requests to {video.RX_HOST} over the N3 adapter.')
                if input('Type TEST to continue or press Enter to cancel > ').strip() != 'TEST':
                    continue
            if options[0] in ('--desktop', '--desktop-recovery', '--desktop-endurance'):
                print('Load Liftoff or Uncrashed first. Everything on the chosen monitor, including '
                      'notifications, is captured in memory.')
            print(f'\n{label}', flush=True)
            try:
                if main(options):
                    print('Check incomplete. See details above.')
            except KeyboardInterrupt:
                print('\nInterrupted.')
                if network:
                    print('Check the N3 adapter in NetworkManager if restoration was not confirmed.')
    except (EOFError, KeyboardInterrupt):
        print()
        return 0


@contextmanager
def share_monitor(sample_frames=None):
    with tempfile.TemporaryDirectory() as folder:
        portal = capture.PortalCapture(FPS, Path(folder) / 'token', wait_s=65)
        if sample_frames:
            portal.cmd.extend(['--rate-sample', str(sample_frames)])
        try:
            print('Choose a monitor to share for the local test.', flush=True)
            started = time.monotonic()
            width, height = portal.start()
            print('First frame at %dx%d after %.2f s including monitor selection' %
                  (width, height, time.monotonic() - started), flush=True)
            yield portal
        finally:
            portal.stop()


def report_rate(portal):
    if portal.rate_counts is not None:
        print('GStreamer videorate  %d in  %d out  %d repeated  %d dropped' % portal.rate_counts)
        _, outputs, repeats, _ = portal.rate_counts
        if repeats * 2 >= outputs:
            print('WARNING  At least half the output frames were repeats. Check the capture source.')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0], allow_abbrev=False)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--menu', action='store_true', help='open the Omarchy N3 terminal menu')
    mode.add_argument('--report', action='store_true', help='check PC video, USB, IPv4 and firmware compatibility')
    mode.add_argument('--hardware', action='store_true', help='inspect local N3 USB and network status without opening the device')
    mode.add_argument('--network-test', action='store_const', dest='network', const='--network-test',
                      help='temporarily configure missing N3 host IPv4, verify and roll back with NetworkManager')
    mode.add_argument('--network-endurance', action='store_const', dest='network', const='--network-endurance',
                      help='test temporary N3 IPv4 for five minutes with generated video on localhost, then roll back')
    mode.add_argument('--flight-test', action='store_const', dest='network', const='--flight-test',
                      help='share a monitor locally for five minutes and ping the N3 via temporary IPv4, then roll back')
    mode.add_argument('--ping-test', action='store_const', dest='network', const='--ping-test',
                      help='temporarily configure missing N3 host IPv4, ping the N3 three times and roll back')
    mode.add_argument('--check', action='store_true', help='check Wayland and NVIDIA encoding without capture')
    mode.add_argument('--selftest', action='store_true', help='send a synthetic pattern to a local receiver')
    mode.add_argument('--recovery-test', action='store_true', help='test a keyframe request and reconnect on localhost')
    mode.add_argument('--compare-codecs', action='store_true', help='compare H.264 and H.265 on synthetic input only')
    mode.add_argument('--album-clip', action='store_true', help='create a synthetic H.264 MP4 under work/n3-album on the PC')
    mode.add_argument('--recovery-clip', action='store_true',
                      help='save a synthetic localhost keyframe request and reconnect as an Album MP4 on the PC')
    mode.add_argument('--desktop-clip', action='store_true',
                      help='record six seconds of a selected monitor to an MP4 under work/n3-desktop-clip')
    mode.add_argument('--desktop', action='store_true', help='share a monitor locally for a six-second test')
    mode.add_argument('--desktop-recovery', action='store_true', help='test recovery on one local monitor share (30 s)')
    mode.add_argument('--desktop-endurance', action='store_true', help='verify 5 minutes of uninterrupted local capture')
    parser.add_argument('--benchmark', action='store_true', help='extend --desktop or --selftest to 30 s and sample GPU 0')
    parser.add_argument('--n3-firmware', help='owner-reported version for --menu or --report, e.g. 01.00.0600')
    args = parser.parse_args(argv)
    if args.n3_firmware is not None and (not (args.menu or args.report)
                                        or not re.fullmatch(r'01\.00\.[0-9]{4}', args.n3_firmware)):
        parser.error('--n3-firmware needs --menu or --report and a version like 01.00.0600')
    if args.benchmark and not (args.selftest or args.desktop):
        parser.error('--benchmark needs --desktop or --selftest')
    profiled = args.desktop_recovery or args.desktop_endurance
    frames = FPS * 30 if args.benchmark or args.desktop_recovery else FRAMES
    if args.desktop_endurance:
        frames = ENDURANCE_FRAMES
    try:
        if args.menu:
            return menu(args.n3_firmware)
        if args.report:
            return report(args.n3_firmware)
        if args.compare_codecs:
            compare_codecs()
            return 0
        if args.album_clip or args.desktop_clip or args.recovery_clip:
            album_clip(desktop=args.desktop_clip, recovery=args.recovery_clip)
            return 0
        if args.recovery_test:
            check_recovery(*recovery_stream(None, frames))
            return 0
        if args.hardware:
            return hardware()
        if args.network:
            # NetworkManager's D-Bus bindings live in the system Python, like the PipeWire helper.
            return subprocess.run([capture.system_python(), '-I', str(ROOT / 'linux' / 'n3_network.py'),
                                   args.network]).returncode
        if args.check:
            subprocess.run([capture.system_python(), '-I', str(capture.HELPER), '--check'],
                           check=True, timeout=capture.CHECK_TIMEOUT_S)
            subprocess.run(['ffprobe', '-v', 'error', '-version'], stdout=subprocess.DEVNULL, check=True, timeout=10)
            subprocess.run(command(frames=1), stdout=subprocess.DEVNULL, check=True)
            print('PASS  Wayland dependencies, FFprobe and NVENC')
            return 0
        if args.desktop or profiled:
            with share_monitor(frames if profiled else None) as portal:
                if profiled:
                    started = time.monotonic()
                    result = recovery_stream(portal, frames, endurance=args.desktop_endurance)
                    streamed = time.monotonic()
                else:
                    data = loopback(portal, frames)
            if profiled:
                print('Live test including setup  %.3f s  |  Share cleanup  %.3f s' %
                      (streamed - started, time.monotonic() - streamed))
                report_rate(portal)
                if args.desktop_endurance:
                    result.report(portal.capture_gaps)
                    print(f'PASS  Decoded {frames} 1080p frames on one localhost connection with no encoder restarts.')
                    return 0
                check_recovery(*result, capture_gaps=portal.capture_gaps)
                print('Desktop test finished in %.2f s after sharing, including recovery and verification.' %
                      (time.monotonic() - started))
                return 0
        else:
            data = loopback(None, frames)
        decode(data, frames)
        print('PASS  %d decoded 1080p H.264 frames, no B-frames. Local test only.' % frames)
        return 0
    except (OSError, subprocess.SubprocessError, ValueError, capture.PortalError) as error:
        print('FAIL  %s' % error, file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
