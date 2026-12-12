#!/usr/bin/env python3
"""Bounded SDRplay API and receiver checks for the addons image."""

import ctypes
import os
import select
import shutil
import signal
import subprocess
import sys
import time
from contextlib import ExitStack
from pathlib import Path


MISSING_LIBRARY = 2


def api_probe(open_service):
    for name in ('libsdrplay_api.so.3', 'libsdrplay_api.so'):
        try:
            api = ctypes.CDLL(name)
            break
        except OSError:
            continue
    else:
        print('SDRplay API library could not be loaded', file=sys.stderr)
        return MISSING_LIBRARY
    if not open_service:
        return 0
    return int(api.sdrplay_api_Open() != 0 or api.sdrplay_api_Close() != 0)


def usb_probe():
    product = os.environ.get('SDRPLAY_USB_PRODUCT_ID', '').lower()
    for device in Path('/sys/bus/usb/devices').glob('*'):
        try:
            if (device / 'idVendor').read_text().strip() != '1df7':
                continue
            if product and (device / 'idProduct').read_text().strip() != product:
                continue
            bus = int((device / 'busnum').read_text())
            address = int((device / 'devnum').read_text())
            fd = os.open(f'/dev/bus/usb/{bus:03d}/{address:03d}', os.O_RDWR | os.O_CLOEXEC)
        except OSError:
            continue
        os.close(fd)
        return 0
    return 1


def probe(args, deadline, limit):
    remaining = min(limit, deadline - time.monotonic())
    if remaining <= 0:
        return 124
    try:
        return subprocess.run(args, timeout=remaining, stdout=subprocess.DEVNULL).returncode
    except subprocess.TimeoutExpired:
        print(f'SDRplay probe timed out: {args[-1]}', file=sys.stderr)
        return 124


def service_pids(service):
    for proc in Path('/proc').glob('[0-9]*'):
        try:
            if (proc / 'exe').readlink() == service:
                yield int(proc.name)
        except (FileNotFoundError, PermissionError, ProcessLookupError):
            continue


def stop_service(service, deadline):
    with ExitStack() as stack:
        pending = set()
        for pid in service_pids(service):
            try:
                fd = os.pidfd_open(pid)
                stack.callback(os.close, fd)
                if Path(f'/proc/{pid}/exe').readlink() == service:
                    pending.add(fd)
            except (FileNotFoundError, ProcessLookupError):
                continue
        for sig, duration in ((signal.SIGTERM, 1), (signal.SIGKILL, 0.5)):
            for fd in pending:
                try:
                    signal.pidfd_send_signal(fd, sig)
                except ProcessLookupError:
                    pass
            until = min(deadline, time.monotonic() + duration)
            while pending and time.monotonic() < until:
                exited, _, _ = select.select(list(pending), [], [],
                                             max(0, until - time.monotonic()))
                pending.difference_update(exited)
        return not pending and not any(service_pids(service))


def ensure_sdrplay_service(device, deadline):
    executable = shutil.which('sdrplay_apiService')
    if executable is None:
        raise RuntimeError('sdrplay_apiService is missing. Build with INSTALL_SDRPLAY=1.')
    service = Path(executable).resolve()
    restarted = False
    failure = 'readiness budget exhausted'
    while time.monotonic() < deadline:
        if probe([sys.executable, __file__, '--usb'], deadline, 1) != 0:
            failure = 'no accessible SDRplay USB node (check hotplug mount and host permissions)'
        else:
            running = any(service_pids(service))
            # Even without a service, validate that the API loads before starting it.
            api_status = probe([sys.executable, __file__, '--api' if running else '--library'],
                               deadline, 1)
            if api_status == MISSING_LIBRARY:
                raise RuntimeError('SDRplay API library is missing or unloadable')
            if running and api_status == 0:
                soapy_status = probe(['SoapySDRUtil', f'--probe={device}'], deadline, 2)
                if soapy_status == 0:
                    print('SDRplay receiver ready', flush=True)
                    return
            if not running:
                failure = 'SDRplay API service is not running'
            elif api_status != 0:
                failure = 'SDRplay API service did not respond'
            else:
                failure = 'SoapySDR could not open the configured SDRplay receiver'
            if not restarted and time.monotonic() < deadline:
                print(f'{failure}. Starting SDRplay API recovery.', flush=True)
                if running and not stop_service(service, deadline):
                    raise RuntimeError('old SDRplay API service did not terminate')
                if time.monotonic() < deadline:
                    subprocess.Popen([str(service)], stdin=subprocess.DEVNULL,
                                     start_new_session=True)
                    restarted = True
        time.sleep(max(0, min(0.25, deadline - time.monotonic())))
    raise RuntimeError(failure)


if __name__ == '__main__':
    argument = sys.argv[1]
    if argument == '--usb':
        sys.exit(usb_probe())
    if argument in ('--api', '--library'):
        sys.exit(api_probe(argument == '--api'))
    try:
        ensure_sdrplay_service(argument, time.monotonic() + 10)
    except (OSError, RuntimeError) as error:
        sys.exit(f'SDRplay readiness failed: {error}')
