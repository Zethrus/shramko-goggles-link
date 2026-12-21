#!/usr/bin/env python3
"""Local N3 video tests for Linux/NVIDIA. No USB, device commands or remote destinations.

Part of Shramko Goggles Link (AGPL-3.0-or-later).
"""
import argparse
import json
import socket
import statistics
import struct
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'orchestrator'), str(ROOT / 'eyepiece-pc')]
import capture_pipewire as capture  # noqa: E402
import n3_video0 as video  # noqa: E402

FPS = video.DEFAULT_FPS
FRAMES = FPS * 6
SIZE = (video.DEFAULT_WIDTH, video.DEFAULT_HEIGHT)


def command(portal=None, frames=FRAMES):
    size = '%dx%d' % SIZE
    if portal:
        source = portal.input_args()
        if portal.size != SIZE:
            target = '%d:%d' % SIZE
            source += ['-vf', f'scale={target}:force_original_aspect_ratio=decrease:force_divisible_by=2,'
                       f'pad={target}:(ow-iw)/2:(oh-ih)/2']
    else:
        # FFmpeg treats a zero burst as its default half-second head start.
        source = ['-re', '-readrate_initial_burst', '0.001', '-f', 'lavfi', '-i',
                  'testsrc2=size=%s:rate=%d,format=nv12' % (size, FPS)]
    return ['timeout', '-k', '2', str(max(20, frames // FPS + 15)), 'ffmpeg', '-v', 'error', '-nostdin', *source,
            *video.nvenc_output(), '-frames:v', str(frames), '-fps_mode', 'passthrough',
            '-an', '-flush_packets', '1', '-f', 'h264', 'pipe:1']


def receive(stream, frames=FRAMES, arrivals=None):
    data = bytearray()
    for i in range(frames):
        header = stream.read(4)
        if len(header) != 4:
            raise ValueError('Expected %d frames, received %d' % (frames, i))
        length, = struct.unpack('<I', header)
        if not 0 < length <= video.MAX_PENDING_BUF_BYTES:
            raise ValueError('Invalid N3 frame length')
        frame = stream.read(length)
        if len(frame) != length or not frame.startswith(video.AUD):
            raise ValueError('Truncated or malformed frame %d' % (i + 1))
        if i == 0 and not video.analyze_au(frame)[1]:
            raise ValueError('First frame is not a keyframe')
        if arrivals is not None:
            arrivals.append(time.monotonic())
        data.extend(frame)
    if stream.read(1):
        raise ValueError('Unexpected bytes after last frame')
    return data


def decode(data, frames=FRAMES):
    result = subprocess.run(['ffprobe', '-v', 'error', '-f', 'h264', '-count_frames', '-show_entries',
                             'stream=codec_name,width,height,has_b_frames,nb_read_frames', '-of', 'json', 'pipe:0'],
                            input=data, capture_output=True, timeout=20, check=True)
    if result.stderr:
        raise ValueError(result.stderr.decode(errors='replace')[:300])
    streams = json.loads(result.stdout).get('streams')
    if streams != [dict(codec_name='h264', width=SIZE[0], height=SIZE[1], has_b_frames=0,
                        nb_read_frames=str(frames))]:
        raise ValueError('Unexpected decoded video: %s' % streams)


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


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0], allow_abbrev=False)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--check', action='store_true', help='check Wayland and NVIDIA encoding without capture')
    mode.add_argument('--selftest', action='store_true', help='send a synthetic pattern to a local receiver')
    mode.add_argument('--desktop', action='store_true', help='share a monitor locally for a six-second test')
    parser.add_argument('--benchmark', action='store_true', help='extend --desktop or --selftest to 30 s and sample GPU 0')
    args = parser.parse_args(argv)
    if args.check and args.benchmark:
        parser.error('--benchmark needs --desktop or --selftest')
    frames = FPS * 30 if args.benchmark else FRAMES
    try:
        if args.check:
            subprocess.run([capture.system_python(), '-I', str(capture.HELPER), '--check'], check=True)
            subprocess.run(['ffprobe', '-v', 'error', '-version'], stdout=subprocess.DEVNULL, check=True)
            subprocess.run(command(frames=1), stdout=subprocess.DEVNULL, check=True)
            print('PASS  Wayland dependencies, FFprobe and NVENC')
            return 0
        if args.desktop:
            with tempfile.TemporaryDirectory() as folder:
                portal = capture.PortalCapture(FPS, Path(folder) / 'token', wait_s=65)
                try:
                    print('Choose a monitor to share for the local test.', flush=True)
                    started = time.monotonic()
                    width, height = portal.start()
                    print('First frame at %dx%d after %.2f s including monitor selection' %
                          (width, height, time.monotonic() - started), flush=True)
                    data = loopback(portal, frames)
                finally:
                    portal.stop()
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
