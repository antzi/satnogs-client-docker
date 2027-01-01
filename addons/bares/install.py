"""Install the optional BARES policy in a dedicated derived image only."""
import shutil
import sys
from pathlib import Path

root = Path(sys.argv[1]) if len(sys.argv) > 1 else Path('/')
(package,) = root.glob('opt/pipx/venvs/satnogs-client/lib/python*/site-packages/satnogsclient')
observer = package / 'observer/observer.py'
policy = Path(__file__).with_name('capture_policy.py')
source = observer.read_text()
anchor = '        flowgraph.enabled = True\n'
assert source.count(anchor) == 1, 'BARES observer flowgraph-start anchor missing or ambiguous'
assert "iq_sampling_rate = find_sample_rate(str(self.baud), self.get_script_name())" in source
assert 'observation_id=self.observation_id, iq_sampling_rate=iq_sampling_rate)' in source
needle = 'from satnogsclient.observer.worker import WorkerFreq, WorkerTrack\n'
assert source.count(needle) == 1, 'BARES observer import anchor missing or ambiguous'
source = source.replace(needle, needle + 'from satnogsclient.observer.bares_capture_policy import configure_capture\n', 1)
source = source.replace(anchor, '''        configure_capture(flowgraph, settings.SATNOGS_STATION_ID, self.observation_id,
                          self.observation_end, self.get_script_name(), iq_sampling_rate,
                          settings.IQ_DUMP_FILENAME, settings.ENABLE_IQ_DUMP, LOGGER)
''' + anchor, 1)
compile(source, str(observer), 'exec')
shutil.copyfile(policy, package / 'observer/bares_capture_policy.py')
observer.write_text(source)

# BARES has exact no-overwrite semantics including a race after the observer's
# collision check. Keep generic guard's write/space/retention logic untouched;
# only add O_EXCL at the existing safe_open boundary in the dedicated image.
folder = root / 'usr/share/flowgraph_dispatcher'
guard = folder / 'iq_space_guard.py'
source = guard.read_text()
needle = 'import hashlib\n'
assert source.count(needle) == 1
source = source.replace(needle, needle + 'from bares_capture_policy import policy_enabled\n', 1)
old = '    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o666)'
new = '''    flags = os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK
    if policy_enabled():
        flags |= os.O_EXCL
    fd = os.open(path, flags, 0o666)'''
assert source.count(old) == 1, 'BARES exclusive-open guard anchor missing or ambiguous'
source = source.replace(old, new, 1)
compile(source, str(guard), 'exec')
shutil.copyfile(policy, folder / 'bares_capture_policy.py')
guard.write_text(source)
