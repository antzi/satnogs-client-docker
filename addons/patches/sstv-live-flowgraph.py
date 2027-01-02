#!/usr/bin/env python3
"""Wire the existing demodulated audio to the live native VIS sink.

Requires the exclusive legacy-suppression patch. In automatic mode the old
PD120-only DSP chain is disconnected, reducing wasted receiver CPU. In legacy
mode every original connection is preserved. Offline VIS remains the fallback
if the live sink cannot start.
"""
import argparse
import ast
from pathlib import Path
import shutil

MARKER = '# SSTV_LIVE_VIS_V1'
OLD = '''        # SSTV_AUTO_EXCLUSIVE_V1: the periodic uploader would otherwise send legacy pictures before VIS decoding.
        if (_sstv_auto_os.getenv("SSTV_DECODE_ENABLED", "true").lower() in ("true", "yes", "1")
                and _sstv_auto_shutil.which("satnogs-sstv-decode")):
            self.satnogs_sstv_pd120_sink_0 = blocks.null_sink(gr.sizeof_float)
            print("SSTV: automatic VIS enabled; legacy PD120 output suppressed", file=sys.stderr, flush=True)
        else:
            self.satnogs_sstv_pd120_sink_0 = satnogs.sstv_pd120_sink(decoded_data_file_path)
'''
NEW = '''        # SSTV_LIVE_VIS_V1: only the selected automatic or legacy decoder is connected.
        self._sstv_auto_enabled = (_sstv_auto_os.getenv("SSTV_DECODE_ENABLED", "true").lower() in ("true", "yes", "1")
                                   and bool(_sstv_auto_shutil.which("satnogs-sstv-decode")))
        self._sstv_live_sink = None
        if self._sstv_auto_enabled:
            self.satnogs_sstv_pd120_sink_0 = None
            print("SSTV: automatic VIS enabled; legacy PD120 output suppressed", file=sys.stderr, flush=True)
            if _sstv_auto_os.getenv("SSTV_LIVE_ENABLED", "true").lower() in ("true", "yes", "1"):
                try:
                    from sstv_live import LiveSSTVSink
                    if int(audio_samp_rate) != 48000:
                        raise ValueError("unexpected SSTV audio sample rate")
                    # GNU Radio 3.8 exposes the window enum on firdes; newer versions use fft.window.
                    if hasattr(firdes, "WIN_HAMMING"):
                        hamming = firdes.WIN_HAMMING
                    else:
                        from gnuradio.fft import window
                        hamming = window.WIN_HAMMING
                    self._sstv_live_rate = filter.fir_filter_fff(4, firdes.low_pass(1.0, audio_samp_rate, 4000, 1500, hamming, 6.76))
                    self._sstv_live_sink = LiveSSTVSink(file_path, decoded_data_file_path, 12000)
                except Exception as exc:
                    self._sstv_live_sink = None
                    print("SSTV: live decoder unavailable; recording for offline VIS: " + str(exc), file=sys.stderr, flush=True)
        else:
            self.satnogs_sstv_pd120_sink_0 = satnogs.sstv_pd120_sink(decoded_data_file_path)
'''
LEGACY = [
    '        self.connect((self.analog_nbfm_rx_0, 0), (self.low_pass_filter_0_0_0, 0))\n',
    '        self.connect((self.analog_wfm_rcv_0, 0), (self.hilbert_fc_0, 0))\n',
    '        self.connect((self.freq_xlating_fir_filter_xxx_0_0, 0), (self.analog_nbfm_rx_0, 0))\n',
    '        self.connect((self.hilbert_fc_0, 0), (self.freq_xlating_fir_filter_xxx_0_0, 0))\n',
    '        self.connect((self.low_pass_filter_0_0_0, 0), (self.rational_resampler_xxx_0, 0))\n',
    '        self.connect((self.rational_resampler_xxx_0, 0), (self.satnogs_sstv_pd120_sink_0, 0))\n',
]
AUDIO = '        self.connect((self.analog_wfm_rcv_0, 0), (self.pfb_arb_resampler_xxx_0, 0))\n'
LIVE_CONNECTIONS = '''        if self._sstv_live_sink is not None:
            self.connect((self.pfb_arb_resampler_xxx_0, 0), (self._sstv_live_rate, 0))
            self.connect((self._sstv_live_rate, 0), (self._sstv_live_sink, 0))
'''

def patch_source(src):
    if MARKER in src:
        if NEW not in src or LIVE_CONNECTIONS not in src or any('        if not self._sstv_auto_enabled:\n    '+line not in src for line in LEGACY):
            raise ValueError("incompatible existing live VIS patch")
        return src
    if src.count(OLD)!=1 or src.count(AUDIO)!=1 or any(src.count(line)!=1 for line in LEGACY):
        raise ValueError("SSTV flowgraph anchors changed")
    out=src.replace(OLD,NEW,1).replace(AUDIO,AUDIO+LIVE_CONNECTIONS,1)
    for line in LEGACY:
        out=out.replace(line,'        if not self._sstv_auto_enabled:\n    '+line,1)
    ast.parse(out)
    return out

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--path',type=Path);args=p.parse_args()
    path=args.path or Path(shutil.which('satnogs_sstv_pd120_demod.py') or '/usr/bin/satnogs_sstv_pd120_demod.py')
    source=path.read_text();new=patch_source(source)
    if new!=source:path.write_text(new)
    print(f'SSTV live VIS audio wiring verified: {path}')
if __name__=='__main__':main()
