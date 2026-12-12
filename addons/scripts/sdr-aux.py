#!/usr/bin/env python3
"""Manage an auxiliary SDR pipeline and its descendants in a dedicated subreaper."""

import ctypes
import fcntl
import json
import os
import select
import signal
import subprocess
import sys
from pathlib import Path
from time import monotonic, sleep


PR_SET_CHILD_SUBREAPER = 36


def process_identity(pid):
    try:
        # Use the thread-group leader's kernel stat. Some emulators synthesize
        # /proc/<own-pid>/stat, which can disagree with another reader.
        stat = Path(f'/proc/{pid}/task/{pid}/stat')
        fields = stat.read_text().rsplit(')', 1)[1].split()
        return int(fields[1]), fields[19]
    except (FileNotFoundError, ProcessLookupError, PermissionError):
        return None


def descendants(root):
    children = {}
    for path in Path('/proc').glob('[0-9]*'):
        pid = int(path.name)
        identity = process_identity(pid)
        if identity:
            parent, _ = identity
            children.setdefault(parent, []).append((pid, identity))
    pending = children.get(root, [])
    while pending:
        pid, identity = pending.pop()
        yield pid, identity
        pending.extend(children.get(pid, ()))


def signal_descendants(sig):
    for pid, identity in descendants(os.getpid()):
        try:
            fd = os.pidfd_open(pid)
        except ProcessLookupError:
            continue
        try:
            if process_identity(pid) == identity:
                signal.pidfd_send_signal(fd, sig)
        except ProcessLookupError:
            pass
        except PermissionError as error:
            print(f'SDR auxiliary pipeline: cannot signal PID {pid}: {error}', file=sys.stderr)
        finally:
            os.close(fd)


def has_children():
    try:
        while os.waitpid(-1, os.WNOHANG)[0]:
            pass
    except ChildProcessError:
        return False
    return True


def shutdown():
    for sig, duration in ((signal.SIGTERM, 0.8), (signal.SIGKILL, 0.7)):
        deadline = monotonic() + duration
        # Rescan for reparented children and for anything a wrapper forked during shutdown.
        while has_children() and monotonic() < deadline:
            signal_descendants(sig)
            sleep(0.05)


def supervise(ready_fd, state, separator, commands):
    libc = ctypes.CDLL(None, use_errno=True)
    if libc.prctl(PR_SET_CHILD_SUBREAPER, 1, 0, 0, 0) != 0:
        error = ctypes.get_errno()
        raise OSError(error, os.strerror(error))

    stopping = False

    def request_stop(*_):
        nonlocal stopping
        stopping = True

    signal.signal(signal.SIGTERM, request_stop)
    pid = os.getpid()
    _, started = process_identity(pid)
    record = json.dumps({'supervisor': pid, 'started': started})
    temporary = state.with_suffix('.tmp')
    temporary.write_text(record)
    temporary.replace(state)
    with os.fdopen(ready_fd, 'wb') as ready:
        try:
            with subprocess.Popen(commands[:separator], stdout=subprocess.PIPE,
                                  stdin=subprocess.DEVNULL).stdout as samples:
                subprocess.Popen(commands[separator:], stdin=samples)
            ready.write(b'1')
        except OSError as error:
            print(f'SDR auxiliary pipeline: {error}', file=sys.stderr, flush=True)
            stopping = True
    # Wait for child exits or a stop request without polling an idle pipeline.
    watched = {signal.SIGTERM, signal.SIGCHLD}
    signal.pthread_sigmask(signal.SIG_BLOCK, watched)
    while has_children():
        if stopping:
            stopping = False
            shutdown()
        else:
            stopping = signal.sigwait(watched) == signal.SIGTERM
    state.with_suffix('.done').write_text(record)


def stop(state):
    if not state.exists():
        return
    records = state.read_text()
    if not records.startswith('{'):
        raise RuntimeError(f'{state} has legacy PID data. Stop the old container before upgrading.')
    record = json.loads(records)
    pid = record['supervisor']
    try:
        fd = os.pidfd_open(pid)
    except ProcessLookupError:
        pass
    else:
        try:
            identity = process_identity(pid)
            if identity and identity[1] == record['started']:
                try:
                    signal.pidfd_send_signal(fd, signal.SIGTERM)
                except ProcessLookupError:
                    pass
                if not select.select([fd], [], [], 1.8)[0]:
                    raise RuntimeError(f'{state.stem} did not release its processes')
        finally:
            os.close(fd)

    completed = state.with_suffix('.done')
    if not completed.exists() or completed.read_text() != records:
        raise RuntimeError(f'{state.stem} supervisor exited without confirming release. Stop the old container before clearing its state.')
    state.unlink()
    completed.unlink()


def start(state, commands):
    count, *pipeline = commands
    separator = int(count)
    if not 0 < separator < len(pipeline):
        raise ValueError('invalid auxiliary receiver argument count')
    reader, writer = os.pipe()
    try:
        try:
            proc = subprocess.Popen([sys.executable, __file__, 'supervise', str(writer),
                                     str(state), count, *pipeline], pass_fds=(writer,),
                                    start_new_session=True)
        finally:
            os.close(writer)
        if not select.select([reader], [], [], 2)[0] or os.read(reader, 1) != b'1':
            if state.exists():
                stop(state)
            else:
                proc.terminate()
            raise RuntimeError(f'{state.stem} failed to start its processes')
    finally:
        os.close(reader)


def main():
    action, name, *commands = sys.argv[1:]
    if action == 'supervise':
        state, count, *pipeline = commands
        supervise(int(name), Path(state), int(count), pipeline)
        return
    directory = Path(os.environ.get('SATNOGS_APP_PATH') or '/tmp/.satnogs')
    state = directory / f'{name}.pid'
    if action == 'stop' and not directory.exists():
        return
    directory.mkdir(parents=True, exist_ok=True)
    with (directory / f'{name}.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        stop(state)
        if action == 'start':
            start(state, commands)


if __name__ == '__main__':
    try:
        main()
    except (OSError, RuntimeError, ValueError) as error:
        sys.exit(f'SDR auxiliary pipeline: {error}')
