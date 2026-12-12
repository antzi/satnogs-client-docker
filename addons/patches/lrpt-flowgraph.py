"""Generate the LRPT variant of the installed generic FM flowgraph."""

import sys
from pathlib import Path


root = Path(sys.argv[1]) if len(sys.argv) > 1 else Path('/')
fm = root / 'usr/bin/satnogs_fm.py'
lrpt = fm.with_name('satnogs_lrpt.py')
source = fm.read_text()


def replace(old, new):
    global source
    assert source.count(old) == 1, f'{fm}: expected one anchor for {old!r}'
    source = source.replace(old, new)


replace('import sys\n', 'import sys\nfrom lrpt_udp_port import wideband_port\n')
replace('class satnogs_fm(gr.top_block):', 'class satnogs_lrpt(gr.top_block):')
replace('def main(top_block_cls=satnogs_fm,', 'def main(top_block_cls=satnogs_lrpt,')
replace('def __init__(self, antenna=', 'def __init__(self, baudrate, antenna=')
replace('        self.audio_samp_rate = audio_samp_rate = 48000',
        '        self.audio_samp_rate = audio_samp_rate = 48000\n'
        '        if baudrate <= 0:\n'
        '            raise ValueError("LRPT requires a positive baudrate")\n'
        '        lrpt_samp_rate = 4 * baudrate')

# Each Doppler compensator starts its own Hamlib connection.
rig = '        self.variable_rigctl = variable_rigctl = satnogs.rigctl_doppler_correction.make(rx_freq, Hamlib.RIG_MODEL_NETRIGCTL)'
replace(rig, rig + '\n' + rig.replace('variable_rigctl', 'variable_rigctl_1'))
rig_path = '    self.variable_rigctl.set_param("rig_pathname", str(self.rigctl_host)+ ":"+str(self.rigctl_port) )'
replace(rig_path, rig_path + '\n' + rig_path.replace('variable_rigctl', 'variable_rigctl_1'))
doppler = '        self.satnogs_doppler_compensation_0 = satnogs.doppler_compensation(variable_rigctl, samp_rate_rx, rx_freq, lo_offset, audio_samp_rate, 1)'
replace(doppler, doppler + '\n' + doppler.replace('_compensation_0', '_compensation_1')
        .replace('variable_rigctl', 'variable_rigctl_1').replace('audio_samp_rate', 'lrpt_samp_rate'))

udp = '        self.network_udp_sink_0_0 = network.udp_sink(gr.sizeof_gr_complex, 1, udp_dump_host, udp_dump_port, 0, 1472, False)'
replace(udp, udp + '\n' + udp.replace('_sink_0_0', '_sink_1')
        .replace('udp_dump_port,', 'wideband_port(udp_dump_port),'))
replace('satnogs.waterfall_sink(audio_samp_rate,', 'satnogs.waterfall_sink(lrpt_samp_rate,')
source_connection = '        self.connect((self.soapy_source_0_0, 0), (self.satnogs_doppler_compensation_0, 0))'
replace(source_connection, source_connection + '\n' + source_connection.replace('_compensation_0', '_compensation_1')
        + '\n        self.connect((self.satnogs_doppler_compensation_1, 0), (self.network_udp_sink_1, 0))')
for sink in ('satnogs_waterfall_sink_0', 'blocks_complex_to_interleaved_short_0_0'):
    connection = f'self.connect((self.satnogs_doppler_compensation_0, 0), (self.{sink}, 0))'
    replace(connection, connection.replace('_compensation_0', '_compensation_1'))

replace('    return parser\n', '''    parser.add_argument('--baudrate', type=intx, required=True, help='LRPT symbol rate')
    return parser
''')
replace('tb = top_block_cls(antenna=', 'tb = top_block_cls(baudrate=options.baudrate, antenna=')
compile(source, str(lrpt), 'exec')
lrpt.write_text(source)
lrpt.chmod(0o755)
