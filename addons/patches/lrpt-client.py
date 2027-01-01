"""Apply the LRPT routing and IQ filename patches to the installed client."""

import os
import sys
from pathlib import Path

root = Path(sys.argv[1]) if len(sys.argv) > 1 else Path('/')

# Find the pipx venv site-packages
sp = list(root.glob('opt/pipx/venvs/satnogs-client/lib/python*/site-packages'))
if not sp:
    print("ERROR: satnogsclient not found")
    exit(1)
sitepkg = sp[0]
print(f"site-packages: {sitepkg}")

# 1. flowgraphs.py: add LRPT script + mode
fg = os.path.join(sitepkg, 'satnogsclient', 'radio', 'flowgraphs.py')
with open(fg) as f:
    src = f.read()

assert "'SSTV': 'satnogs_sstv_pd120_demod.py'" in src, 'flowgraphs.py: script anchor missing'
src = src.replace(
    "'SSTV': 'satnogs_sstv_pd120_demod.py'",
    "'LRPT': 'satnogs_lrpt.py',\n    'SSTV': 'satnogs_sstv_pd120_demod.py'"
)

assert "'SSTV': {\n        'script_name': SATNOGS_FLOWGRAPH_SCRIPTS['SSTV']," in src
src = src.replace(
    "'SSTV': {\n        'script_name': SATNOGS_FLOWGRAPH_SCRIPTS['SSTV'],",
    "'LRPT': {\n"
    "        'script_name': SATNOGS_FLOWGRAPH_SCRIPTS['LRPT'],\n"
    "        'has_baudrate': True,\n"
    "        'has_framing': False\n"
    "    },\n"
    "    'SSTV': {\n"
    "        'script_name': SATNOGS_FLOWGRAPH_SCRIPTS['SSTV'],"
)

# 1b. Build IQ dump path in old convention (iq_<obsid>_<samprate>) when enabled.
# Accept optional observation_id + iq_sampling_rate; set iq-file-no-suffix so
# zmq_iq_sub writes exactly <path>.raw instead of <path>_cs16_<utc>.raw.
src = src.replace(
    "    def __init__(self, device, sampling_rate, frequency, mode, baud, output_data):\n"
    "        \"\"\"Class constructor\"\"\"",
    "    def __init__(self, device, sampling_rate, frequency, mode, baud, output_data,\n"
    "                 observation_id=None, iq_sampling_rate=None):\n"
    "        \"\"\"Class constructor\"\"\""
)
old_params_anchor = (
    "        if baud:\n"
    "            # Baud rate is passed as {\"baud\": 9600.0,} from network."
)
new_params_block = (
    "        if client_settings.ENABLE_IQ_DUMP and client_settings.IQ_DUMP_FILENAME:\n"
    "            self.parameters['iq-file-no-suffix'] = True\n"
    "            if (client_settings.IQ_DUMP_RENAME and observation_id is not None\n"
    "                    and iq_sampling_rate is not None):\n"
    "                self.parameters['iq-file-path'] = '{}_{}_{}'.format(\n"
    "                    client_settings.IQ_DUMP_FILENAME, observation_id, iq_sampling_rate)\n"
    "            else:\n"
    "                # Rename disabled: keep the fixed IQ_DUMP_FILENAME and always\n"
    "                # overwrite the same file (original behavior).\n"
    "                self.parameters['iq-file-path'] = client_settings.IQ_DUMP_FILENAME\n"
    "\n"
    "        if baud:\n"
    "            # Baud rate is passed as {\"baud\": 9600.0,} from network."
)
assert old_params_anchor in src, 'flowgraphs.py: baud anchor not found'
src = src.replace(old_params_anchor, new_params_block, 1)

with open(fg, 'w') as f:
    f.write(src)
print("  patched flowgraphs.py")

# 1c. observer.py: pass observation_id + IQ sampling rate into the Flowgraph
obs = os.path.join(sitepkg, 'satnogsclient', 'observer', 'observer.py')
with open(obs) as f:
    src = f.read()
old = (
    "        flowgraph = satnogsclient.radio.flowgraphs.Flowgraph(\n"
    "            self.rx_device, settings.SATNOGS_RX_SAMP_RATE, self.frequency, self.mode, self.baud, {\n"
    "                'audio': self.observation_raw_file,\n"
    "                'waterfall': self.observation_waterfall_file,\n"
    "                'decoded': self.observation_decoded_data\n"
    "            })"
)
new = (
    "        iq_sampling_rate = find_sample_rate(str(self.baud), self.get_script_name())\n"
    "        flowgraph = satnogsclient.radio.flowgraphs.Flowgraph(\n"
    "            self.rx_device, settings.SATNOGS_RX_SAMP_RATE, self.frequency, self.mode, self.baud, {\n"
    "                'audio': self.observation_raw_file,\n"
    "                'waterfall': self.observation_waterfall_file,\n"
    "                'decoded': self.observation_decoded_data\n"
    "            }, observation_id=self.observation_id, iq_sampling_rate=iq_sampling_rate)"
)
assert old in src, 'observer.py: Flowgraph call anchor not found'
src = src.replace(old, new, 1)
anchor = '        """Starts threads for rotcrl and rigctl."""\n'
assert src.count(anchor) == 1, 'observer.py: observation startup anchor missing'
src = src.replace(anchor, anchor + """        if self.mode == 'LRPT':
            try:
                baudrate = float(self.baud)
                if baudrate <= 0 or not baudrate.is_integer():
                    raise ValueError(self.baud)
                self.baud = int(baudrate)
            except (TypeError, ValueError, OverflowError):
                LOGGER.error('Observation %s aborted: invalid LRPT symbol rate %r',
                             self.observation_id, self.baud)
                return

""")
# The client's optional gr-satellites runner also consumes the standard UDP tap.
anchor = '        if settings.GR_SATELLITES_ENABLED:\n'
assert src.count(anchor) == 1, 'observer.py: gr-satellites gate anchor missing'
src = src.replace(anchor, "        if settings.GR_SATELLITES_ENABLED and self.mode != 'LRPT':\n")
with open(obs, 'w') as f:
    f.write(src)
print("  patched observer.py")

# 1d. settings.py: expose IQ_DUMP_RENAME so the client picks the IQ naming.
stg = os.path.join(sitepkg, 'satnogsclient', 'settings.py')
with open(stg) as f:
    src = f.read()
old = (
    "IQ_DUMP_FILENAME = environ.get('IQ_DUMP_FILENAME', None)\n"
    "DISABLE_DECODED_DATA"
)
new = (
    "IQ_DUMP_FILENAME = environ.get('IQ_DUMP_FILENAME', None)\n"
    "IQ_DUMP_RENAME = bool(strtobool(environ.get('IQ_DUMP_RENAME', 'False')))\n"
    "DISABLE_DECODED_DATA"
)
assert old in src, 'settings.py: IQ_DUMP_FILENAME anchor not found'
src = src.replace(old, new, 1)
with open(stg, 'w') as f:
    f.write(src)
print("  patched settings.py")

# 2. grsat.py: _lrpt pattern in find_sample_rate
gr = os.path.join(sitepkg, 'satnogsclient', 'radio', 'grsat.py')
with open(gr) as f:
    src = f.read()

assert "if '_ssb' in script:" in src, 'grsat.py: sample rate anchor missing'
src = src.replace(
    "if '_ssb' in script:",
    "if '_lrpt' in script:\n"
    "        return 4 * baudrate\n"
    "    if '_ssb' in script:"
)

with open(gr, 'w') as f:
    f.write(src)
print("  patched grsat.py")

# 3. Route explicitly tagged LRPT observations to the wideband flowgraph.
dispatcher_dir = root / 'usr/share/flowgraph_dispatcher'
disp = dispatcher_dir / 'flowgraph_dispatcher.py'
with open(disp) as f:
    src = f.read()

assert "'SSTV': {\n        'script_name': SATNOGS_FLOWGRAPH_SCRIPTS['SSTV']," in src
assert "'FM': 'satnogs_fm.py'," in src, 'dispatcher: script anchor missing'
src = src.replace("'FM': 'satnogs_fm.py',",
                  "'FM': 'satnogs_fm.py',\n    'LRPT': 'satnogs_lrpt.py',", 1)
src = src.replace(
    "'SSTV': {\n        'script_name': SATNOGS_FLOWGRAPH_SCRIPTS['SSTV'],",
    "'LRPT': {\n"
    "        'script_name': SATNOGS_FLOWGRAPH_SCRIPTS['LRPT'],\n"
    "        'has_baudrate': True,\n"
    "        'has_framing': False,\n"
    "        'outputs_frames': False\n"
    "    },\n"
    "    'SSTV': {\n"
    "        'script_name': SATNOGS_FLOWGRAPH_SCRIPTS['SSTV'],"
)

# 3b. Add optional --iq-file-no-suffix arg + forward to the IQ subscriber.
# Default off so original zmq_iq_sub behavior (iq_<prefix>_cs16_<utc>.raw) is unchanged.
src = src.replace(
    "    parser.add_argument(\"--iq-file-path\",\n"
    "                        help=\"Set the iq dumps file path\",\n"
    "                        dest=\"iq-file-path\")",
    "    parser.add_argument(\"--iq-file-path\",\n"
    "                        help=\"Set the iq dumps file path\",\n"
    "                        dest=\"iq-file-path\")\n"
    "    parser.add_argument(\"--iq-file-no-suffix\",\n"
    "                        help=\"Write IQ dump to exactly --iq-file-path (no _cs16_<utc> suffix)\",\n"
    "                        nargs=\"?\",\n"
    "                        const=\"True\",\n"
    "                        default=\"False\",\n"
    "                        dest=\"iq-file-no-suffix\")"
)
src = src.replace(
    "        self.zmq_iq_parameters = ZMQ_IQ_DEFAULT_PARAMETERS\n"
    "        self.zmq_iq_parameters['iq-file-path'] = self.parameters['iq-file-path']",
    "        self.zmq_iq_parameters = ZMQ_IQ_DEFAULT_PARAMETERS.copy()\n"
    "        self.zmq_iq_parameters['iq-file-path'] = self.parameters['iq-file-path']\n"
    "        if str(self.parameters.get('iq-file-no-suffix', 'False')).lower() in ('true', '1', 'yes'):\n"
    "            self.zmq_iq_parameters['iq-file-no-suffix'] = True\n"
    "        self.parameters.pop('iq-file-no-suffix', None)"
)
assert "self.parameters.pop('iq-file-no-suffix'" in src
assert 'dest="iq-file-no-suffix"' in src

with open(disp, 'w') as f:
    f.write(src)
print("  patched flowgraph_dispatcher.py")

# 3c. zmq_iq_sub.py + parsers.py: optional --iq-file-no-suffix support.
# With the flag, the IQ dump is written to exactly <iq-file-path>.raw
# (old convention iq_<obsid>_<samprate>.raw). Without it, behavior is unchanged.
for fpath in [
    dispatcher_dir / 'zmq_subs/helper_functions/parsers.py',
    dispatcher_dir / 'zmq_iq_sub.py',
]:
    if not os.path.exists(fpath):
        print(f"  ERROR: {fpath} not found")
        exit(1)

pp = dispatcher_dir / 'zmq_subs/helper_functions/parsers.py'
with open(pp) as f:
    src = f.read()
old = (
    '    parser.add_argument("--iq-file-path",\n'
    '                        default="/tmp/.satnogs/data/iq")'
)
new = (
    '    parser.add_argument("--iq-file-path",\n'
    '                        default="/tmp/.satnogs/data/iq")\n'
    '    parser.add_argument("--iq-file-no-suffix",\n'
    '                        nargs="?",\n'
    '                        const="True",\n'
    '                        default="False",\n'
    '                        help="Write IQ dump to exactly --iq-file-path (no _cs16_<utc> suffix)")'
)
assert old in src, 'parsers.py: iq-file-path anchor not found'
src = src.replace(old, new, 1)
with open(pp, 'w') as f:
    f.write(src)
print("  patched parsers.py")

ziq = dispatcher_dir / 'zmq_iq_sub.py'
with open(ziq) as f:
    src = f.read()
old = (
    '    prefix_path = prefix_path_args.iq_file_path\n'
    '    zmq_uri_args = zmq_uri_parser().parse_known_args()[0]\n'
    '    zmq_dump_host = zmq_uri_args.zmq_dump_host\n'
    '    zmq_dump_port = zmq_uri_args.zmq_dump_port\n'
    '\n'
    '    context, socket = open_sub_socket(zmq_dump_host, zmq_dump_port)\n'
    '    print(f\'ZMQ IQ SUB Connecting to {zmq_dump_host}:{zmq_dump_port}\')\n'
    '    # TODO: Add sampling rate to the filename\n'
    '    filename = f"{prefix_path}_cs16_{get_current_utc_time_str()}.raw"'
)
new = (
    '    prefix_path = prefix_path_args.iq_file_path\n'
    '    no_suffix = str(prefix_path_args.iq_file_no_suffix).lower() in ("true", "1", "yes")\n'
    '    zmq_uri_args = zmq_uri_parser().parse_known_args()[0]\n'
    '    zmq_dump_host = zmq_uri_args.zmq_dump_host\n'
    '    zmq_dump_port = zmq_uri_args.zmq_dump_port\n'
    '\n'
    '    context, socket = open_sub_socket(zmq_dump_host, zmq_dump_port)\n'
    '    print(f\'ZMQ IQ SUB Connecting to {zmq_dump_host}:{zmq_dump_port}\')\n'
    '    # TODO: Add sampling rate to the filename\n'
    '    if no_suffix:\n'
    '        filename = f"{prefix_path}.raw"\n'
    '    else:\n'
    '        filename = f"{prefix_path}_cs16_{get_current_utc_time_str()}.raw"'
)
assert old in src, 'zmq_iq_sub.py: filename anchor not found'
src = src.replace(old, new, 1)
with open(ziq, 'w') as f:
    f.write(src)
print("  patched zmq_iq_sub.py")

# The executable can be a symlink to the dispatcher source in the base image.
for executable in (disp, root / 'usr/bin/flowgraph_dispatcher'):
    executable.chmod(0o755)
for name in (root / 'usr/bin').glob('satnogs_*.py'):
    name.chmod(0o755)
for path in (fg, obs, stg, gr, disp, pp, ziq):
    with open(path) as file:
        compile(file.read(), str(path), 'exec')
