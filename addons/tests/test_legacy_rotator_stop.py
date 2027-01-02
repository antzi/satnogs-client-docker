import importlib.util
import unittest
from pathlib import Path
from types import SimpleNamespace
p=Path(__file__).parents[1]/'patches'/'legacy-rotator-stop.py'
spec=importlib.util.spec_from_file_location('rot_stop',p);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
BASE='''class Observer:
    def poll_gnu_proc_status(self):
        self.tracker_freq.trackstop()
        self.tracker_rot.trackstop()
        self.finished=True
'''
class StopTest(unittest.TestCase):
    def test_fixed_antenna_finishes_and_rotator_still_stops(self):
        out=m.patch_source(BASE); self.assertEqual(m.patch_source(out),out);ns={};exec(out,ns);a=ns['Observer']();calls=[];a.tracker_freq=SimpleNamespace(trackstop=lambda:calls.append('freq'));a.tracker_rot=None;a.poll_gnu_proc_status();self.assertTrue(a.finished);self.assertEqual(calls,['freq']);a.tracker_rot=SimpleNamespace(trackstop=lambda:calls.append('rot'));a.poll_gnu_proc_status();self.assertEqual(calls,['freq','freq','rot'])
    def test_unknown_anchor_refuses(self):
        with self.assertRaises(ValueError):m.patch_source(BASE.replace('poll_gnu_proc_status','unexpected'))
