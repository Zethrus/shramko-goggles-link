# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fault injection shared by pytest and the isolated NetworkManager session."""
import os
import socket
import subprocess
import sys
from unittest.mock import patch

from linux import n3_linux as n3


def run_recovery(stream_receiver, frames, session, *, watch=None):
    """Crash the first encoder, then let the C receiver drop TCP and refuse one frame."""
    original = n3.command
    starts = []

    def command(portal, frames, *, recovery):
        assert recovery
        starts.append(frames)
        if len(starts) == 1:
            return [sys.executable, '-c', 'raise SystemExit(7)']
        return original(portal, frames, recovery=True)

    with socket.socket() as listener, socket.socket() as first, socket.socket() as second:
        for sock in (listener, first, second):
            sock.bind(('127.0.0.1', 0))
        listener.listen(1)
        clients = iter((first, second))

        def connect(timeout):
            sock = next(clients)
            sock.settimeout(timeout)
            sock.connect(listener.getsockname())
            return sock

        env = dict(os.environ, N3_FIRST=str(first.getsockname()[1]), N3_SECOND=str(second.getsockname()[1]),
                   N3_AUTO_RECOVERY='1')

        def run_reader(send):
            nonlocal clean, decoded, gated
            if watch:
                clean, decoded, gated = watch(listener, env, send)
                return decoded
            with subprocess.Popen([stream_receiver], stdin=listener, stdout=subprocess.PIPE, env=env) as reader:
                try:
                    assert send() == frames
                    assert reader.wait(timeout=8) == 0
                    clean, decoded, gated = map(int, reader.stdout.read().split())
                    assert first.fileno() == second.fileno() == -1
                finally:
                    if reader.poll() is None:
                        reader.kill()
            return decoded

        clean = decoded = gated = 0
        with patch.object(n3, 'command', command):
            session(connect, run_reader)
    assert len(starts) == 4 and starts[:2] == [frames, frames]
    assert clean <= frames - starts[2]  # A successful TCP write can still be in flight at disconnect.
    assert decoded - clean + gated + 1 == starts[2]  # One deliberate decoder refusal.
    print(f'{decoded}/{frames} displayed, {gated} waiting for IDR, 1 rejected, {frames - starts[2] - clean} in flight')
