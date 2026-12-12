"""Measure the generated LRPT graph with a synthetic one-second RF input."""

import os
import socket
import sys
import tempfile
import threading
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from test_addons import load


@unittest.skipUnless(os.environ.get('SATNOGS_LRPT_SYNTHETIC'), 'run inside the candidate client image')
class LRPTThroughputTests(unittest.TestCase):
    def test_one_second_of_iq_and_both_udp_streams(self):
        from gnuradio import blocks, gr

        with patch.object(sys, 'path', ['/usr/bin', *sys.path]):
            graph_module = load('lrpt_graph', Path('/usr/bin/satnogs_lrpt.py'))
        input_rate = 960_000

        class SyntheticReceiver(gr.hier_block2):
            def __init__(self):
                super().__init__('synthetic RF', gr.io_signature(0, 0, 0),
                                 gr.io_signature(1, 1, gr.sizeof_gr_complex))
                source = blocks.vector_source_c([complex(0.1, 0.05)] * input_rate)
                self.connect(source, blocks.throttle(gr.sizeof_gr_complex, input_rate), self)

            def configure(self, *_):
                pass

            set_sample_rate = set_gain_mode = set_frequency = configure
            set_frequency_correction = set_antenna = set_bandwidth = set_gain = configure
            set_dc_offset_mode = set_dc_offset = set_iq_balance = configure

        for baud, expected in ((72000, 288000), (80000, 320000)):
            with self.subTest(baud=baud), tempfile.TemporaryDirectory() as work, \
                    closing(socket.socket(socket.AF_INET, socket.SOCK_DGRAM)) as narrow, \
                    closing(socket.socket(socket.AF_INET, socket.SOCK_DGRAM)) as wide:
                narrow.bind(('127.0.0.1', 0))
                standard_port = narrow.getsockname()[1]
                # Choose a consecutive pair in this isolated container for the default case.
                wide.bind(('127.0.0.1', standard_port + 2 if baud == 72000 else 0))
                for sock in (narrow, wide):
                    sock.settimeout(0.2)
                    sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 512 * 1024)
                captured = [0, 0]
                done = threading.Event()

                def receive(sock, index):
                    while True:
                        try:
                            captured[index] += len(sock.recv(65535))
                        except TimeoutError:
                            if done.is_set():
                                return

                listeners = [threading.Thread(target=receive, args=(sock, index), daemon=True)
                             for index, sock in enumerate((narrow, wide))]
                for listener in listeners:
                    listener.start()
                iq = blocks.vector_sink_s(2)
                audio = blocks.null_sink(gr.sizeof_float)
                try:
                    with patch.object(graph_module.soapy, 'source', return_value=SyntheticReceiver()), \
                            patch.object(graph_module.zeromq, 'pub_sink', side_effect=[iq, audio]), \
                            patch.object(graph_module.Hamlib, 'RIG_MODEL_NETRIGCTL',
                                         graph_module.Hamlib.RIG_MODEL_DUMMY), \
                            patch.dict(os.environ, UDP_READ_PORT2=(str(wide.getsockname()[1]) if baud == 80000 else '')):
                        graph = graph_module.satnogs_lrpt(baud, samp_rate_rx=input_rate,
                                                          lo_offset=0, rx_freq=137_900_000,
                                                          udp_dump_port=standard_port,
                                                          waterfall_file_path=f'{work}/waterfall')
                    graph.run()
                finally:
                    done.set()
                    for listener in listeners:
                        listener.join(timeout=1)
                short_count = len(iq.data())
                self.assertEqual(short_count % 2, 0)
                measured = (short_count // 2, *(size // gr.sizeof_gr_complex for size in captured))
                print(f'{baud} baud: {measured[0]} CS16 IQ, {measured[1]} standard UDP, '
                      f'{measured[2]} wideband UDP samples', flush=True)
                # Allow finite-stream filter delays and the UDP sink's partial final datagram.
                for actual, nominal in zip(measured, (expected, 48000, expected)):
                    self.assertLess(abs(actual - nominal), nominal * 0.02)
