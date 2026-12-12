#!/usr/bin/env python3
# -*- coding: utf-8 -*-
#
# SPDX-License-Identifier: GPL-3.0
#
# GNU Radio Python Flow Graph: Read UDP from a SatNOGS flowgraph
# Author: knegge, updated for GNU Radio 3.10+

import os
import socket
import struct
import sys
import threading
import time

import numpy as np
from gnuradio import blocks
from gnuradio import gr


class udp_source(gr.sync_block):
    def __init__(self, host, port, pkt_size=1472):
        gr.sync_block.__init__(
            self, name="udp_source", in_sig=None, out_sig=[np.complex64]
        )
        self._pkt_size = pkt_size
        self._buf = bytearray()
        self._lock = threading.Lock()
        self._running = True
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
        self._sock.bind((host, port))
        self._sock.settimeout(1.0)
        self._pkt_count = 0
        self._byte_count = 0
        self._last_report = time.time()
        self._thread = threading.Thread(target=self._recv_loop, daemon=True)
        self._thread.start()

    def _recv_loop(self):
        while self._running:
            try:
                data, _ = self._sock.recvfrom(self._pkt_size)
                with self._lock:
                    self._buf.extend(data)
                    self._pkt_count += 1
                    self._byte_count += len(data)
            except socket.timeout:
                continue
            except OSError:
                break

    def _log_status(self):
        now = time.time()
        if now - self._last_report >= 5.0:
            print(f"[udp2ishort] pkts={self._pkt_count} bytes={self._byte_count} buf={len(self._buf)}", file=sys.stderr, flush=True)
            self._last_report = now

    def work(self, input_items, output_items):
        out = output_items[0]
        needed = len(out) * np.dtype(np.complex64).itemsize
        with self._lock:
            avail = len(self._buf)
            if avail >= needed:
                raw = bytes(self._buf[:needed])
                self._buf = self._buf[needed:]
            else:
                self._log_status()
                return 0
        out[:] = np.frombuffer(raw, dtype=np.complex64)
        self._log_status()
        return len(out)

    def stop(self):
        self._running = False
        self._sock.close()
        return True


class udp2ishort(gr.top_block):
    def __init__(self, udp_dump_host="0.0.0.0", udp_dump_port=57356):
        gr.top_block.__init__(self, "Read UDP from a SatNOGS flowgraph")

        self._source = udp_source(udp_dump_host, udp_dump_port)

        self._multiply = blocks.multiply_const_cc(16768)

        self._c2ishort = blocks.complex_to_interleaved_short()

        self._sink = blocks.file_sink(gr.sizeof_short * 1, "/dev/stdout", False)
        self._sink.set_unbuffered(True)

        if os.environ.get("METEOR_INVERT", "").lower() in ("1", "true", "yes"):
            # conjugate I/Q to flip the spectrum; some frontends/LO offsets feed
            # an inverted LRPT band and the OQPSK PLL never locks otherwise
            self._conj = blocks.conjugate_cc()
            self.connect(self._source, self._conj, self._multiply, self._c2ishort, self._sink)
        else:
            self.connect(self._source, self._multiply, self._c2ishort, self._sink)


def main():
    import argparse
    import signal

    parser = argparse.ArgumentParser(description="Read UDP from a SatNOGS flowgraph")
    parser.add_argument("-u", "--udp_dump_host", default="0.0.0.0", help="host/ip to bind udp sink")
    parser.add_argument("-p", "--udp_dump_port", type=int, default=57356, help="host port for udp sink")
    args = parser.parse_args()

    running = True
    def _signal(signum, frame):
        nonlocal running
        running = False
    signal.signal(signal.SIGTERM, _signal)
    signal.signal(signal.SIGINT, _signal)

    tb = udp2ishort(udp_dump_host=args.udp_dump_host, udp_dump_port=args.udp_dump_port)
    tb.start()
    try:
        while running:
            time.sleep(1)
    except KeyboardInterrupt:
        pass
    tb.stop()
    tb.wait()


if __name__ == "__main__":
    main()
