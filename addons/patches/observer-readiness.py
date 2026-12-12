"""Gate receiver startup before the observer runs any observation hooks."""

import sys
from pathlib import Path


root = Path(sys.argv[1]) if len(sys.argv) > 1 else Path('/')
(observer,) = root.glob('opt/pipx/venvs/satnogs-client/lib/python*/site-packages/satnogsclient/observer/observer.py')
source = observer.read_text()
anchor = '        if settings.SATNOGS_PRE_OBSERVATION_SCRIPT is not None:\n'
assert source.count(anchor) == 1, 'observer.py: pre-observation hook anchor changed'
source = source.replace(anchor, '''        try:
            subprocess.run(['check-sdr.sh', '--observation', self.rx_device],
                           check=True, timeout=36)
        except (OSError, subprocess.SubprocessError) as error:
            LOGGER.error('Observation %s aborted during receiver readiness: %s',
                         self.observation_id, error)
            return

        if datetime.now(pytz.utc) >= self.observation_end:
            LOGGER.error('Observation %s ended before receiver readiness', self.observation_id)
            return

''' + anchor)
anchor = '                subprocess.call(pre_script)\n'
assert source.count(anchor) == 1, 'observer.py: pre-observation call anchor changed'
source = source.replace(anchor, '''                subprocess.call(pre_script, env=dict(os.environ,
                                                     SATNOGS_RECEIVER_PRECHECKED='1',
                                                     SATNOGS_SOAPY_RX_DEVICE=self.rx_device))
''')
compile(source, str(observer), 'exec')
observer.write_text(source)
