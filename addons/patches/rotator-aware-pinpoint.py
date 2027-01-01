"""Avoid calculating azimuth/elevation in the Doppler-only worker."""

import sys
from pathlib import Path


root = Path(sys.argv[1]) if len(sys.argv) > 1 else Path('/')
(package,) = root.glob('opt/pipx/venvs/satnogs-client/lib/python*/site-packages/satnogsclient')
orbital = package / 'observer/orbital.py'
worker = package / 'observer/worker.py'


def replace_once(source, old, new, filename):
    assert source.count(old) == 1, f'{filename}: pinpoint anchor changed'
    return source.replace(old, new, 1)


source = orbital.read_text()
source = replace_once(source,
    'def pinpoint(observer, satellite, timestamp=None):',
    'def pinpoint(observer, satellite, timestamp=None, *, include_rotation=True):', orbital)
source = replace_once(source,
    '    """Provides azimuth and altitude of tracked object.',
    '    """Provides range data and optionally azimuth and altitude of tracked object.', orbital)
source = replace_once(source,
    '        time: timestamp we want to use for pinpointing the observed object.\n\n'
    '        returns:\n'
    '            Dictionary containing azimuth, altitude, range, range velocity and "ok".',
    '        timestamp: timestamp for pinpointing the observed object.\n'
    '        include_rotation: calculate azimuth/altitude when True (default).\n\n'
    '    Returns:\n'
    '        Dictionary containing range, range velocity and "ok". Azimuth and\n'
    '        altitude are included only when include_rotation is True.', orbital)
source = replace_once(source,
    '        altaz_sample = get_altaz(satellite, observer, instant)\n',
    '        if include_rotation:\n'
    '            altaz_sample = get_altaz(satellite, observer, instant)\n', orbital)
source = replace_once(source,
    "    calculated_data = {\n"
    "        'alt': altaz_sample.altitude_deg,\n"
    "        'az': altaz_sample.azimuth_deg,\n",
    "    calculated_data = {}\n"
    "    if include_rotation:\n"
    "        calculated_data.update(alt=altaz_sample.altitude_deg, az=altaz_sample.azimuth_deg)\n"
    "    calculated_data.update({\n", orbital)
source = replace_once(source,
    "        'ok': True\n    }\n",
    "        'ok': True\n    })\n", orbital)

worker_source = worker.read_text()
# Target only WorkerFreq. WorkerTrack is started by Observer.observe() exclusively
# when SATNOGS_ROT_ENABLED is True, and continues to use the original default.
anchor = 'class WorkerFreq(Worker):\n'
assert worker_source.count(anchor) == 1, 'worker.py: WorkerFreq anchor changed'
track, freq = worker_source.split(anchor, 1)
assert track.count('            pin = pinpoint(self.observer, self.satellite)\n') == 1
freq = replace_once(freq,
    '            pin = pinpoint(self.observer, self.satellite)\n',
    '            # Doppler uses only range rate; rotor tracking has its own worker.\n'
    '            pin = pinpoint(self.observer, self.satellite, include_rotation=False)\n', worker)
worker_source = track + anchor + freq

# Check both edits before writing either file, so an upstream change fails the build.
compile(source, str(orbital), 'exec')
compile(worker_source, str(worker), 'exec')
orbital.write_text(source)
worker.write_text(worker_source)
