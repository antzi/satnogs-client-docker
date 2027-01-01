"""Exercise build-time patches against files copied out of a SatNOGS base image."""

import argparse
import ast
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from test_addons import ADDONS, load


FIXTURE = os.environ.get('SATNOGS_BASE_FIXTURE')


def definitions(path, names, context=None):
    tree = ast.parse(path.read_text())
    tree.body = [node for node in tree.body if getattr(node, 'name', None) in names]
    namespace = {} if context is None else context
    exec(compile(tree, str(path), 'exec'), namespace)
    return namespace


@unittest.skipUnless(FIXTURE, 'set SATNOGS_BASE_FIXTURE to an unpatched image file tree')
class ImagePatchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temporary = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temporary.cleanup)
        cls.root = Path(temporary.name) / 'root'
        shutil.copytree(FIXTURE, cls.root, symlinks=True)
        cls.bin = cls.root / 'usr/bin'
        cls.dispatcher_dir = cls.root / 'usr/share/flowgraph_dispatcher'
        cls.fm = cls.bin / 'satnogs_fm.py'
        cls.fm_before = cls.fm.read_bytes()
        cls.lrpt = cls.bin / 'satnogs_lrpt.py'
        (cls.client,) = cls.root.glob('opt/pipx/venvs/satnogs-client/lib/python*/site-packages/satnogsclient')
        shutil.copyfile(ADDONS / 'scripts/iq_space_guard.py', cls.bin / 'iq_space_guard.py')
        for name in ('observer-readiness.py', 'lrpt-flowgraph.py', 'lrpt-client.py', 'iq-space-guard.py',
                     'rotator-aware-pinpoint.py'):
            subprocess.run([sys.executable, ADDONS / 'patches' / name, cls.root], check=True,
                           timeout=5, capture_output=True)
        cls.dispatcher = load('dispatcher', cls.dispatcher_dir / 'flowgraph_dispatcher.py')
        cls.rates = definitions(cls.client / 'radio/grsat.py', {'find_sample_rate', 'find_decimation'})

    def dispatch(self, mode, baud, iq=True, prefix='/tmp/iq', no_suffix=False):
        args = [f'--mode={mode}', f'--baud={baud}', f'--enable-iq-dump={int(iq)}',
                f'--iq-file-path={prefix}', f'--iq-file-no-suffix={no_suffix}']
        return self.dispatcher.FlowgraphDispatcher(self.dispatcher.client_argument_parser().parse_args(args))

    def test_lrpt_routes_baudrate_and_filenames(self):
        flowgraph = self.client / 'radio/flowgraphs.py'
        settings = SimpleNamespace(ENABLE_IQ_DUMP=True, IQ_DUMP_FILENAME='/tmp/iq',
                                   IQ_DUMP_RENAME=True)
        attributes = {node.attr for node in ast.walk(ast.parse(flowgraph.read_text()))
                      if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name)
                      and node.value.id == 'client_settings'}
        for attribute in attributes.difference(vars(settings)):
            setattr(settings, attribute, None)
        client = definitions(flowgraph, {'Flowgraph'}, {'client_settings': settings,
                             'DISPATCHER_SCRIPT_NAME': 'flowgraph_dispatcher'})
        for baud, rate in ((72000, 288000), (80000, 320000)):
            with self.subTest(baud=baud):
                self.assertEqual(self.rates['find_sample_rate'](str(baud), 'satnogs_lrpt.py'), rate)
                params = client['Flowgraph']('driver=null', 2e6, 137e6, 'LRPT', baud,
                                             dict(audio='audio', waterfall='wf', decoded='data'),
                                             observation_id=25, iq_sampling_rate=rate).parameters
                self.assertEqual(params['iq-file-path'], f'/tmp/iq_25_{rate}')
                dispatcher = self.dispatch('LRPT', params['baud'], prefix=params['iq-file-path'],
                                           no_suffix=params['iq-file-no-suffix'])
                self.assertEqual(dispatcher.flowgraph_script, 'satnogs_lrpt.py')
                self.assertEqual(dispatcher.parameters['baudrate'], str(baud))
                self.assertNotIn('iq-file-no-suffix', dispatcher.parameters)
                self.assertIs(dispatcher.zmq_iq_parameters['iq-file-no-suffix'], True)

    def test_legacy_modes_and_executable_permissions(self):
        self.assertEqual(self.fm.read_bytes(), self.fm_before)
        for mode, name in (('FM', 'satnogs_fm.py'), ('FSK', 'satnogs_fsk_ax25.py'),
                           ('BPSK', 'satnogs_bpsk.py'), ('APT', 'satnogs_noaa_apt_decoder.py')):
            with self.subTest(mode=mode):
                d = self.dispatch(mode, 80000)
                self.assertEqual(d.flowgraph_script, name)
                self.assertEqual(d.parameters.get('baudrate'), '80000' if mode in ('FSK', 'BPSK') else None)
        for executable in (self.bin / 'flowgraph_dispatcher', *self.bin.glob('satnogs_*.py')):
            self.assertEqual(stat.S_IMODE(executable.stat().st_mode), 0o755)

    def test_iq_disabled_does_not_start_subscriber(self):
        dispatcher = self.dispatch('LRPT', 72000, iq=False)
        with patch.object(self.dispatcher.subprocess, 'Popen') as popen:
            dispatcher.run()
        executables = [call.args[0][0] for call in popen.call_args_list]
        self.assertEqual(executables, [self.dispatcher.ZMQ_AUDIO_SUB_SCRIPT_NAME, 'satnogs_lrpt.py'])
        dispatcher.flowgraph_process = None
        dispatcher.zmq_audio_sub_process = None

    def test_wideband_wiring_and_cs16_converter(self):
        source = self.lrpt.read_text()
        for sink in ('network_udp_sink_1', 'satnogs_waterfall_sink_0',
                     'blocks_complex_to_interleaved_short_0_0'):
            self.assertIn(f'self.connect((self.satnogs_doppler_compensation_1, 0), (self.{sink}, 0))', source)
        self.assertIn('lrpt_samp_rate = 4 * baudrate', source)
        self.assertIn('samp_rate_rx, rx_freq, lo_offset, lrpt_samp_rate, 1)', source)
        self.assertIn('satnogs.waterfall_sink(lrpt_samp_rate,', source)
        converter = 'blocks.complex_to_interleaved_short(True,16384.0)'
        self.assertIn(converter, source)
        self.assertIn(converter, self.fm_before.decode())

    def test_subscriber_writes_interleaved_samples_verbatim(self):
        subscriber = self.dispatcher_dir / 'zmq_iq_sub.py'
        parser_file = self.dispatcher_dir / 'zmq_subs/helper_functions/parsers.py'
        parsers = definitions(parser_file, {'prefix_path_parser', 'zmq_uri_parser'},
                              {'argparse': argparse, 'ArgumentParser': argparse.ArgumentParser})
        sample_data = b'\x01\x00\xff\xff\x00\x80\xff\x7f'
        signal_handler = SimpleNamespace(received_signal=False, handle=Mock())
        socket = Mock()
        socket.recv.return_value = sample_data

        def poll(_):
            if socket.recv.called:
                signal_handler.received_signal = True
                return False
            return True

        socket.poll.side_effect = poll
        guard = load('iq_space_guard', self.dispatcher_dir / 'iq_space_guard.py')
        main = definitions(subscriber, {'main'}, dict(parsers, open_sub_socket=Mock(return_value=(Mock(), socket)),
                           SignalHandler=lambda: signal_handler, signal=Mock(), record_iq=guard.record_iq))['main']
        with tempfile.TemporaryDirectory() as directory:
            file = Path(directory) / 'iq_25_288000.raw'
            with patch.object(sys, 'argv', [str(subscriber), f'--iq-file-path={file.with_suffix("")}',
                                           '--iq-file-no-suffix=True']), \
                 patch.dict(os.environ, IQ_MIN_FREE_MIB='1'):
                main()
            self.assertEqual(file.read_bytes(), sample_data)

    def test_observer_aborts_before_entering_any_observation_hook(self):
        path = self.client / 'observer/observer.py'
        tree = ast.parse(path.read_text())
        observer = next(node for node in tree.body if getattr(node, 'name', None) == 'Observer')
        method = next(node for node in observer.body if getattr(node, 'name', None) == 'observe')
        failed = subprocess.CalledProcessError(1, 'check-sdr.sh')
        commands = SimpleNamespace(run=Mock(side_effect=failed), call=Mock(),
                                   SubprocessError=subprocess.SubprocessError)
        logger = Mock()
        namespace = {'LOGGER': logger, 'subprocess': commands}
        exec(compile(ast.Module(body=[method], type_ignores=[]), str(path), 'exec'), namespace)
        radio = SimpleNamespace(mode='FM', observation_id=970, rx_device='driver=sdrplay,serial=42',
                                run_rot=Mock(), run_rig=Mock())
        namespace['observe'](radio)
        commands.run.assert_called_once_with(['check-sdr.sh', '--observation', radio.rx_device],
                                             check=True, timeout=36)
        commands.call.assert_not_called()
        radio.run_rot.assert_not_called()
        radio.run_rig.assert_not_called()
        self.assertIn('aborted', logger.error.call_args.args[0])
