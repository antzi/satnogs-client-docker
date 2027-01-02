"""Ensure streaming patch affects only old SSTV DSP chain and adds audio tap."""
import importlib.util
from pathlib import Path
import unittest
P=Path(__file__).parents[1]/'patches'
def load(name):
    spec=importlib.util.spec_from_file_location(name,P/f'{name}.py');m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m
old=load('sstv-auto-exclusive');new=load('sstv-live-flowgraph')
BASE='from gnuradio import analog\nclass Test:\n    def run(self, decoded_data_file_path):\n'+old.SINK_ANCHOR+'        self.rational_resampler_xxx_0 = filter.rational_resampler_fff(1,1)\n'+new.AUDIO+''.join(new.LEGACY)+'        self.connect((self.pfb_arb_resampler_xxx_0, 0), (self.satnogs_ogg_encoder_0, 0))\n'
class FlowgraphTest(unittest.TestCase):
    def test_patch_preserves_normal_audio_and_guards_all_legacy_connections(self):
        src=new.patch_source(old.patch_source(BASE))
        self.assertIn('self.connect((self.pfb_arb_resampler_xxx_0, 0), (self.satnogs_ogg_encoder_0, 0))',src)
        self.assertIn(new.LIVE_CONNECTIONS,src)
        for line in new.LEGACY:self.assertIn('        if not self._sstv_auto_enabled:\n    '+line,src)
        self.assertEqual(new.patch_source(src),src)
        self.assertEqual(old.patch_source(src),src)
    def test_unknown_graph_refuses_patch(self):
        with self.assertRaises(ValueError):new.patch_source(old.patch_source(BASE).replace(new.LEGACY[0],''))
if __name__=='__main__':unittest.main()
