import json
import os
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

from test_addons import SCRIPTS


class DecoderStartupTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.work = Path(work.name)
        self.env = dict(os.environ, PATH=f'{self.work}:{SCRIPTS}:{os.environ["PATH"]}',
                        SATNOGS_APP_PATH=work.name, SATNOGS_OUTPUT_PATH=work.name,
                        SATNOGS_STATION_ID='42', UDP_DUMP_HOST='127.0.0.1',
                        UDP_DUMP_PORT='36000', UDP_READ_PORT2='', GRSAT_APP='gr_satellites',
                        METEOR_NORAD='59051', SATDUMP_ENABLE='False', GPIO_ENABLE='False',
                        SATNOGS_RECEIVER_PRECHECKED='1', LAUNCH_LOG=work.name)
        for name in ('gr_satellites', 'udp2ishort.py', 'meteor_demod', 'meteor_decode'):
            executable = self.work / name
            executable.write_text('''#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
log = Path(os.environ['LAUNCH_LOG']) / (Path(sys.argv[0]).name + '.json')
log.with_suffix('.tmp').write_text(json.dumps(sys.argv[1:]))
log.with_suffix('.tmp').replace(log)
''')
            executable.chmod(0o755)

    def launch(self, baud, script):
        tle = json.dumps({'tle0': 'METEOR TEST', 'tle2': '2 59051 98.0'})
        subprocess.run([SCRIPTS / 'satnogs-pre', '41', '137900000', tle,
                        '2026-01-01T00-00-00', str(baud), script], env=self.env,
                       check=True, stdout=subprocess.DEVNULL, timeout=5)

    def arguments(self, app):
        # The real hook starts decoders in the background. Wait for their argv record.
        log = self.work / f'{app}.json'
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline:
            if log.exists() and log.stat().st_size:
                args = json.loads(log.read_text())
                log.unlink()
                return args
            time.sleep(0.01)
        self.fail(f'{app} was not started')

    def test_lrpt_launches_only_meteor_with_the_wideband_port_and_rate(self):
        for baud, rate, configured, port in ((72000, 288000, '', 36002),
                                              (80000, 320000, '38000', 38000)):
            with self.subTest(baud=baud):
                self.env['UDP_READ_PORT2'] = configured
                self.launch(baud, 'satnogs_lrpt.py')
                self.assertEqual(self.arguments('udp2ishort.py'), ['-p', str(port)])
                args = self.arguments('meteor_demod')
                self.assertEqual(args[args.index('-s') + 1], str(rate))
                self.assertEqual(args[args.index('-r') + 1], str(baud))
                self.assertEqual('--int' in self.arguments('meteor_decode'), baud == 80000)
                self.assertFalse((self.work / 'gr_satellites.json').exists())
                self.assertFalse((self.work / 'grsat_42.pid').exists())

    def test_gr_satellites_legacy_modes_use_the_standard_port(self):
        for script, rate in (('satnogs_fm.py', 48000), ('satnogs_fsk_ax25.py', 57600),
                             ('satnogs_bpsk.py', 76800)):
            with self.subTest(script=script):
                self.launch(9600, script)
                args = self.arguments('gr_satellites')
                self.assertEqual(args[args.index('--udp_port') + 1], '36000')
                self.assertEqual(args[args.index('--samp_rate') + 1], str(rate))
                self.assertFalse((self.work / 'meteor_demod.json').exists())

    def test_wideband_port_cannot_collide_with_standard_port(self):
        self.env['UDP_READ_PORT2'] = self.env['UDP_DUMP_PORT']
        result = subprocess.run([SCRIPTS / 'lrpt_udp_port.py', self.env['UDP_DUMP_PORT']],
                                env=self.env, capture_output=True, text=True, timeout=2)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('distinct', result.stderr)
