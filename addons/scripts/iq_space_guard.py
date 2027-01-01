#!/usr/bin/env python3
"""Limit optional IQ writes without interrupting the independent receiver."""
import hashlib
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile

DEFAULT_RESERVE_MIB = 1024
MIB = 1024 * 1024
GUARD_ENV = 'IQ_MIN_FREE_MIB'


def reserve_bytes():
    raw = os.environ.get(GUARD_ENV, str(DEFAULT_RESERVE_MIB))
    # No disable-by-accident; even zero is rejected.
    value = int(raw)
    if value < 1:
        raise ValueError(f'{GUARD_ENV} must be a positive whole MiB value')
    return value * MIB


def available_bytes(vfs):
    # f_bavail is what the non-privileged station user may allocate.
    return vfs.f_bavail * vfs.f_frsize


def enough(vfs, reserve, next_write=0):
    # Round up to allocation units. Extra metadata/other processes are
    # inherently not atomic with the free-space snapshot.
    block = max(1, vfs.f_frsize, vfs.f_bsize)
    allocation = ((next_write + block - 1) // block) * block
    return available_bytes(vfs) >= reserve + allocation


def status_path(path):
    name = hashlib.sha256(os.fsencode(os.path.abspath(path))).hexdigest()
    return Path(tempfile.gettempdir()) / f'.satnogs-iq-incomplete-{os.getuid()}-{name}'


def report(message):
    print(f'IQ space guard: {message}', file=sys.stderr, flush=True)


def safe_open(path):
    # No symlink, hard-linked file, FIFO or device; inspect before truncation.
    # O_NONBLOCK prevents waiting indefinitely on a pre-existing FIFO.
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o666)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise OSError('IQ target must be a regular, non-hardlinked file')
        return fd
    except BaseException:
        os.close(fd)
        raise


def write_message(fd, data, reserve):
    remaining = memoryview(data)
    # No user-space file buffering: each actual write gets a volume check.
    while remaining:
        if not enough(os.fstatvfs(fd), reserve, len(remaining)):
            return False
        written = os.write(fd, remaining)
        if written <= 0:
            raise OSError('short IQ write')
        remaining = remaining[written:]
    return True


def record_iq(filename, socket, signal_handler):
    """Stop only IQ subscriber; retain partial output and log its status."""
    path = Path(filename)
    marker = status_path(path)
    count = 0
    fd = None
    complete = False
    capture_started = False
    try:
        # A marker persists across abnormal/guarded exit and prevents optional
        # compression from removing the partial raw recording.
        mfd = os.open(marker, os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
        try:
            if not stat.S_ISREG(os.fstat(mfd).st_mode):
                raise OSError('invalid incomplete marker')
        finally:
            os.close(mfd)
        reserve = reserve_bytes()
        if not enough(os.statvfs(path.parent), reserve):
            report(f'capture skipped, insufficient space on {path.parent}')
            return False
        fd = safe_open(path)
        # Recheck the actual opened file's filesystem in case parent differs.
        if not enough(os.fstatvfs(fd), reserve):
            report(f'capture skipped, insufficient space for {filename}')
            return False
        os.ftruncate(fd, 0)
        capture_started = True
        while not signal_handler.received_signal:
            if not enough(os.fstatvfs(fd), reserve):
                report('reserve reached; stopping IQ only')
                return False
            if socket.poll(500):
                msg = socket.recv()
                if not write_message(fd, msg, reserve):
                    report('next IQ packet would exceed free-space reserve; stopping IQ only')
                    return False
                count += len(msg)
        complete = True
        return True
    except (OSError, ValueError) as exc:
        # ENOSPC, EDQUOT, inaccessible path, statvfs failure, invalid reserve:
        # optional IQ must fail safely, not cause observation failure.
        report(f'capture stopped: {exc}')
        return False
    finally:
        if fd is not None:
            try:
                if capture_started and not complete:
                    # Discard only a partial last ZMQ packet after a short write.
                    os.ftruncate(fd, count)
            except OSError as exc:
                report(f"could not trim incomplete packet: {exc}")
            try:
                os.close(fd)
            except OSError as exc:
                complete = False
                report(f'IQ close failed: {exc}')
        if complete:
            try:
                marker.unlink(missing_ok=True)
            except OSError as exc:
                report(f'cannot clear incomplete marker: {exc}')
        report(f'{"finished" if complete else "incomplete/skipped"}: {filename}; '
               f'{count} complete-message bytes; raw file retained')


def compress_iq(path):
    """Guard optional compression on the same filesystem; keep raw on failure."""
    path = Path(path)
    destination = path.with_name(path.name + '.zst')
    if os.path.lexists(status_path(path)):
        report(f'compression skipped for incomplete IQ: {path}')
        return False
    sourcefd = tempfd = None
    temporary = proc = None
    try:
        reserve = reserve_bytes()
        sourcefd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        original = os.fstat(sourcefd)
        if not stat.S_ISREG(original.st_mode) or original.st_nlink != 1:
            raise OSError('compression source must be a regular, non-hardlinked file')
        if not original.st_size or destination.exists() or destination.is_symlink():
            return False
        if not enough(os.fstatvfs(sourcefd), reserve):
            return False
        tempfd, temporary = tempfile.mkstemp(prefix=f'.{path.name}.', suffix='.zst.tmp', dir=path.parent)
        # zstd default stream output, no force overwrite, no deletion by zstd.
        proc = subprocess.Popen(['zstd', '-q', '-c'], stdin=sourcefd, stdout=subprocess.PIPE)
        with proc.stdout:
            while True:
                block = proc.stdout.read(65536)
                if not block:
                    break
                if not write_message(tempfd, block, reserve):
                    report('compression stopped at free-space reserve; keeping raw')
                    return False
        if proc.wait() != 0:
            raise OSError('zstd returned failure')
        os.fchmod(tempfd, stat.S_IMODE(original.st_mode))
        os.fsync(tempfd)
        os.close(tempfd)
        tempfd = None
        current = path.stat(follow_symlinks=False)
        if (current.st_dev, current.st_ino, current.st_size, current.st_mtime_ns) != (
            original.st_dev, original.st_ino, original.st_size, original.st_mtime_ns
        ):
            raise OSError('IQ source changed during compression')
        # Link is atomic and refuses to replace an already-existing archive.
        os.link(temporary, destination)
        path.unlink()
        report(f'compressed {path}; raw removed after successful archive creation')
        return True
    except (OSError, ValueError) as exc:
        report(f'compression skipped/stopped: {exc}; raw retained')
        return False
    finally:
        if proc is not None and proc.poll() is None:
            proc.kill()
            proc.wait()
        if sourcefd is not None:
            os.close(sourcefd)
        if tempfd is not None:
            os.close(tempfd)
        if temporary is not None:
            Path(temporary).unlink(missing_ok=True)


if __name__ == '__main__':
    if len(sys.argv) == 3 and sys.argv[1] == 'compress':
        compress_iq(sys.argv[2])
    else:
        sys.exit('usage: iq_space_guard.py compress IQ_FILE')
