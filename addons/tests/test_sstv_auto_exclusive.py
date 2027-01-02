"""Legacy sink selection; no RF device required."""
import ast
import importlib.util
import io
from pathlib import Path
from types import SimpleNamespace
import unittest
from contextlib import redirect_stderr

spec = importlib.util.spec_from_file_location('patcher', Path(__file__).parents[1] / 'patches/sstv-auto-exclusive.py')
patcher = importlib.util.module_from_spec(spec); spec.loader.exec_module(patcher)
SRC='''from gnuradio import analog
class Test:
    def run(self, decoded_data_file_path):
        self.satnogs_sstv_pd120_sink_0 = satnogs.sstv_pd120_sink(decoded_data_file_path)
        self.connect((self.rational_resampler_xxx_0, 0), (self.satnogs_sstv_pd120_sink_0, 0))
        self.rational_resampler_xxx_0 = filter.rational_resampler_fff(1, 1)
'''

class ExclusiveTest(unittest.TestCase):
    def choose(self, enabled, binary):
        tree = ast.parse(patcher.patch_source(SRC))
        run = tree.body[-1].body[0]
        code = compile(ast.Module(body=[run.body[0]], type_ignores=[]), '<sink-choice>', 'exec')
        obj=SimpleNamespace()
        env={'self':obj,'decoded_data_file_path':'data_123', 'blocks':SimpleNamespace(null_sink=lambda n:('null',n)), 'gr':SimpleNamespace(sizeof_float=4),'satnogs':SimpleNamespace(sstv_pd120_sink=lambda p:('legacy',p)), '_sstv_auto_os':SimpleNamespace(getenv=lambda k,d: enabled), '_sstv_auto_shutil':SimpleNamespace(which=lambda n: binary), 'sys':SimpleNamespace(stderr=io.StringIO())}
        exec(code,env)
        return obj.satnogs_sstv_pd120_sink_0
    def test_auto_uses_null(self):
        self.assertEqual(self.choose('true','/bin/native'),('null',4))
    def test_disabled_retains_legacy(self):
        self.assertEqual(self.choose('false','/bin/native'),('legacy','data_123'))
    def test_missing_native_retains_legacy(self):
        self.assertEqual(self.choose('true',None),('legacy','data_123'))
    def test_idempotent(self):
        x=patcher.patch_source(SRC);self.assertEqual(patcher.patch_source(x),x)
    def test_bad_anchor_refuses(self):
        with self.assertRaises(ValueError):patcher.patch_source(SRC.replace('sstv_pd120_sink(decoded_data_file_path)','legacy_sink(decoded_data_file_path)'))
    def test_connections_unchanged(self):
        x=patcher.patch_source(SRC)
        self.assertIn('self.connect((self.rational_resampler_xxx_0, 0), (self.satnogs_sstv_pd120_sink_0, 0))',x)
    def test_no_partial_patch(self):
        with self.assertRaises(ValueError):patcher.patch_source(SRC+'\n'+patcher.MARKER+'\n')
if __name__=='__main__':unittest.main()
