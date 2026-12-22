"""Opt-in real PipeWire transport with a generated monitor on a private server."""
import json
import os
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path

import pytest

from linux import n3_linux as n3

pytestmark = pytest.mark.skipif(sys.platform != 'linux' or os.getenv('N3_TEST_PIPEWIRE') != '1',
                                reason='set N3_TEST_PIPEWIRE=1 for isolated PipeWire and NVENC')

# Replace the screen picker with the private server's socket and generated video node.
HELPER = """
import os, socket, sys, time
sys.path.insert(0, sys.argv[1])
from linux import portal_capture as pc
s = socket.socket(socket.AF_UNIX)
s.connect(os.environ['PIPEWIRE_RUNTIME_DIR'] + '/pipewire-0')
_, GLib, Gst = pc.load_gi()
assert sys.argv[4] == '--rate-sample'
pipeline = pc.GstPipeline(Gst, GLib, s.detach(), int(sys.argv[2]), 60, rate_sample=int(sys.argv[5]))
# Keep the private generator running while FFmpeg restarts.
rate = pipeline.pipe.get_by_name('rate')
upstream = rate.get_static_pad('sink').get_peer().get_parent_element()
queue = Gst.ElementFactory.make('queue')
queue.set_property('max-size-buffers', 1)
queue.set_property('leaky', 2)  # downstream
pipeline.pipe.add(queue)
upstream.unlink(rate)
if not upstream.link(queue) or not queue.link(rate):
    raise RuntimeError('Could not link the private capture queue')
if sys.argv[3] in ('pauses', 'resets'):
    # Drop buffers before the diagnostic probes, away from both planned restarts.
    started = None
    def pause(pad, info, windows):
        global started
        now = time.monotonic()
        if started is None:
            started = now
        if any(t <= now - started < t + duration for t, duration in windows):
            return Gst.PadProbeReturn.DROP
        return Gst.PadProbeReturn.OK
    src = pipeline.pipe.get_by_name('src').get_static_pad('src')
    if sys.argv[3] == 'resets':
        # Approximate the four Liftoff reset clusters with shorter intervals between resets.
        src.add_probe(Gst.PadProbeType.BUFFER, pause, [
            (2, .300), (2.55, .160), (9, .280), (9.55, .070), (9.85, .100),
            (18, .300), (18.55, .160), (24, .260), (24.55, .140),
        ])
    else:
        src.add_probe(Gst.PadProbeType.BUFFER, pause, [(2, .080), (9, .125)])
        rate.get_static_pad('sink').add_probe(Gst.PadProbeType.BUFFER, pause, [(18, .180), (24, .290)])
def header(w, h):
    pc.write_header(pc.HEADER % (w, h))
    return True
pipeline.run(header)
os._exit(8)
"""


@contextmanager
def service(*args):
    with subprocess.Popen(args, stdout=subprocess.DEVNULL) as proc:
        try:
            yield proc
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()


def wait_for(probe):
    end = time.monotonic() + 8
    while time.monotonic() < end:
        result = probe()
        if result:
            return result
        time.sleep(.05)
    pytest.fail(f'Timed out waiting for {probe.__name__}')


def source_node():
    nodes = json.loads(subprocess.check_output(['pw-dump'], timeout=3))
    for node in nodes:
        if node['type'] == 'PipeWire:Interface:Node' and node['info']['props'].get('node.name') == 'n3test':
            return node['id']


def link_source():
    def input_port():
        ports = subprocess.check_output(['pw-link', '-i'], text=True, timeout=3).splitlines()
        return ports[0] if len(ports) == 1 else None

    subprocess.run(['pw-link', 'n3test:capture_1', wait_for(input_port)], check=True, timeout=3)


@contextmanager
def generated_monitor(monkeypatch, mode, width, height):
    with tempfile.TemporaryDirectory(dir='/tmp') as directory:
        for key in ('XDG_RUNTIME_DIR', 'PIPEWIRE_RUNTIME_DIR', 'XDG_CONFIG_HOME'):
            monkeypatch.setenv(key, directory)
        for key in ('DISPLAY', 'WAYLAND_DISPLAY', 'DBUS_SESSION_BUS_ADDRESS'):
            monkeypatch.delenv(key, raising=False)
        monkeypatch.setenv('PIPEWIRE_REMOTE', 'pipewire-0')
        with service('pipewire', '-P', '{ module.portal = false }'):
            wait_for(Path(directory, 'pipewire-0').is_socket)
            with service('gst-launch-1.0', '-q', 'videotestsrc', 'is-live=true', 'pattern=smpte', '!',
                         f'video/x-raw,format=BGRx,width={width},height={height},framerate=60/1', '!',
                         'pipewiresink', 'mode=provide', 'stream-properties=props,node.name=n3test,media.class=Video/Source'):
                cmd = [n3.capture.system_python(), '-I', '-c', HELPER, str(n3.ROOT), str(wait_for(source_node)), mode]
                portal = n3.capture.PortalCapture(60, 'unused', wait_s=12, command=cmd)
                with ThreadPoolExecutor(1) as pool:
                    link = pool.submit(link_source)
                    yield portal
                    link.result()


@pytest.mark.parametrize('mode, width, height', [
    ('scaled', 2560, 1600), ('pauses', 1920, 1080),
    pytest.param('endurance', 1920, 1080, marks=pytest.mark.skipif(
        os.getenv('N3_TEST_ENDURANCE') != '1', reason='set N3_TEST_ENDURANCE=1 for five minutes of generated video')),
])
def test_private_pipewire_recovery(monkeypatch, mode, width, height):
    with generated_monitor(monkeypatch, mode, width, height) as portal:
        monkeypatch.setattr(n3.capture, 'PortalCapture', lambda *a, **kw: portal)
        profile = n3.RecoveryProfile()
        monkeypatch.setattr(n3, 'RecoveryProfile', lambda: profile)
        status = n3.main(['--desktop-endurance' if mode == 'endurance' else '--desktop-recovery'])
    assert status == 0 and portal.size == (width, height)
    assert portal.rate_counts is not None
    _, outputs, repeats, _ = portal.rate_counts
    assert outputs == (18000 if mode == 'endurance' else 1800) and repeats < outputs // 2
    assert portal.proc.poll() is not None
    if mode == 'endurance':
        assert profile.restarts == {0} and len(profile.arrivals) == 18000
    if mode == 'pauses':
        arrivals = profile.arrivals
        stalls = [i for i in range(1, len(arrivals)) if i not in profile.restarts
                  and profile.source_waits[i] > .050 and arrivals[i] - arrivals[i - 1] > .050]
        for second in (2, 9, 18, 24):
            i = min(stalls, key=lambda i: abs(i / n3.FPS - second))
            assert abs(i / n3.FPS - second) < .5, stalls
            stages = set(profile.capture_gaps_for(i, portal.capture_gaps))
            assert stages == ({'source', 'before', 'after'} if second < 10 else {'before', 'after'})
