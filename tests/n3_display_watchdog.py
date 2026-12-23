# SPDX-License-Identifier: AGPL-3.0-or-later
"""Offline supervisor for a simulated display, separate from both test processes."""
import ctypes
import hashlib
import os
import select
import signal
import socket
import struct
import subprocess
import sys
import threading
import time
from concurrent.futures import Future
from contextlib import ExitStack


SERVICE_TIMEOUT = 0.2
DISPLAY_SAMPLE = struct.Struct('=Q2s')  # CLOCK_MONOTONIC nanoseconds and two NV12 luma samples.
# Linux fcntl.h values missing from the project's portable CPython 3.11 build.
F_ADD_SEALS, F_SEAL_SHRINK, F_SEAL_GROW, F_SEAL_WRITE = 1033, 2, 4, 8
FRAME_BYTES = 3346432  # One padded output slot in n3_receiver_pipeline.c.
BURST_BYTES = 2048 * 1620  # Only the two NV12 planes are copied for each display slot.


def _background(operation):
    reply = Future()

    def run():
        try:
            reply.set_result(operation())
        except BaseException as exc:
            reply.set_exception(exc)

    threading.Thread(target=run, daemon=True).start()
    return reply


def _request(display, operation, deadline=None):
    # A timed-out stop can still take effect. Never overlap it or reuse its reply.
    if display.pending is not None and not display.pending.done():
        raise TimeoutError('previous display request still pending')
    limit = time.monotonic() + SERVICE_TIMEOUT
    if deadline is not None:
        limit = min(limit, deadline)
    if time.monotonic() >= limit:
        raise TimeoutError('display request deadline expired')
    reply = display.pending = _background(operation)
    result = reply.result(timeout=max(0, limit - time.monotonic()))
    if time.monotonic() >= limit:
        raise TimeoutError('late display reply')
    return result


def _monitor(host, frames, deadline, idle, on_progress):
    # Each session has private pipes. Only receiver progress renews the deadline.
    expired = 'startup timeout'
    pending = {}
    tracked = None
    while True:
        oldest = min(pending.values(), default=float('inf'))
        limit = min(deadline, oldest)
        ready, _, _ = select.select([host, frames], [], [], max(0, limit - time.monotonic()))
        now = time.monotonic()
        if not ready or now >= limit:
            return 'callback timeout' if oldest <= deadline else expired
        if host in ready:
            return 'stop' if os.read(host, 1) == b'S' else 'link lost'
        progress = os.read(frames, 4096)
        # The receiver may have exited with its last frame returns still buffered.
        if not progress:
            return 'receiver exited'
        # The pinned model sends dots. The ownership model pairs slots 0..7 with A..H.
        if tracked is None:
            tracked = not progress.startswith(b'.')
        count = len(progress)
        if tracked:
            count = 0
            for event in progress:
                slot = event - ord('0')
                returned = event - ord('A')
                if 0 <= slot < 8 and slot not in pending:
                    pending[slot] = now + idle
                elif returned in pending:
                    del pending[returned]
                    count += 1
                else:
                    return 'invalid progress'
        elif progress.strip(b'.'):
            return 'invalid progress'
        if not count:
            continue
        expired = 'frames stalled'
        deadline = now + idle
        if on_progress:
            on_progress(count)


def process_monitor(host, frames, deadline, idle, on_progress, *, owner=None):
    """Keep receiver ownership in the parent if the watchdog dies or hangs."""
    events, writer = socket.socketpair(type=socket.SOCK_SEQPACKET)
    cmd = [sys.executable, '-I', __file__, str(frames), str(deadline), str(idle)]
    with events, writer, subprocess.Popen(cmd, stdin=host, stdout=writer, pass_fds=(frames,)) as watchdog:
        writer.close()
        poller = select.poll()
        poller.register(events, select.POLLIN)
        if owner is not None:
            # Watch for peer death without consuming the receiver's acknowledgements.
            poller.register(owner, select.POLLRDHUP)
        try:
            while True:
                # Give the watchdog time to report its own timeout first.
                ready = poller.poll(500 + max(0, int((deadline - time.monotonic()) * 1000)))
                if not ready:
                    return 'watchdog stalled'
                if owner is not None and any(fd == owner.fileno() for fd, _ in ready):
                    return 'frame owner lost'
                event = events.recv(4096)
                if not event:
                    return 'watchdog lost'
                if event.strip(b'.'):
                    return event.decode('ascii') if watchdog.wait(timeout=1) == 0 else 'watchdog lost'
                deadline = time.monotonic() + idle
                if on_progress:
                    on_progress(len(event), watchdog)
        finally:
            if watchdog.poll() is None:
                watchdog.kill()
                watchdog.wait(timeout=1)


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
            if _request(display, display.status) == 'running':
                return
        except OSError:
            pass
        if attempt == 3:
            break
        try:
            _request(display, display.restart)
        except OSError:
            pass
        time.sleep(0.05)
    raise RuntimeError('display recovery unconfirmed')


def _restart_service(display):
    display.lock.acquire()
    try:
        _recover(display, None)
    finally:
        _release_when_idle(display)


def recover_orphaned_display(display, lease, frame_fd, *, owner, supervisor, receiver, watchdog, timeout):
    """PC subreaper only, armed after a confirmed display stop. Never clear the session lock."""
    import fcntl

    deadline = time.monotonic() + timeout
    exits = set()
    for fd in (owner, supervisor, receiver, watchdog):
        remaining = deadline - time.monotonic()
        if remaining <= 0 or not select.select([fd], [], [], remaining)[0]:
            raise RuntimeError('playback exit unconfirmed')
        # Leave the statuses for the original waiters. Require four distinct adopted children.
        result = os.waitid(os.P_PIDFD, fd, os.WEXITED | os.WNOHANG | os.WNOWAIT)
        if not result or result.si_pid in exits:
            raise RuntimeError('playback exit unconfirmed')
        if fd in (owner, supervisor) and result.si_code != os.CLD_KILLED:
            raise RuntimeError('dual crash unconfirmed')
        exits.add(result.si_pid)
    if lease.acquire(False):
        lease.release()
        raise RuntimeError('session lock lost')
    # A surviving writable mapping blocks the restart. This seal says nothing about DMA.
    fcntl.fcntl(frame_fd, F_ADD_SEALS, F_SEAL_WRITE)
    _restart_service(display)


def _children():
    with open('/proc/thread-self/children', encoding='ascii') as children:
        return [int(pid) for pid in children.read().split()]


def _reap_adopted():
    """Only in a dedicated Linux subreaper. Its only children are from this session."""
    exits = {}
    deadline = time.monotonic() + 1.5
    while pids := _children():
        for pid in pids:
            fd = os.pidfd_open(pid)
            try:
                for sig, grace in ((signal.SIGTERM, 0.25), (signal.SIGKILL, 1)):
                    try:
                        signal.pidfd_send_signal(fd, sig)
                    except ProcessLookupError:
                        pass  # Already exited, still needs reaping.
                    wait = max(0, min(grace, deadline - time.monotonic()))
                    if select.select([fd], [], [], wait)[0]:
                        exits[pid] = os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1])
                        break
                else:
                    raise RuntimeError('receiver exit unconfirmed')
            finally:
                os.close(fd)
    return exits


def _check_session_files(root, phase, opened, *, watch=None, stage=None):
    """Inspect a private fixture tree. Never follow links or remove a conflict."""
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW

    def directory(name, parent=None):
        fd = os.open(name, flags, dir_fd=parent)
        opened.callback(os.close, fd)
        return fd

    try:
        base = directory(root)
        data = directory('data', base)
        local = directory('local', data)
        tmp = directory('tmp', local)
        vendor = directory('vendor', base)
        analog = {'shramko-analog', 'tinkerglass'}
        scratch = {'shramko-n3', 'odji', 'stop_revert.log', 'stop_revert.sh', 'stop_revert.sh.b64',
                   'stop_revert.sh.out', 'stop_root.sh', 'stop_root.sh.b64', 'stop_root.sh.out'}
        locations = ((tmp, scratch), (vendor, analog | {'mod_n3_menu.so'}), (data, analog))

        def inspect(staged=False):
            for fd, names in locations:
                conflicts = names.intersection(os.listdir(fd))
                if staged and fd == tmp:
                    conflicts.discard('shramko-n3')
                if conflicts:
                    raise RuntimeError(f'{phase} conflict: {min(conflicts)}')

        if watch is not None:
            if stage is not None:
                inspect()
                expected, log = stage(tmp)
                if log is not None:
                    opened.callback(os.close, log)
                receiver = directory('shramko-n3', tmp)
                wd = watch.add(receiver, None)
                if os.listdir(receiver) != [expected]:
                    raise RuntimeError(f'{phase} conflict: shramko-n3')
                if log is not None:
                    watch.track_log(wd, receiver, log)
            for fd, names in locations:
                watch.add(fd, names)
            watch.add(base, {'data', 'vendor'})
            watch.add(local, {'tmp'})
        inspect(staged=stage is not None)
        if watch is not None and watch.conflict():
            raise RuntimeError(f'{phase} changed during inspection')
        return [(s.st_dev, s.st_ino) for s in map(os.fstat, (base, data, local, tmp, vendor))]
    except OSError as exc:
        raise RuntimeError(f'{phase} unconfirmed') from exc


class _FileWatch:
    """Linux inotify on pinned fixture directories. A missing event stream is unsafe."""

    _event = struct.Struct('=iIII')  # struct inotify_event, followed by a padded name
    _libc = ctypes.CDLL(None)

    def __init__(self, opened):
        self.fd = self._libc.inotify_init1(os.O_NONBLOCK | os.O_CLOEXEC)
        if self.fd < 0:
            raise RuntimeError('file monitor unavailable')
        opened.callback(os.close, self.fd)
        self.names = {}
        self.log = self.log_directory = None

    # MODIFY, ATTRIB, CLOSE_WRITE, both MOVE events, CREATE, DELETE and both SELF events.
    def add(self, target, names, *, mask=0x002 | 0x004 | 0x008 | 0x0fc0):
        wd = self._libc.inotify_add_watch(self.fd, f'/proc/self/fd/{target}'.encode(), mask)
        if wd < 0 or wd in self.names:
            raise RuntimeError('file monitor unavailable')
        self.names[wd] = names
        return wd

    def track_log(self, wd, directory, log):
        # The receiver inherits this descriptor. Any new open of its inode is unexpected.
        self.add(log, None, mask=0x020 | 0x004 | 0x008 | 0xc00)
        entry = os.stat('v0.log', dir_fd=directory, follow_symlinks=False)
        if not os.path.samestat(entry, os.fstat(log)) or entry.st_nlink != 1 or entry.st_size:
            raise RuntimeError('file preflight conflict: v0.log')
        self.log_directory, self.log = wd, log

    def _log_changed(self):
        # Bracket the size read because the receiver can be writing concurrently.
        try:
            before = os.lseek(self.log, 0, os.SEEK_CUR)
            size = os.fstat(self.log).st_size
            return not before <= size <= os.lseek(self.log, 0, os.SEEK_CUR)
        except OSError:
            return True

    def conflict(self, *, playing=False):
        # Bound the drain so unrelated activity cannot starve the supervisor deadline.
        only_log = playing and self.log is not None
        for _ in range(8):
            try:
                events = os.read(self.fd, 65536)
            except BlockingIOError:
                return self.log is not None and self._log_changed()
            except OSError:
                return True
            if not events:
                return True
            pos = 0
            while pos < len(events):
                wd, mask, _, size = self._event.unpack_from(events, pos)
                pos += self._event.size
                name = os.fsdecode(events[pos:pos + size].rstrip(b'\0'))
                pos += size
                if wd == self.log_directory and mask == 0x002 and name == 'v0.log':
                    continue
                only_log = False
                # No name on overflow, watch loss or changes to the directory itself.
                names = self.names.get(wd)
                if not size or names is None or name in names:
                    return True
        # Yield to the deadline during continuous logging. The final drain must finish.
        return not only_log or self._log_changed()


class OwnedFrame:
    """One PC-only display submission. No receiver address is valid in this process."""

    def __init__(self, fd, offset, size, packet):
        self.handle = (ctypes.c_long * 2)(fd, offset)
        self.size = size
        self.desc = ctypes.create_string_buffer(packet, len(packet))
        struct.pack_into('<Q', self.desc, 0x20, ctypes.addressof(self.handle))
        self.user_ctx = ctypes.addressof(self.desc)
        self.snapshot = self.desc.raw
        self.digest = hashlib.sha256(os.pread(fd, size, offset)).digest()

    def read(self):
        assert ctypes.addressof(self.desc) == self.user_ctx and self.desc.raw == self.snapshot
        assert struct.unpack_from('<Q', self.desc, 0x20) == (ctypes.addressof(self.handle),)
        fd, offset = self.handle
        data = os.pread(fd, self.size, offset)
        assert len(data) == self.size and hashlib.sha256(data).digest() == self.digest
        return data


class FrameOwner:
    """Keep every submitted address and pixel range alive through rollback, even after a return."""

    def __init__(self, fd, burst):
        self.fd = fd
        self.count, self.size = (10, BURST_BYTES) if burst else (1, FRAME_BYTES)
        self.owner, self.receiver = socket.socketpair(type=socket.SOCK_SEQPACKET)
        self.frames = []
        self.returns = []
        # Require the exact 1080p NV12 layout with padding, reserved fields and handle cleared.
        expected = bytearray(816)
        for offset, value in [(0x28, 2), (0x38, 1920), (0x3c, 1080), (0x40, 2048),
                              (0x4c, 1080), (0x50, 2048 * 1080), (0x5c, 2048), (0x60, 2048 * 1080),
                              (0x68, 540), (0x6c, 2048 * 540), (0xb0, 2)]:
            struct.pack_into('<I', expected, offset, value)
        self.layout = bytes(expected)

    @property
    def returned(self):
        return len(self.returns) == self.count

    def submit(self, slot, packet):
        if slot != len(self.frames) or slot >= self.count or packet != self.layout:
            return False
        self.frames.append(OwnedFrame(self.fd, slot * self.size, self.size, packet))
        return True

    def pop(self, address):
        for slot, frame in enumerate(self.frames):
            if address == frame.user_ctx and slot not in self.returns:
                self.returns.append(slot)
                return True
        return False

    def respond(self):
        try:
            packet = self.owner.recv(len(self.layout) + 2)  # Slot plus room to detect oversized records.
            if not packet:
                return False
            if packet.startswith(b'R'):
                slots = packet[1:]
                ok = 1 <= len(slots) <= 6 and max(slots) < len(self.frames)
                if ok:
                    for slot in slots:
                        self.pop(self.frames[slot].user_ctx)
            else:
                ok = self.submit(packet[0], packet[1:])
            self.owner.sendall(b'Y' if ok else b'N')
            return ok and not self.returned
        except OSError:
            return False


def guard_session(display, lease, run, *, root, stage=None, confirm_cleanup=None, require_release=False,
                  supervisor_timeout=None):
    """Run in a fresh, single-threaded test process, never in the pytest runner."""
    if threading.active_count() != 1 or _children():
        raise RuntimeError('recovery needs a dedicated process')
    if not lease.acquire(False):
        raise RuntimeError('display busy')
    # Pin the original directories until the second inspection to prevent inode reuse.
    with ExitStack() as opened:
        try:
            monitor = _FileWatch(opened)
            before = _check_session_files(root, 'file preflight', opened, watch=monitor, stage=stage)
        except RuntimeError:
            lease.release()  # Nothing has started.
            raise
        try:
            result = _run_supervisor(display, run, confirm_cleanup, require_release, supervisor_timeout, monitor)
        finally:
            if _check_session_files(root, 'file cleanup', opened) != before:
                raise RuntimeError('file cleanup unconfirmed: directory changed')
    lease.release()
    return result


def _read_picture(display):
    requested_ns = time.monotonic_ns()
    reply = display.observe_ui()
    received_ns = time.monotonic_ns()
    if not isinstance(reply, tuple) or len(reply) != 3:
        return None
    screen, buttons, sample = reply
    if screen is not True or buttons is not True:
        return None
    if not isinstance(sample, bytes) or len(sample) != DISPLAY_SAMPLE.size:
        return None
    sampled_ns, pixels = DISPLAY_SAMPLE.unpack(sample)
    return pixels if requested_ns <= sampled_ns <= received_ns else None


def _run_supervisor(display, run, confirm_cleanup, require_release, supervisor_timeout, monitor):
    # PR_SET_CHILD_SUBREAPER also covers death between process creation and registration.
    if ctypes.CDLL(None).prctl(36, 1, 0, 0, 0) != 0:
        raise RuntimeError('cannot adopt receiver processes')
    changed, marker = os.pipe()
    frame = display.frame
    pid = os.fork()
    if not pid:
        if frame is not None:
            frame.owner.close()
        os.close(monitor.fd)
        os.close(changed)
        stop = display.stop

        def mark_stop():
            os.write(marker, b'S')
            stop()

        display.stop = mark_stop
        try:
            run(monitor.log)
            # Only the plane-release model defines a clean exit as a drained display.
            if require_release and display.child is not None and display.child.returncode == 0:
                os.write(marker, b'R')
        except BaseException:
            os._exit(1)
        os._exit(0)
    os.close(marker)
    readers = [monitor.fd]
    if frame is not None:
        frame.receiver.close()
        readers.append(frame.owner)
    expired = conflict = False
    with os.fdopen(changed, 'rb') as handoff:
        deadline = time.monotonic() + supervisor_timeout if supervisor_timeout is not None else None
        fd = os.pidfd_open(pid)
        try:
            while True:
                timeout = None if deadline is None else max(0, deadline - time.monotonic())
                ready = select.select([fd, *readers], [], [], timeout)[0]
                conflict = monitor.conflict(playing=True)
                if fd in ready:
                    break
                expired = deadline is not None and time.monotonic() >= deadline
                if conflict or expired:
                    try:
                        signal.pidfd_send_signal(fd, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                    if not select.select([fd], [], [], 1)[0]:
                        raise RuntimeError('supervisor exit unconfirmed')
                    break
                if frame is not None and frame.owner in ready and not frame.respond():
                    readers.remove(frame.owner)
        finally:
            os.close(fd)
        status = os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1])
        exits = _reap_adopted()
        markers = handoff.read()
    # Never restart a display that was already stopped before this session.
    stop_requested = markers.startswith(b'S')
    try:
        if stop_requested:
            _restart_service(display)
    finally:
        # Check rollback even if the display failed to restart.
        conflict = conflict or monitor.conflict()
        if confirm_cleanup is not None:
            confirm_cleanup()
    if conflict:
        raise RuntimeError('file conflict during playback')
    if expired or (require_release and (status != 0 or markers != b'SR')) or (frame is not None and not frame.returned):
        raise RuntimeError('receiver release unconfirmed')
    if stop_requested:
        # Read the simulated video layer separately from the responsive menu overlay.
        deadline = time.monotonic() + SERVICE_TIMEOUT
        try:
            for patch in (b'\x10\xeb', b'\xeb\x10'):
                if _request(display, lambda: _read_picture(display), deadline) != patch:
                    raise RuntimeError('display recovery unconfirmed')
            if _request(display, display.status) != 'running':
                raise RuntimeError('display recovery unconfirmed')
        except (OSError, EOFError) as exc:
            raise RuntimeError('display recovery unconfirmed') from exc
    return status, exits


def _launch(display, host, launch, created, deadline):
    def spawn(*args, **kwargs):
        # Claim the one launch slot atomically against cancellation by the supervisor.
        if created.done() or not created.set_running_or_notify_cancel():
            raise RuntimeError('receiver launch revoked')
        try:
            child = display.launch(*args, **kwargs)
        except BaseException:
            created.set_result(None)
            raise
        created.set_result(child)
        return child

    launcher = _background(lambda: launch(spawn))
    while not launcher.done():
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return 'startup timeout'
        ready, _, _ = select.select([host], [], [], min(remaining, 0.01))
        if ready:
            return 'stop' if os.read(host.fileno(), 1) == b'S' else 'link lost'
    child = launcher.result()
    if not created.done() or child is None or child is not created.result():
        raise RuntimeError('receiver launch unconfirmed')
    return None


def _release_when_idle(display):
    # Returning a timeout cannot cancel a service operation already in progress.
    pending = display.pending
    if pending is not None and not pending.done():
        pending.add_done_callback(lambda _: display.lock.release())
    else:
        display.lock.release()


def _finish(display, created):
    try:
        if created is not None:
            _recover(display, None if created.cancelled() else created.result())
    finally:
        _release_when_idle(display)


def supervise(display, host, launch, *, startup, idle, on_progress=None, monitor=_monitor):
    """Own one display handoff until service recovery is checked. All display calls are fakes."""
    if not display.lock.acquire(blocking=False):
        raise RuntimeError('display busy')
    created = None
    try:
        deadline = time.monotonic() + startup
        try:
            initial = _request(display, display.status, deadline)
        except OSError as exc:
            raise RuntimeError('initial display state unconfirmed') from exc
        if initial != 'running':
            raise RuntimeError('initial display state unconfirmed')
        created = Future()
        try:
            _request(display, display.stop, deadline)
            stopped = _request(display, display.status, deadline)
        except TimeoutError:
            return 'stop unconfirmed'
        if stopped != 'stopped':
            return 'stop unconfirmed'
        # Wait for launch permission so link loss before launch is also covered.
        ready, _, _ = select.select([host], [], [], max(0, deadline - time.monotonic()))
        if not ready or time.monotonic() >= deadline:
            return 'startup timeout'
        if os.read(host.fileno(), 1) != b'L':
            return 'link lost'
        # A launch byte may still be queued when the sender dies during stop.
        disconnected = select.poll()
        disconnected.register(host, select.POLLHUP | select.POLLRDHUP | select.POLLERR)
        if disconnected.poll(0):
            return 'link lost'
        reason = _launch(display, host, launch, created, deadline)
        if reason:
            return reason
        return monitor(host.fileno(), created.result().stdout.fileno(), deadline, idle, on_progress)
    finally:
        if created is not None and not created.cancel():
            try:
                created.result(timeout=SERVICE_TIMEOUT)
            except TimeoutError as exc:
                # Process creation itself is unresolved. Hold the display until we can reap it.
                created.add_done_callback(lambda result: _finish(display, result))
                raise RuntimeError('receiver creation pending, display recovery unconfirmed') from exc
        _finish(display, created)


if __name__ == '__main__':
    try:
        reason = _monitor(0, int(sys.argv[1]), float(sys.argv[2]), float(sys.argv[3]),
                          lambda count: os.write(1, b'.' * count))
        os.write(1, reason.encode('ascii'))
    except BrokenPipeError:
        sys.exit(1)  # The supervisor died before it could read the result.
