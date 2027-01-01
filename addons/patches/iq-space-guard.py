"""Install guard around the optional standalone ZMQ recorder."""
import shutil
import sys
from pathlib import Path

root = Path(sys.argv[1]) if len(sys.argv) > 1 else Path('/')
dispatcher = root / 'usr/share/flowgraph_dispatcher'
recorder = dispatcher / 'zmq_iq_sub.py'
source = recorder.read_text()
old = '''    with open(filename, "wb") as f:
        while (not signal_handler.received_signal):
            if (socket.poll(500)):
                msg = socket.recv()
                f.write(msg)
    socket.close()
    context.term()'''
new = '''    try:
        record_iq(filename, socket, signal_handler)
    finally:
        socket.close()
        context.term()'''
assert source.count(old) == 1, 'IQ recorder expected write loop not found'
assert source.count('import signal\n') == 1, 'IQ recorder expected import not found'
source = source.replace('import signal\n', 'import signal\nfrom iq_space_guard import record_iq\n', 1)
source = source.replace(old, new)
compile(source, str(recorder), 'exec')
recorder.write_text(source)
shutil.copyfile(root / 'usr/bin/iq_space_guard.py', dispatcher / 'iq_space_guard.py')
