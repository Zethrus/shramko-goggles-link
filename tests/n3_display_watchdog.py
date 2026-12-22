# SPDX-License-Identifier: AGPL-3.0-or-later
"""Offline supervisor for a simulated display, separate from both test processes."""
import os
import select
import subprocess
import time


def _monitor(host, child, deadline, idle, on_progress):
    # Each session has private pipes. Only receiver progress renews the deadline.
    expired = 'startup timeout'
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return expired
        ready, _, _ = select.select([host, child.stdout], [], [], remaining)
        if not ready or time.monotonic() >= deadline:
            return expired
        if host in ready:
            return 'stop' if os.read(host.fileno(), 1) == b'S' else 'link lost'
        progress = os.read(child.stdout.fileno(), 4096)
        # The receiver may have exited with its last frame returns still buffered.
        if not progress:
            return 'receiver exited'
        if progress.strip(b'.'):
            return 'invalid progress'
        expired = 'frames stalled'
        deadline = time.monotonic() + idle
        if on_progress:
            on_progress(len(progress))


def _recover(display, child):
    if child is not None:
        child.stdout.close()
        if child.poll() is None:
            child.terminate()
            try:
                child.wait(timeout=0.25)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait(timeout=1)
    # An acknowledgement may be lost even when the simulated request succeeded.
    for attempt in range(4):
        try:
            if display.status() == 'running':
                return
        except OSError:
            pass
        if attempt == 3:
            break
        try:
            display.restart()
        except OSError:
            pass
        time.sleep(0.05)
    raise RuntimeError('display recovery unconfirmed')


def supervise(display, host, launch, *, startup, idle, on_progress=None):
    """Own one display handoff until service recovery is checked. All display calls are fakes."""
    if not display.lock.acquire(blocking=False):
        raise RuntimeError('display busy')
    try:
        try:
            initial = display.status()
        except OSError as exc:
            raise RuntimeError('initial display state unconfirmed') from exc
        if initial != 'running':
            raise RuntimeError('initial display state unconfirmed')
        child = None
        deadline = time.monotonic() + startup
        try:
            display.stop()
            if display.status() != 'stopped':
                return 'stop unconfirmed'
            # Wait for launch permission so link loss before launch is also covered.
            ready, _, _ = select.select([host], [], [], max(0, deadline - time.monotonic()))
            if not ready or time.monotonic() >= deadline:
                return 'startup timeout'
            if os.read(host.fileno(), 1) != b'L':
                return 'link lost'
            child = launch()
            return _monitor(host, child, deadline, idle, on_progress)
        finally:
            _recover(display, child)
    finally:
        display.lock.release()
