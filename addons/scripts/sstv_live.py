"""Bounded GNU Radio sink for real-time native VIS decoding.

The receiver work function never blocks on a child decoder: it queues a few
seconds of PCM and abandons the live branch on overload. The normal audio,
IQ and waterfall paths continue. Complete native PNGs stay in a private
per-observation directory until the post hook publishes them exactly once.
"""
import json
import logging
import os
from pathlib import Path
import queue
import re
import subprocess
import threading

from gnuradio import gr
import numpy as np

LOG = logging.getLogger("sstv-live")
RATE = 12000
MAX_QUEUE_BYTES = RATE * 2 * 4  # four seconds, bounded even if scheduler chunks are large
TIMESTAMP = r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}[-:][0-9]{2}[-:][0-9]{2}(?:Z|[+-][0-9]{4})?"

def observation_stage(audio_path, decoded_path):
    audio = Path(audio_path)
    decoded = Path(decoded_path)
    m = re.fullmatch(rf"receiving_satnogs_([1-9][0-9]{{0,18}})_({TIMESTAMP})\.out", audio.name)
    if not m or audio.parent != decoded.parent:
        raise ValueError("unrecognized observation audio/data paths")
    if decoded.name != f"data_{m[1]}":
        raise ValueError("SSTV decoded prefix does not match observation")
    parent = audio.parent / ".sstv-live"
    if parent.is_symlink():
        raise ValueError("live staging directory is a symlink")
    return parent / f"{m[1]}-{m[2]}"

class LiveSSTVSink(gr.sync_block):
    def __init__(self, audio_path, decoded_path, rate=RATE, decoder="satnogs-sstv-decode"):
        gr.sync_block.__init__(self, name="native SSTV VIS live sink", in_sig=[np.float32], out_sig=None)
        if int(rate) != RATE:
            raise ValueError("live decoder requires 12k mono audio")
        self.stage = observation_stage(audio_path, decoded_path)
        self.decoder = decoder
        self.q = queue.Queue(maxsize=64)
        self.lock = threading.Lock()
        self.queued = 0
        self.stop_event = threading.Event()
        self.failed = threading.Event()
        self.proc = None
        self.worker = None
        self.status = False
        self.stage_created = False
        self.samples = 0

    def start(self):
        try:
            self.stage.parent.mkdir(exist_ok=True)
            # Refuse stale/restarted observation paths; offline decoding remains available.
            self.stage.mkdir(exist_ok=False)
            self.stage_created = True
            self.proc = subprocess.Popen([self.decoder, "--pcm-stdin", str(RATE), str(self.stage)],
                                         stdin=subprocess.PIPE, stdout=None, stderr=None, bufsize=0)
            self.worker = threading.Thread(target=self._send, daemon=True, name="sstv-pcm-pipe")
            self.worker.start()
        except Exception as exc:
            LOG.warning("Live VIS unavailable; preserving offline fallback: %s", exc)
            self.failed.set()
            self.stop_event.set()
        return True  # Never abort observation for a decoder-side failure.

    def work(self, input_items, output_items):
        src = input_items[0]
        if self.proc is None or self.failed.is_set() or self.stop_event.is_set():
            return len(src)
        try:
            # PCM conversion on this short branch only; no gain changes to audio.
            pcm = np.rint(np.clip(src, -1.0, 32767/32768)*32768).astype("<i2").tobytes()
            with self.lock:
                if self.queued + len(pcm) > MAX_QUEUE_BYTES:
                    raise queue.Full()
                self.q.put_nowait(pcm)
                self.queued += len(pcm)
                self.samples += len(src)
        except Exception as exc:
            # Never splice later audio across a dropped chunk: stop this live
            # stream and use the original OGG after observing.
            LOG.warning("Live VIS queue failed; falling back to recorded audio: %s", exc)
            self.failed.set()
            self.stop_event.set()
        return len(src)

    def _send(self):
        try:
            while not (self.stop_event.is_set() and self.q.empty()):
                try:
                    chunk = self.q.get(timeout=.1)
                except queue.Empty:
                    if self.proc.poll() is not None:
                        raise BrokenPipeError("native VIS process exited early")
                    continue
                view = memoryview(chunk)
                while view:
                    n = self.proc.stdin.write(view)
                    if not n:
                        raise BrokenPipeError("native VIS PCM pipe closed")
                    view = view[n:]
                with self.lock:
                    self.queued -= len(chunk)
            self.proc.stdin.close()
            self.status = self.proc.wait() == 0
            if not self.status:
                self.failed.set()
        except Exception as exc:
            LOG.warning("Live VIS decoder failed: %s", exc)
            self.failed.set()
            self.stop_event.set()
            try:
                if self.proc.stdin and not self.proc.stdin.closed:
                    self.proc.stdin.close()
            except OSError:
                pass
        finally:
            # stop() owns any necessary process termination and status write.
            self.stop_event.set()

    def stop(self):
        self.stop_event.set()
        if self.worker:
            self.worker.join(timeout=5)
        if self.proc and self.proc.poll() is None:
            self.failed.set()
            try:
                self.proc.terminate()
                try:
                    self.proc.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    self.proc.kill()
                    self.proc.wait(timeout=2)
            except (OSError, subprocess.SubprocessError) as exc:
                LOG.warning("Live VIS process cleanup: %s", exc)
        if self.worker and self.worker.is_alive():
            self.worker.join(timeout=1)
        if self.stage_created:
            try:
                complete = self.status and not self.failed.is_set()
                result = {"clean": bool(complete), "samples": self.samples, "frames": len(list(self.stage.glob("frame-*.png")))}
                temporary = self.stage / ".status.tmp"
                temporary.write_text(json.dumps(result), encoding="utf-8")
                temporary.replace(self.stage / "status.json")
                LOG.info("Live VIS complete: %s", result)
            except Exception as exc:
                LOG.warning("Cannot save live VIS status: %s", exc)
        return True
