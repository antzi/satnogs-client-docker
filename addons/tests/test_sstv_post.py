"""Regression for observation-scoped publication and fail-open behavior."""
import argparse
import importlib.util
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location("sstv_decode", Path(__file__).parents[1]/"scripts/sstv_decode.py")
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)

class PostTest(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.args=argparse.Namespace(observation_id="123",timestamp="2026-12-31T21-36-41",script="satnogs_sstv_pd120_demod.py")
        self.raw=self.root/"receiving_satnogs_123_2026-12-31T21-36-41.out"
        self.raw.write_bytes(b"audio")
        self.legacy=self.root/"data_123_20261231T214326.019266Z.png"
        self.legacy.write_bytes(b"legacy")
        self.other=self.root/"data_456_20261231T214326.019266Z.png"
        self.other.write_bytes(b"unrelated")
        self.env=patch.dict(os.environ, {"SATNOGS_OUTPUT_PATH":str(self.root),"SSTV_DECODE_ENABLED":"true"})
        self.env.start(); self.addCleanup(self.env.stop)

    def fake_decode(self,cmd,**kwargs):
        Path(cmd[2],"frame-001.png").write_bytes(b"new VIS output")

    @patch.object(module.shutil,"which",return_value="/bin/decode")
    @patch.object(module,"audio_wav")
    def test_scoped_success(self, audio, which):
        with patch.object(module.subprocess,"run",side_effect=self.fake_decode):
            module.post(self.args)
        out=list(self.root.glob("data_123_*.png"))
        self.assertEqual(len(out),1)
        self.assertEqual(out[0].read_bytes(),b"new VIS output")
        archived=list((self.root/"sstv-legacy").rglob(self.legacy.name))
        self.assertEqual(len(archived),1)
        self.assertEqual(archived[0].read_bytes(),b"legacy")
        self.assertEqual(self.other.read_bytes(),b"unrelated")
        self.assertEqual(self.raw.read_bytes(),b"audio")

    @patch.object(module.shutil,"which",return_value="/bin/decode")
    @patch.object(module,"audio_wav")
    @patch.object(module.subprocess,"run")
    def test_no_result_retains_legacy(self, run, audio, which):
        module.post(self.args)
        self.assertEqual(self.legacy.read_bytes(),b"legacy")
        self.assertFalse((self.root/"sstv-legacy").exists())

    @patch.object(module.shutil,"which",return_value=None)
    def test_missing_decoder(self, which):
        module.post(self.args)
        self.assertEqual(self.legacy.read_bytes(),b"legacy")

    @patch.object(module.shutil,"which",return_value="/bin/decode")
    @patch.object(module,"audio_wav")
    def test_decoder_failure_never_changes_spool(self, audio, which):
        with patch.object(module.subprocess,"run",side_effect=module.subprocess.TimeoutExpired("decode",1)):
            with self.assertRaises(module.subprocess.TimeoutExpired):
                module.post(self.args)
        self.assertEqual(self.legacy.read_bytes(),b"legacy")
        self.assertEqual(self.other.read_bytes(),b"unrelated")

    def make_live(self, clean):
        import json
        stage=self.root/".sstv-live"/"123-2026-12-31T21-36-41"
        stage.mkdir(parents=True)
        (stage/"frame-001.png").write_bytes(b"complete live frame")
        (stage/"status.json").write_text(json.dumps({"clean":clean,"frames":1}))
        return stage

    @patch.object(module.shutil,"which",return_value="/bin/decode")
    @patch.object(module,"audio_wav")
    @patch.object(module.subprocess,"run")
    def test_complete_live_is_published_once_without_redecode(self, run, audio, which):
        stage=self.make_live(True)
        module.post(self.args)
        run.assert_not_called(); audio.assert_not_called()
        out=list(self.root.glob("data_123_*.png"))
        self.assertEqual(len(out),1);self.assertEqual(out[0].read_bytes(),b"complete live frame")
        self.assertTrue((stage/"published.json").is_file())
        self.assertFalse((stage/"frame-001.png").exists())
        module.post(self.args)
        self.assertEqual(list(self.root.glob("data_123_*.png")),out)

    @patch.object(module.shutil,"which",return_value="/bin/decode")
    @patch.object(module,"audio_wav")
    def test_failed_live_prefers_offline_without_duplicate(self,audio,which):
        self.make_live(False)
        with patch.object(module.subprocess,"run",side_effect=self.fake_decode):
            module.post(self.args)
        out=list(self.root.glob("data_123_*.png"));self.assertEqual(len(out),1)
        self.assertEqual(out[0].read_bytes(),b"new VIS output")

    @patch.object(module.shutil,"which",return_value="/bin/decode")
    @patch.object(module,"audio_wav")
    @patch.object(module.subprocess,"run")
    def test_failed_live_recovers_complete_frame_if_offline_empty(self,run,audio,which):
        self.make_live(False)
        module.post(self.args)
        out=list(self.root.glob("data_123_*.png"));self.assertEqual(len(out),1)
        self.assertEqual(out[0].read_bytes(),b"complete live frame")

    @patch.object(module.shutil,"which",return_value="/bin/decode")
    @patch.object(module,"audio_wav")
    def test_hyphenated_legacy_timestamp_is_archived(self,audio,which):
        legacy=self.root/"data_123_2026-12-31T214326.019266Z.png";legacy.write_bytes(b"legacy hyphenated")
        with patch.object(module.subprocess,"run",side_effect=self.fake_decode):module.post(self.args)
        self.assertEqual(len(list(self.root.glob("data_123_*.png"))),1)
        self.assertFalse(legacy.exists())

if __name__=="__main__":
    unittest.main()
