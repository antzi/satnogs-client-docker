"""Run the real patched observer with the pinned image's Python environment."""

import os
import subprocess
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from test_addons import SCRIPTS


@unittest.skipUnless(os.environ.get('SATNOGS_OBSERVER_INTEGRATION'),
                     'run with the pinned image venv and patched client')
class ObserverRuntimeTests(unittest.TestCase):
    def setUp(self):
        from satnogsclient.observer import observer
        self.module = observer
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.work = Path(temporary.name)
        self.calls = self.work / 'calls'
        self.online = self.work / 'online'
        self.online.touch()
        for name in ('bandscan.sh', 'direwolf.sh', 'sdrplay-ready.py'):
            script = self.work / name
            script.write_text('''#!/bin/sh
printf '%s %s\n' "${0##*/}" "$*" >> "$CALLS"
case ${0##*/} in
  bandscan.sh) test ! -f "$AUX_BLOCKED" ;;
  sdrplay-ready.py) test -f "$RECEIVER_ONLINE" ;;
esac
''')
            script.chmod(0o755)
        self.mock(patch.dict(os.environ, dict(
            PATH=f'{self.work}:{SCRIPTS}:{os.environ["PATH"]}', CALLS=str(self.calls),
            AUX_BLOCKED=str(self.work / 'aux-blocked'), RECEIVER_ONLINE=str(self.online),
            PRESERVE_TEST_SETTING='unchanged', SATNOGS_SOAPY_RX_DEVICE='unselected')))
        self.gate = Mock(wraps=subprocess.run)
        self.hook = Mock(return_value=0)
        self.mock(patch.object(observer, 'subprocess', SimpleNamespace(
            run=self.gate, call=self.hook, SubprocessError=subprocess.SubprocessError)))
        self.popen = Mock()
        self.popen.return_value.poll.return_value = 0
        self.popen.return_value.communicate.return_value = (b'{"version": "synthetic"}', b'')
        self.popen.return_value.returncode = 0
        self.mock(patch.object(observer.flowgraphs, 'subprocess', SimpleNamespace(Popen=self.popen, PIPE=subprocess.PIPE)))
        self.mock(patch.multiple(observer.settings,
                                 SATNOGS_SOAPY_RX_DEVICE='130-150:driver=sdrplay,serial=42 430-450:driver=rtlsdr',
                                 SATNOGS_PRE_OBSERVATION_SCRIPT='test-hook {{ID}} {{BAUD}} {{SCRIPT_NAME}}',
                                 SATNOGS_POST_OBSERVATION_SCRIPT=None, SATNOGS_OUTPUT_PATH=temporary.name,
                                 SATNOGS_RX_SAMP_RATE='2000000', SATNOGS_ROT_ENABLED=True,
                                 GR_SATELLITES_ENABLED=True, ARTIFACTS_ENABLED=False))
        self.mock(patch.object(observer, 'observer_from_dict'))
        self.mock(patch.object(observer, 'satellite_from_dict'))
        self.mock(patch.object(observer, 'sleep'))
        self.mock(patch.object(observer.requests, 'put'))

    def mock(self, patcher):
        self.addCleanup(patcher.stop)
        return patcher.start()

    def receiver(self, frequency=137_900_000, mode='FM', baud=0, obs_id=23):
        radio = self.module.Observer()
        self.assertTrue(radio.setup(obs_id, {'tle0': 'TEST'}, 59051,
                                    datetime.now(timezone.utc) + timedelta(seconds=30),
                                    frequency, mode, baud))
        self.mock(patch.object(radio, 'run_rot'))
        self.mock(patch.object(radio, 'run_rig'))
        self.mock(patch.object(radio, 'run_gr_satellites'))
        return radio

    def assert_started(self, radio):
        radio.run_rot.assert_called_once()
        radio.run_rig.assert_called_once()
        command = self.popen.call_args_list[0].args[0]
        self.assertEqual(command[0], 'flowgraph_dispatcher')
        self.assertIn(f'--soapy-rx-device={radio.rx_device}', command)
        self.assertIn(f'--mode={radio.mode}', command)
        return command

    def assert_not_started(self, radio):
        self.hook.assert_not_called()
        self.popen.assert_not_called()
        radio.run_rig.assert_not_called()
        radio.run_rot.assert_not_called()
        radio.run_gr_satellites.assert_not_called()

    def test_successful_sdrplay_observation_forwards_selected_device_and_environment(self):
        radio = self.receiver(mode='LRPT', baud='72000.0')
        radio.observe()
        self.assertIn('--baud=72000', self.assert_started(radio))
        radio.run_gr_satellites.assert_not_called()
        self.gate.assert_called_once_with(['check-sdr.sh', '--observation', radio.rx_device],
                                          check=True, timeout=36)
        hook = self.hook.call_args
        self.assertEqual(hook.args[0], ['test-hook', '23', '72000', 'satnogs_lrpt.py'])
        self.assertEqual(hook.kwargs['env']['SATNOGS_SOAPY_RX_DEVICE'], radio.rx_device)
        self.assertEqual(hook.kwargs['env']['SATNOGS_RECEIVER_PRECHECKED'], '1')
        self.assertEqual(hook.kwargs['env']['PRESERVE_TEST_SETTING'], 'unchanged')
        self.assertIn('sdrplay-ready.py driver=sdrplay,serial=42', self.calls.read_text())

    def test_successful_non_sdrplay_observation(self):
        radio = self.receiver(frequency=437_000_000, mode='FSK', baud=9600)
        radio.observe()
        self.assert_started(radio)
        radio.run_gr_satellites.assert_called_once()
        self.assertEqual(self.calls.read_text().splitlines(), ['bandscan.sh stop', 'direwolf.sh stop'])

    def test_fixed_antenna_observation_starts_rig_not_rotator(self):
        radio = self.receiver(mode='LRPT', baud='72000.0')
        with patch.object(self.module.settings, 'SATNOGS_ROT_ENABLED', False):
            radio.observe()
        radio.run_rot.assert_not_called()
        radio.run_rig.assert_called_once()
        self.assertIn('--baud=72000', self.popen.call_args_list[0].args[0])

    def test_expiration_during_readiness(self):
        radio = self.receiver()

        def expire(*args, **kwargs):
            result = subprocess.run(*args, **kwargs)
            radio.observation_end = datetime.now(timezone.utc) - timedelta(seconds=1)
            return result

        self.gate.side_effect = expire
        with self.assertLogs(self.module.LOGGER, 'ERROR') as logs:
            radio.observe()
        self.assertIn('ended before receiver readiness', logs.output[0])
        self.assert_not_started(radio)

    def test_invalid_lrpt_baudrate(self):
        for baud in (None, 0, 'not-a-rate', 'inf', 72000.5):
            with self.subTest(baud=baud):
                radio = self.receiver(mode='LRPT', baud=baud)
                with self.assertLogs(self.module.LOGGER, 'ERROR') as logs:
                    radio.observe()
                self.assertIn('invalid LRPT symbol rate', logs.output[0])
                self.gate.assert_not_called()
                self.assert_not_started(radio)

    def test_auxiliary_failure_blocks_non_sdrplay_observation(self):
        (self.work / 'aux-blocked').touch()
        radio = self.receiver(frequency=437_000_000)
        with self.assertLogs(self.module.LOGGER, 'ERROR') as logs:
            radio.observe()
        self.assertIn('aborted during receiver readiness', logs.output[0])
        self.assertEqual(self.calls.read_text().splitlines(), ['bandscan.sh stop', 'direwolf.sh stop'])
        self.assert_not_started(radio)

    def test_observation_starts_after_receiver_recovers(self):
        self.online.unlink()
        first = self.receiver()
        with self.assertLogs(self.module.LOGGER, 'ERROR'):
            first.observe()
        self.assert_not_started(first)
        self.online.touch()
        following = self.receiver(obs_id=24)
        following.observe()
        self.assert_started(following)
