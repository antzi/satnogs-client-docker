#!/usr/bin/env python3
"""Start and stop the two processes of a station auxiliary pipeline."""

import fcntl
import json
import os
import select
import signal
import subprocess
import sys
from contextlib import ExitStack
from pathlib import Path
from time import monotonic


def start_time(pid):
    try:
        return Path(f'/proc/{pid}/stat').read_text().rsplit(')', 1)[1].split()[19]
    except FileNotFoundError:
        return None


def stop(state):
    if not state.exists():
        return
    records = state.read_text()
    if not records.startswith('['):
        raise RuntimeError(f'{state} has a legacy PID. Stop the old container before upgrading.')
    with ExitStack() as stack:
        pending = set()
        for pid, started in json.loads(records):
            try:
                fd = os.pidfd_open(pid)
            except ProcessLookupError:
                continue
            stack.callback(os.close, fd)
            if started is not None and start_time(pid) == started:
                pending.add(fd)

        for sig, duration in ((signal.SIGTERM, 1), (signal.SIGKILL, 0.5)):
            for fd in pending:
                try:
                    signal.pidfd_send_signal(fd, sig)
                except ProcessLookupError:
                    pass
            deadline = monotonic() + duration
            while pending and monotonic() < deadline:
                exited, _, _ = select.select(list(pending), [], [], max(0, deadline - monotonic()))
                pending.difference_update(exited)
        if pending:
            raise RuntimeError(f'{state.stem} did not release its processes')
    state.unlink()


def start(state, commands):
    separator = commands.index('--')
    producer = subprocess.Popen(commands[:separator], stdout=subprocess.PIPE,
                                stdin=subprocess.DEVNULL, start_new_session=True)
    processes = [producer]
    try:
        with producer.stdout:
            processes.append(subprocess.Popen(commands[separator + 1:], stdin=producer.stdout,
                                              start_new_session=True))
        records = [(proc.pid, start_time(proc.pid)) for proc in processes]
        temporary = state.with_suffix('.tmp')
        temporary.write_text(json.dumps(records))
        temporary.replace(state)
    except BaseException:
        for proc in processes:
            proc.kill()
        raise


def main():
    action, name, *commands = sys.argv[1:]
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
