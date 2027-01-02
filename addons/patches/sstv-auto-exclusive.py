#!/usr/bin/env python3
"""Prevent legacy PD120 products from being uploaded during automatic VIS mode.

The SatNOGS client periodically uploads data_*.png before its post-observation
hook runs. Installing the automatic decoder and deleting old output in that
hook cannot prevent the already uploaded false images. In automatic mode,
consume the legacy decoder's float input in a null sink instead. Audio, IQ,
waterfall, Doppler, and all other connections stay untouched. Explicit native
opt-out or an unavailable native executable leaves stock legacy behavior.
"""
import argparse
import ast
from pathlib import Path
import shutil

MARKER = '# SSTV_AUTO_EXCLUSIVE_V1'
IMPORT_ANCHOR = 'from gnuradio import analog\n'
SINK_ANCHOR = '        self.satnogs_sstv_pd120_sink_0 = satnogs.sstv_pd120_sink(decoded_data_file_path)\n'
SINK_REPLACEMENT = '''        # SSTV_AUTO_EXCLUSIVE_V1: the periodic uploader would otherwise send legacy pictures before VIS decoding.
        if (_sstv_auto_os.getenv("SSTV_DECODE_ENABLED", "true").lower() in ("true", "yes", "1")
                and _sstv_auto_shutil.which("satnogs-sstv-decode")):
            self.satnogs_sstv_pd120_sink_0 = blocks.null_sink(gr.sizeof_float)
            print("SSTV: automatic VIS enabled; legacy PD120 output suppressed", file=sys.stderr, flush=True)
        else:
            self.satnogs_sstv_pd120_sink_0 = satnogs.sstv_pd120_sink(decoded_data_file_path)
'''


def patch_source(source):
    # The validated second-stage live wiring supersedes this null-sink patch.
    if '# SSTV_LIVE_VIS_V1' in source:
        if ('self._sstv_auto_enabled' not in source or 'from sstv_live import LiveSSTVSink' not in source
                or 'import os as _sstv_auto_os\nimport shutil as _sstv_auto_shutil\n' not in source):
            raise ValueError('incompatible existing live VIS wiring')
        return source
    if MARKER in source:
        # Do not silently accept a partial/incompatible installation.
        if (source.count(MARKER) != 1 or SINK_REPLACEMENT not in source
                or 'import os as _sstv_auto_os\nimport shutil as _sstv_auto_shutil\n' not in source):
            raise ValueError('incompatible existing SSTV exclusive patch')
        return source
    if source.count(IMPORT_ANCHOR) != 1 or source.count(SINK_ANCHOR) != 1:
        raise ValueError('SSTV generated flowgraph anchors changed')
    if 'filter.rational_resampler_fff(' not in source or 'self.satnogs_sstv_pd120_sink_0, 0)' not in source:
        raise ValueError('cannot confirm float PD120 input')
    result = source.replace(IMPORT_ANCHOR, 'import os as _sstv_auto_os\nimport shutil as _sstv_auto_shutil\n'+IMPORT_ANCHOR, 1).replace(SINK_ANCHOR, SINK_REPLACEMENT, 1)
    ast.parse(result)
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--path', type=Path, default=None)
    args = p.parse_args()
    path = args.path or Path(shutil.which('satnogs_sstv_pd120_demod.py') or '/usr/bin/satnogs_sstv_pd120_demod.py')
    original = path.read_text()
    modified = patch_source(original)
    if modified != original:
        path.write_text(modified)
    print(f'SSTV automatic-only output verified: {path}')

if __name__ == '__main__':
    main()
