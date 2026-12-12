import ast
import importlib.util
import json
import os
import select
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch


ADDONS = Path(__file__).resolve().parents[1]
SCRIPTS = ADDONS / 'scripts'


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


ready = load('sdrplay_ready', SCRIPTS / 'sdrplay-ready.py')
rates = load('find_samp_rate', SCRIPTS / 'find_samp_rate.py')


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.status = {'--usb': [0], '--api': [0], '--library': [0], 'soapy': [0]}
        self.running = True
        self.service = Path('/mock/sdrplay_apiService')
        self.mock(ready.shutil, 'which', return_value=str(self.service))
        self.mock(ready, 'probe', side_effect=self.probe)
        self.mock(ready, 'service_pids', side_effect=lambda _: [42] if self.running else [])
        self.stop = self.mock(ready, 'stop_service', side_effect=self.terminate)
        self.spawn = self.mock(ready.subprocess, 'Popen', side_effect=self.start)
        self.now = 0
        self.mock(ready.time, 'monotonic', side_effect=lambda: self.now)
        self.mock(ready.time, 'sleep', side_effect=self.advance)

    def mock(self, module, name, **kwargs):
        patcher = patch.object(module, name, **kwargs)
        self.addCleanup(patcher.stop)
        return patcher.start()

    def probe(self, argv, deadline, limit):
        self.assertIn(limit, (1, 2))
        kind = 'soapy' if argv[0] == 'SoapySDRUtil' else argv[-1]
        if kind == 'soapy':
            self.assertEqual(argv[-1], '--probe=driver=sdrplay,serial=42')
        self.calls.append(kind)
        outcomes = self.status[kind]
        return outcomes.pop(0) if len(outcomes) > 1 else outcomes[0]

    def terminate(self, service, deadline):
        self.assertEqual(service, self.service)
        self.calls.append('stop')
        self.running = False
        return True

    def start(self, argv, **kwargs):
        self.assertFalse(self.running)
        self.assertEqual(argv, [str(self.service)])
        self.assertTrue(kwargs['start_new_session'])
        self.calls.append('start')
        self.running = True

    def advance(self, duration):
        self.now += duration

    def recover(self):
        ready.ensure_sdrplay_service('driver=sdrplay,serial=42', 1)

    def test_healthy(self):
        self.recover()
        self.assertEqual(self.calls, ['--usb', '--api', 'soapy'])
        self.spawn.assert_not_called()

    def test_missing_service(self):
        self.running = False
        self.recover()
        self.assertEqual(self.calls[:3], ['--usb', '--library', 'start'])
        self.stop.assert_not_called()

    def test_unresponsive_service(self):
        self.status['--api'] = [1, 0]
        self.recover()
        self.assertEqual(self.calls[:4], ['--usb', '--api', 'stop', 'start'])

    def test_transient_api_timeout_does_not_restart(self):
        self.status['--api'] = [124, 0]
        self.recover()
        self.spawn.assert_not_called()

    def test_repeated_api_timeout_recovers(self):
        self.status['--api'] = [124, 124, 0]
        self.recover()
        self.spawn.assert_called_once()

    def test_transient_soapy_timeout_does_not_restart(self):
        self.status['soapy'] = [124, 0]
        self.recover()
        self.spawn.assert_not_called()

    def test_missing_library(self):
        self.status['--api'] = [ready.MISSING_LIBRARY]
        with self.assertRaisesRegex(RuntimeError, 'library is missing'):
            self.recover()
        self.spawn.assert_not_called()

    def test_receiver_recovers_after_reenumeration(self):
        self.status['--usb'] = [1, 0, 0]
        self.status['soapy'] = [1, 0]
        self.recover()
        self.assertEqual(self.calls, ['--usb', '--usb', '--api', 'soapy', 'stop', 'start',
                                      '--usb', '--api', 'soapy'])

    def test_api_responds_without_receiver(self):
        self.status['soapy'] = [1]
        with self.assertRaisesRegex(RuntimeError, 'could not open'):
            self.recover()
        self.spawn.assert_called_once()
        self.assertEqual(self.now, 1)

    def test_usb_remains_missing(self):
        self.status['--usb'] = [1]
        with self.assertRaisesRegex(RuntimeError, 'no accessible'):
            self.recover()
        self.assertEqual(set(self.calls), {'--usb'})
        self.spawn.assert_not_called()

    def test_old_service_must_exit_first(self):
        self.status['--api'] = [1]
        self.stop.side_effect = None
        self.stop.return_value = False
        with self.assertRaisesRegex(RuntimeError, 'old SDRplay API service did not terminate'):
            self.recover()
        self.spawn.assert_not_called()


class ReadinessIntegrationTests(unittest.TestCase):
    def test_actual_probe_timeout(self):
        start = time.monotonic()
        exit_status = ready.probe([sys.executable, '-c', 'import time; time.sleep(20)'],
                                  start + 2, 0.1)
        self.assertEqual(exit_status, 124)
        self.assertLess(time.monotonic() - start, 2)

    def test_ctypes_missing_library_returns_failure(self):
        with patch.object(ready.ctypes, 'CDLL', side_effect=OSError):
            self.assertEqual(ready.api_probe(True), ready.MISSING_LIBRARY)

    def test_auxiliaries_stop_before_receiver_check(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            log = path / 'calls'
            for name in ('bandscan.sh', 'direwolf.sh', 'sdrplay-ready.py'):
                mock = path / name
                mock.write_text('#!/bin/sh\nprintf "%s %s\\n" "${0##*/}" "$*" >> "$CALLS"\n')
                mock.chmod(0o755)
            env = dict(os.environ, PATH=f'{path}:{os.environ["PATH"]}', CALLS=str(log))
            result = subprocess.run([SCRIPTS / 'check-sdr.sh', '--observation', 'driver=rtlsdr'],
                                    env=env, timeout=3)
            self.assertEqual(result.returncode, 0)
            self.assertEqual(log.read_text().splitlines(), ['bandscan.sh stop', 'direwolf.sh stop'])
            log.write_text('')
            subprocess.run([SCRIPTS / 'check-sdr.sh', '--observation', 'serial=42,driver=sdrplay'],
                           env=env, check=True, timeout=3)
            self.assertEqual(log.read_text().splitlines(), ['bandscan.sh stop', 'direwolf.sh stop',
                                                          'sdrplay-ready.py serial=42,driver=sdrplay'])

    def test_timeouts_are_validated(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(ready.configured_timeouts(), (10, 1, 2))
        with patch.dict(os.environ, dict(SDRPLAY_RECOVERY_TIMEOUT='24', SDRPLAY_API_TIMEOUT='4',
                                        SDRPLAY_SOAPY_TIMEOUT='6'), clear=True):
            self.assertEqual(ready.configured_timeouts(), (24, 4, 6))
        invalid_cases = ({'SDRPLAY_RECOVERY_TIMEOUT': '31'}, {'SDRPLAY_API_TIMEOUT': 'NaN'},
                         {'SDRPLAY_SOAPY_TIMEOUT': '0'}, {'SDRPLAY_SOAPY_TIMEOUT': '2.5'},
                         {'SDRPLAY_RECOVERY_TIMEOUT': '5', 'SDRPLAY_SOAPY_TIMEOUT': '8'})
        for options in invalid_cases:
            with self.subTest(options=options), patch.dict(os.environ, options, clear=True):
                with self.assertRaises(ValueError):
                    ready.configured_timeouts()

    def test_stop_waits_for_detached_descendants_and_keeps_unrelated_process(self):
        with tempfile.TemporaryDirectory() as directory:
            work = Path(directory)
            unrelated = subprocess.Popen(['sleep', '30'])
            self.addCleanup(unrelated.wait, 2)
            self.addCleanup(unrelated.terminate)
            wrapper = work / 'receiver.py'
            wrapper.write_text('''import os, signal, sys, time
from pathlib import Path
if os.fork() == 0:
    os.setsid()
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    Path(sys.argv[1]).write_text(str(os.getpid()))
    time.sleep(30)
''')
            child_file = work / 'child.pid'
            decoder = work / 'rffft'
            decoder.write_text('#!/bin/sh\nexec cat >/dev/null\n')
            decoder.chmod(0o755)
            env = dict(os.environ, PATH=f'{work}:{SCRIPTS}:{os.environ["PATH"]}',
                       SATNOGS_APP_PATH=directory, SATNOGS_SOAPY_RX_DEVICE='driver=mock',
                       SATNOGS_ANTENNA='RX', BANDSCAN_ENABLE='True', BANDSCAN_FREQ='137900000',
                       BANDSCAN_SAMPLERATE='48000', BANDSCAN_DIR=directory,
                       BANDSCAN_BIN=f'{sys.executable} {wrapper} {child_file} --')
            bandscan = SCRIPTS / 'bandscan.sh'
            subprocess.run([bandscan, 'start'], env=env, stdout=subprocess.DEVNULL,
                           check=True, timeout=3)
            self.addCleanup(subprocess.run, [bandscan, 'stop'], env=env, timeout=3)
            state = work / 'bandscan.pid'
            deadline = time.monotonic() + 2
            while not child_file.exists() and time.monotonic() < deadline:
                time.sleep(0.01)
            pids = [json.loads(state.read_text())['supervisor'], int(child_file.read_text())]
            processes = [os.pidfd_open(pid) for pid in pids]
            self.addCleanup(lambda: [os.close(fd) for fd in processes])
            subprocess.run([bandscan, 'stop'], env=env, check=True, timeout=3)
            self.assertCountEqual(select.select(processes, [], [], 0)[0], processes)
            self.assertIsNone(unrelated.poll())
            self.assertFalse(state.exists())


    def test_unconfirmed_supervisor_exit_is_not_treated_as_release(self):
        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory) / 'bandscan.pid'
            state.write_text(json.dumps({'supervisor': os.getpid(), 'started': '0'}))
            env = dict(os.environ, SATNOGS_APP_PATH=directory)
            result = subprocess.run([SCRIPTS / 'sdr-aux.py', 'stop', 'bandscan'], env=env,
                                    capture_output=True, text=True, timeout=3)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('exited without confirming release', result.stderr)
            self.assertTrue(state.exists())


class BuildTests(unittest.TestCase):
    def run_build(self, **settings):
        with tempfile.TemporaryDirectory() as directory:
            mock = Path(directory) / 'docker'
            calls = Path(directory) / 'calls'
            mock.write_text('#!/bin/sh\nprintf "%s\\n" "$*" >> "$CALLS"\n')
            mock.chmod(0o755)
            env = {'PATH': f'{directory}:{os.environ["PATH"]}', 'CALLS': str(calls),
                   'BUILD_SATDUMP': '0', **settings}
            result = subprocess.run([ADDONS / 'build.sh'], env=env, capture_output=True,
                                    text=True, timeout=5)
            return result, calls.read_text() if calls.exists() else ''

    def test_local_build_defaults_to_no_installer_and_no_push(self):
        result, calls = self.run_build(NO_PUSH='1', PLATFORMS='linux/amd64')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls.count('--load'), 2)
        self.assertNotIn('--push', calls)
        self.assertNotIn('--secret', calls)
        self.assertIn('INSTALL_SDRPLAY=0', calls)

    def test_validation_build_is_multiarchitecture_and_cache_only(self):
        result, calls = self.run_build(MODE='validate', TAG='candidate', IMAGE_NAMESPACE='testing')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls.count('linux/amd64,linux/arm64 --output type=cacheonly'), 2)
        self.assertIn('testing/satnogs-client:candidate', calls)
        self.assertNotIn('--push', calls)
        self.assertNotIn('--load', calls)

    def test_no_push_vetoes_publish(self):
        result, calls = self.run_build(MODE='publish', NO_PUSH='1')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('NO_PUSH=1 forbids', result.stderr)
        self.assertEqual(calls, '')

    def test_publishing_requires_the_explicit_mode(self):
        result, calls = self.run_build(MODE='publish', IMAGES='scheduler')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('--push', calls)
        self.assertIn('-f Dockerfile.scheduler', calls)
        self.assertNotIn('satnogs-client:', calls)

    def test_required_installer_is_validated_before_docker(self):
        result, calls = self.run_build(INSTALL_SDRPLAY='1', SDRPLAY_INSTALLER='/missing.run')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('SDRplay installer missing', result.stderr)
        self.assertEqual(calls, '')


class SampleRateTests(unittest.TestCase):
    def test_lrpt_and_legacy_sample_rates(self):
        for baud, rate in ((72000, 288000), (80000, 320000)):
            self.assertEqual(rates.find_samp_rate(str(baud), 'satnogs_lrpt.py'), rate)
            self.assertEqual(rates.find_samp_rate(str(baud), 'satnogs_fm.py'), 48000)
        self.assertEqual(rates.find_samp_rate('9600', 'satnogs_fsk.py'), 57600)
        self.assertEqual(rates.find_samp_rate('9600', 'satnogs_bpsk.py'), 76800)

    def test_source_syntax(self):
        for path in (*ADDONS.rglob('*.py'), *SCRIPTS.glob('satnogs-*'),
                     *ADDONS.rglob('*.sh')):
            if path.suffix == '.py':
                ast.parse(path.read_text(), filename=str(path))
            else:
                subprocess.run(['bash', '-n', path], check=True, timeout=2)
