"""Synthetic BARES grant tests; no project endpoint, token, identity or RF."""
import ast
import copy
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

ADDONS = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('capture_policy', ADDONS / 'bares/capture_policy.py')
POLICY = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(POLICY)
FIXTURE = os.getenv('SATNOGS_BASE_FIXTURE')
STATION = 123
OBS = '42'
BOOT = 'synthetic-boot'
WALL = 1000000
BOOT_TIME = 1000


def grant_policy(rate=66560):
    return dict(schema_version=1, station_id=STATION, policy_ttl_s=180,
                start_tolerance_s=120, boot_id=BOOT, fetched_boottime=BOOT_TIME-10,
                valid_until_boottime=BOOT_TIME+170, server_time=WALL-10,
                observations={OBS: dict(starts_at=WALL-1, ends_at=WALL+400, sample_rate=rate)})


def auth(policy, **kwargs):
    values = dict(station_id=STATION, observation_id=OBS, observation_end=WALL+400,
                  boot_id=BOOT, now_boot=BOOT_TIME, now_wall=WALL)
    values.update(kwargs)
    return POLICY.authorized_grant(policy, **values)


class PolicyTests(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = Path(t.name)
        self.prefix = str(self.root / 'iq')
        self.policy_path = self.root / 'policy.json'
        self.policy_path.write_text(json.dumps(grant_policy()))
        self.logger = Mock()
        self.fg = SimpleNamespace(script='flowgraph_dispatcher', parameters={'enable-iq-dump':'1','iq-file-no-suffix':True})
        self.env = patch.dict(os.environ, {'BARES_CAPTURE_POLICY_ENABLED':'true', 'BARES_CAPTURE_POLICY_PATH':str(self.policy_path),'IQ_MIN_FREE_MIB':'4096'})
        self.env.start()
        self.addCleanup(self.env.stop)

    def configure(self, rate=66560, script='satnogs_sstv_pd120_demod.py', local=True, free=10*1024**3, **kwargs):
        args = dict(station_id=STATION, observation_id=OBS, observation_end=datetime.fromtimestamp(WALL+400, timezone.utc),
                    script_name=script, actual_rate=rate, iq_prefix=self.prefix, local_iq_enabled=local, logger=self.logger)
        args.update(kwargs)
        with patch.object(POLICY, '_available', return_value=free), \
             patch.object(POLICY.time, 'clock_gettime', return_value=BOOT_TIME), \
             patch.object(POLICY.time, 'time', return_value=WALL), \
             patch.object(POLICY.Path, 'read_text', return_value=BOOT):
            return POLICY.configure_capture(self.fg, **args)

    def assert_disabled(self):
        self.assertEqual(self.fg.parameters['enable-iq-dump'], '0')
        self.assertNotIn('iq-file-no-suffix', self.fg.parameters)

    def test_exact_grant(self):
        self.assertEqual(auth(grant_policy())['sample_rate'],66560)

    def test_invalid_or_expired_identity(self):
        for mutate in (
            lambda p: p.update(station_id=STATION+1), lambda p: p.update(boot_id='other'),
            lambda p: p.update(schema_version=True),lambda p: p.update(policy_ttl_s=180.0),
            lambda p: p.update(valid_until_boottime=BOOT_TIME), lambda p: p.update(policy_ttl_s=900),
            lambda p: p.update(server_time=WALL-200),lambda p: p.update(fetched_boottime=BOOT_TIME+1,valid_until_boottime=BOOT_TIME+181),
            lambda p: p.update(observations={}), lambda p: p['observations'][OBS].update(sample_rate=0),
            lambda p: p['observations'][OBS].update(sample_rate=True), lambda p: p['observations'][OBS].update(ends_at=WALL+2000),
            lambda p: p['observations'][OBS].update(starts_at=WALL-300), lambda p:p['observations'][OBS].update(extra=True),
        ):
            with self.subTest(mutate=mutate):
                p=grant_policy();mutate(p)
                with self.assertRaises(ValueError):auth(p)
        for kwargs in (dict(observation_id='bad'),dict(observation_end=WALL+500),dict(station_id=True),
                       dict(now_boot=BOOT_TIME+180),dict(now_wall=WALL+61)):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):auth(grant_policy(),**kwargs)

    def test_load_no_symlink_fifo_duplicate_or_oversize(self):
        self.assertEqual(POLICY.load_policy(self.policy_path)['station_id'],STATION)
        link=self.root/'link';link.symlink_to(self.policy_path)
        with self.assertRaises(OSError):POLICY.load_policy(link)
        fifo=self.root/'fifo';os.mkfifo(fifo)
        with self.assertRaises(ValueError):POLICY.load_policy(fifo)
        self.policy_path.write_text('{"a":1,"a":2}')
        with self.assertRaises(ValueError):POLICY.load_policy(self.policy_path)
        self.policy_path.write_bytes(b' '*65537)
        with self.assertRaises(ValueError):POLICY.load_policy(self.policy_path)

    def test_dispatcher_exact_stems_for_supported_rates(self):
        for rate, script in ((48000,'satnogs_fm.py'),(38400,'satnogs_fsk_ax25.py'),
                             (66560,'satnogs_sstv_pd120_demod.py'),(288000,'satnogs_lrpt.py'),(320000,'satnogs_lrpt.py')):
            with self.subTest(rate=rate):
                self.policy_path.write_text(json.dumps(grant_policy(rate)))
                self.assertIs(self.configure(rate,script),True)
                self.assertEqual(self.fg.parameters['iq-file-path'],f'{self.prefix}_{OBS}_{rate}')
                self.assertIs(self.fg.parameters['iq-file-no-suffix'],True)
                self.assertEqual(self.fg.parameters['enable-iq-dump'],'1')

    def test_policy_disabled_preserves_generic_capture(self):
        initial=copy.deepcopy(self.fg.parameters)
        with patch.dict(os.environ, BARES_CAPTURE_POLICY_ENABLED='false'):
            self.assertIsNone(self.configure())
        self.assertEqual(self.fg.parameters,initial)

    def test_missing_grant_low_space_rate_mismatch_local_veto(self):
        for kwargs in (dict(free=3*1024**3),dict(rate=48000),dict(local=False),dict(script='satnogs_cw_decoder.py'),
                       dict(observation_id='1234'),dict(iq_prefix='relative'),dict(iq_prefix=self.prefix+'.raw')):
            with self.subTest(kwargs=kwargs):
                self.assertIs(self.configure(**kwargs),False);self.assert_disabled()
        self.policy_path.unlink()
        self.assertIs(self.configure(),False);self.assert_disabled()

    def test_config_error_and_collision(self):
        with patch.dict(os.environ, BARES_CAPTURE_POLICY_ENABLED='typo'):
            self.assertIs(self.configure(),False);self.assert_disabled()
        with patch.dict(os.environ, IQ_MIN_FREE_MIB='0'):
            self.assertIs(self.configure(),False);self.assert_disabled()
        with patch.dict(os.environ, IQ_MIN_FREE_MIB='9000'):
            self.assertIs(self.configure(free=8*1024**3),False);self.assert_disabled()
        target=Path(f'{self.prefix}_{OBS}_66560.raw');target.write_bytes(b'original')
        self.assertIs(self.configure(),False);self.assert_disabled();self.assertEqual(target.read_bytes(),b'original')
        target.unlink();target.symlink_to(self.root/'does-not-exist')
        self.assertIs(self.configure(),False);self.assert_disabled()

    def test_legacy_direct_receiver_not_silently_modified(self):
        self.fg.script='satnogs_fsk.py'
        self.assertIs(self.configure(),False);self.assert_disabled()


@unittest.skipUnless(FIXTURE,'set SATNOGS_BASE_FIXTURE to exact unpatched generic base fixture')
class InstalledAdapterTests(unittest.TestCase):
    def test_install_against_real_generic_patches_and_exclusive_open(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)/'root';shutil.copytree(FIXTURE,root,symlinks=True)
            bin_dir=root/'usr/bin';shutil.copyfile(ADDONS/'scripts/iq_space_guard.py',bin_dir/'iq_space_guard.py')
            for name in ('observer-readiness.py','lrpt-flowgraph.py','lrpt-client.py','iq-space-guard.py'):
                subprocess.run([sys.executable,str(ADDONS/'patches'/name),str(root)],check=True,capture_output=True,timeout=10)
            (sitepkg,)=root.glob('opt/pipx/venvs/satnogs-client/lib/python*/site-packages/satnogsclient')
            observer=sitepkg/'observer/observer.py'; original=observer.read_text()
            folder=root/'usr/share/flowgraph_dispatcher';guard=folder/'iq_space_guard.py'; original_guard=guard.read_text()
            subprocess.run([sys.executable,str(ADDONS/'bares/install.py'),str(root)],check=True,capture_output=True,timeout=10)
            new=observer.read_text();self.assertIn('configure_capture(flowgraph, settings.SATNOGS_STATION_ID',new)
            self.assertLess(new.index('configure_capture(flowgraph,'),new.index('flowgraph.enabled = True'))
            self.assertIn('iq_sampling_rate = find_sample_rate',new)
            self.assertIn('from satnogsclient.observer.bares_capture_policy import configure_capture',new)
            # Generic guard keeps its real write/stop/compress functions byte-for-byte;
            # BARES only changes safe_open and adds a policy import.
            old_ast=ast.parse(original_guard);new_ast=ast.parse(guard.read_text())
            for n in ('write_message','record_iq','compress_iq','enough'):
                a=next(x for x in old_ast.body if getattr(x,'name','')==n)
                b=next(x for x in new_ast.body if getattr(x,'name','')==n)
                self.assertEqual(ast.dump(a),ast.dump(b))
            with patch.dict(sys.modules,bares_capture_policy=POLICY):
                spec=importlib.util.spec_from_file_location('guard_bares',guard)
                g=importlib.util.module_from_spec(spec);spec.loader.exec_module(g)
            path=Path(d)/'iq.raw';path.write_bytes(b'existing')
            with patch.dict(os.environ,BARES_CAPTURE_POLICY_ENABLED='true'):
                with self.assertRaises(FileExistsError):g.safe_open(path)
                self.assertEqual(path.read_bytes(),b'existing')
                newfile=Path(d)/'new.raw';fd=g.safe_open(newfile);os.close(fd);self.assertTrue(newfile.is_file())
            with patch.dict(os.environ,BARES_CAPTURE_POLICY_ENABLED='false'):
                fd=g.safe_open(path);os.close(fd);self.assertEqual(path.read_bytes(),b'existing')
            # Applying twice must fail rather than quietly install inconsistent code.
            with self.assertRaises(subprocess.CalledProcessError):
                subprocess.run([sys.executable,str(ADDONS/'bares/install.py'),str(root)],check=True,capture_output=True,timeout=10)


if __name__ == '__main__':
    unittest.main()
