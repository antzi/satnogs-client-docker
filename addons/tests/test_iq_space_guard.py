"""Portable recorder tests; no receiver, Docker daemon, or station required."""
import errno
import importlib.util
import os
from pathlib import Path
import runpy
import shutil
from types import ModuleType
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('iq_space_guard', ROOT / 'scripts/iq_space_guard.py')
guard = importlib.util.module_from_spec(spec)
spec.loader.exec_module(guard)


def vfs(free):
    return SimpleNamespace(f_bavail=free // 4096, f_frsize=4096, f_bsize=4096)


class Socket:
    def __init__(self, packets, signal):
        self.packets = iter(packets)
        self.signal = signal
        self.reads = 0

    def poll(self, timeout):
        return True

    def recv(self):
        self.reads += 1
        data = next(self.packets)
        if data == b'end!':
            self.signal.received_signal = True
        return data


class IQGuardTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / 'iq_1_48000.raw'
        self.signal = SimpleNamespace(received_signal=False)
        self.reserve = 1024 * 1024
        self.marker = Path(self.temp.name) / 'incomplete'
        self.env = patch.dict(os.environ, IQ_MIN_FREE_MIB='1')
        self.env.start()
        self.marker_patch = patch.object(guard, 'status_path', return_value=self.marker)
        self.marker_patch.start()

    def tearDown(self):
        self.marker_patch.stop()
        self.env.stop()
        self.temp.cleanup()

    def test_exact_available_blocks_and_allocation_headroom(self):
        fs = vfs(self.reserve + 4096)
        self.assertTrue(guard.enough(fs, self.reserve, 4096))
        self.assertFalse(guard.enough(fs, self.reserve, 4097))
        self.assertFalse(guard.enough(vfs(self.reserve - 4096), self.reserve))

    def test_preflight_low_space_leaves_existing_file_untouched(self):
        self.path.write_bytes(b'old')
        socket = Socket([b'abcd'], self.signal)
        with patch.object(guard.os, 'statvfs', return_value=vfs(0)):
            self.assertFalse(guard.record_iq(self.path, socket, self.signal))
        self.assertEqual(socket.reads, 0)
        self.assertEqual(self.path.read_bytes(), b'old')
        self.assertTrue(self.marker.exists())

    def test_healthy_recording_normal_signal_clears_marker(self):
        socket = Socket([b'abcd', b'end!'], self.signal)
        with patch.object(guard.os, 'statvfs', return_value=vfs(self.reserve + 40960)), \
             patch.object(guard.os, 'fstatvfs', return_value=vfs(self.reserve + 40960)):
            self.assertTrue(guard.record_iq(self.path, socket, self.signal))
        self.assertEqual(self.path.read_bytes(), b'abcdend!')
        self.assertFalse(self.marker.exists())

    def test_runtime_threshold_stops_only_iq_no_more_packets(self):
        socket = Socket([b'abcd', b'end!'], self.signal)
        enough = vfs(self.reserve + 40960)
        # after open, loop check and first write; then second loop hits reserve.
        with patch.object(guard.os, 'statvfs', return_value=enough), \
             patch.object(guard.os, 'fstatvfs', side_effect=[enough,enough,enough,vfs(self.reserve-4096)]):
            self.assertFalse(guard.record_iq(self.path, socket, self.signal))
        self.assertEqual(socket.reads, 1)
        self.assertFalse(self.signal.received_signal)
        self.assertEqual(self.path.read_bytes(), b'abcd')
        self.assertTrue(self.marker.exists())

    def test_next_message_does_not_cross_floor(self):
        socket = Socket([b'abcd'], self.signal)
        with patch.object(guard.os, 'statvfs', return_value=vfs(self.reserve)), \
             patch.object(guard.os, 'fstatvfs', return_value=vfs(self.reserve)):
            self.assertFalse(guard.record_iq(self.path, socket, self.signal))
        self.assertEqual(self.path.stat().st_size, 0)
        self.assertTrue(self.marker.exists())

    def test_enospc_and_edquot_write_errors_return_normally(self):
        for error in (errno.ENOSPC, errno.EDQUOT):
            with self.subTest(error=error):
                socket = Socket([b'abcd'], self.signal)
                with patch.object(guard.os, 'statvfs', return_value=vfs(self.reserve + 40960)), \
                     patch.object(guard.os, 'fstatvfs', return_value=vfs(self.reserve + 40960)), \
                     patch.object(guard.os, 'write', side_effect=OSError(error, 'test')):
                    self.assertFalse(guard.record_iq(self.path, socket, self.signal))
                self.assertEqual(socket.reads, 1)
                self.assertFalse(self.signal.received_signal)
                self.assertTrue(self.marker.exists())

    def test_stat_failure_or_invalid_config_safe(self):
        socket = Socket([b'abcd'], self.signal)
        with patch.object(guard.os, 'statvfs', side_effect=OSError('unmounted')):
            self.assertFalse(guard.record_iq(self.path, socket, self.signal))
        with patch.dict(os.environ, IQ_MIN_FREE_MIB='not-a-number'):
            self.assertFalse(guard.record_iq(self.path, socket, self.signal))
        self.assertFalse(self.path.exists())
        self.assertEqual(socket.reads, 0)

    def test_refuse_symlink_and_hardlink(self):
        victim = Path(self.temp.name) / 'victim'
        victim.write_bytes(b'unrelated file')
        for link in (os.symlink, os.link):
            with self.subTest(link=link):
                self.path.unlink(missing_ok=True)
                link(victim, self.path)
                socket = Socket([b'abcd'], self.signal)
                with patch.object(guard.os, 'statvfs', return_value=vfs(self.reserve + 40960)):
                    self.assertFalse(guard.record_iq(self.path, socket, self.signal))
                self.assertEqual(victim.read_bytes(), b'unrelated file')
                self.assertEqual(socket.reads, 0)

    @unittest.skipUnless(shutil.which('zstd'), 'zstd absent')
    def test_guarded_compression_success_and_reserve_abort(self):
        data = bytes(range(256)) * 256
        self.path.write_bytes(data)
        with patch.object(guard.os, 'fstatvfs', return_value=vfs(self.reserve + 1024*1024)):
            self.assertTrue(guard.compress_iq(self.path))
        zst = self.path.with_name(self.path.name + '.zst')
        self.assertFalse(self.path.exists())
        self.assertEqual(subprocess.check_output(['zstd','-q','-d','-c',str(zst)]), data)
        zst.unlink()
        self.path.write_bytes(data)
        with patch.object(guard.os, 'fstatvfs',
                          side_effect=[vfs(self.reserve + 1024*1024), vfs(self.reserve)]):
            self.assertFalse(guard.compress_iq(self.path))
        self.assertEqual(self.path.read_bytes(), data)
        self.assertFalse(zst.exists())
        self.assertFalse(list(self.path.parent.glob('*.tmp')))

    @unittest.skipUnless(os.environ.get('SATNOGS_IQ_RECORDER_FIXTURE'),
                         'set SATNOGS_IQ_RECORDER_FIXTURE to an extracted 32ea408 recorder')
    def test_patched_real_recorder_entrypoint(self):
        fixture = Path(os.environ['SATNOGS_IQ_RECORDER_FIXTURE'])
        tree = Path(self.temp.name) / 'fixture'
        dispatcher = tree / 'usr/share/flowgraph_dispatcher'
        dispatcher.mkdir(parents=True)
        usrbin = tree / 'usr/bin'
        usrbin.mkdir(parents=True)
        recorder = dispatcher / 'zmq_iq_sub.py'
        shutil.copyfile(fixture, recorder)
        shutil.copyfile(ROOT/'scripts/iq_space_guard.py', usrbin/'iq_space_guard.py')
        subprocess.run([sys.executable, str(ROOT/'patches/iq-space-guard.py'), str(tree)],
                       check=True)
        # Actual source entry point, with only external ZMQ helpers and OS
        # storage counters substituted. Ensure socket cleanup is reached.
        socket = Socket([b'abcd', b'end!'], self.signal)
        socket.close = lambda: setattr(socket, 'closed', True)
        ctx = SimpleNamespace(terminated=False)
        ctx.term = lambda: setattr(ctx, 'terminated', True)
        def mod(name, **attrs):
            m = ModuleType(name)
            m.__dict__.update(attrs)
            return m
        helpers = 'zmq_subs.helper_functions.'
        modules = {
            'iq_space_guard': guard,
            helpers+'zmq_create_context': mod('ctx',open_sub_socket=lambda *a:(ctx,socket)),
            helpers+'parsers': mod('parsers',
                prefix_path_parser=lambda: SimpleNamespace(parse_known_args=lambda: [
                    SimpleNamespace(iq_file_path=str(self.path.with_suffix('')),iq_file_no_suffix='True')]),
                zmq_uri_parser=lambda: SimpleNamespace(parse_known_args=lambda: [
                    SimpleNamespace(zmq_dump_host='127.0.0.1',zmq_dump_port=1)])),
            helpers+'date_helpers': mod('dates',get_current_utc_time_str=lambda:'test'),
            helpers+'signal_handler': mod('signal',SignalHandler=lambda:self.signal),
        }
        self.signal.handle = lambda *a: None
        high = vfs(self.reserve + 40960)
        with patch.dict(sys.modules, modules), patch('signal.signal'), \
             patch.object(guard.os, 'statvfs', return_value=high), \
             patch.object(guard.os, 'fstatvfs', side_effect=[high,high,high,vfs(0)]):
            runpy.run_path(str(recorder),run_name='__main__')
        self.assertTrue(socket.closed)
        self.assertTrue(ctx.terminated)
        self.assertEqual(self.path.read_bytes(), b'abcd')
        self.assertEqual(socket.reads, 1)
        self.assertTrue(self.marker.exists())
        self.assertFalse(self.signal.received_signal)

    def test_partial_capture_is_not_compressed(self):
        self.path.write_bytes(b'saved partial')
        self.marker.touch()
        self.assertFalse(guard.compress_iq(self.path))
        self.assertEqual(self.path.read_bytes(), b'saved partial')

    def test_rename_hook_never_relabels_missing_observation(self):
        legacy = Path(self.temp.name) / 'iq_cs16_old.raw'
        legacy.write_bytes(b'old observation')
        env = dict(os.environ, ENABLE_IQ_DUMP='True', IQ_DUMP_RENAME='True',
                   IQ_DUMP_FILENAME=str(Path(self.temp.name) / 'iq'), IQ_DUMP_COMPRESS='True',
                   PATH=f'{ROOT}/scripts:'+os.environ['PATH'])
        result = subprocess.run(['bash', str(ROOT/'scripts/iq_dump_rename.sh'),
            '1', 'freq', 'tle', 'timestamp', '0', 'satnogs_fm.py'],
            env=env, capture_output=True)
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual(legacy.read_bytes(), b'old observation')
        self.assertFalse(self.path.exists())


if __name__ == '__main__':
    unittest.main()
