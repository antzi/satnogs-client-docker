#!/usr/bin/env python3
"""VIS-aware SSTV post-processing, using native satnogs-sstv-decode."""
import argparse
import datetime as dt
import logging
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import time
import wave

LOG = logging.getLogger("sstv")
MAX_SECONDS = 3600
DECODER = "satnogs-sstv-decode"
SAMPLE_RATE = 12000
TIMESTAMP = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}[-:][0-9]{2}[-:][0-9]{2}(?:Z|[+-][0-9]{4})?")

def audio_wav(source, target, timeout=30):
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(source),
                    "-t", str(MAX_SECONDS), "-ac", "1", "-ar", str(SAMPLE_RATE),
                    "-c:a", "pcm_s16le", str(target)], check=True, timeout=timeout)

def iq_wav(source, target, rate):
    """Read little-endian interleaved signed 16-bit IQ in bounded chunks."""
    import numpy as np
    from scipy import signal
    size = source.stat().st_size
    if not 12000 <= rate <= 500000 or not size or size % 4 or size > MAX_SECONDS*rate*4:
        raise ValueError("Invalid ci16_le IQ size or sample rate")
    data = np.memmap(source, dtype="<i2", mode="r").reshape(-1, 2)
    n = len(data)
    # Phase discriminator on narrow FM, then retain SSTV audio tones.
    lp = signal.butter(5, 4000, fs=rate, output="sos")
    bp = signal.butter(4, [1000, 2500], fs=rate, btype="bandpass", output="sos")
    g = math.gcd(rate, SAMPLE_RATE)
    up, down = SAMPLE_RATE//g, rate//g
    step, pad = rate*5, rate
    with wave.open(str(target), "wb") as out:
        out.setparams((1, 2, SAMPLE_RATE, 0, "NONE", "not compressed"))
        for start in range(0, n, step):
            end = min(start+step, n)
            lo, hi = max(0, start-pad), min(n, end+pad+1)
            raw = data[lo:hi].astype("float32")
            z = raw[:, 0] + 1j*raw[:, 1]
            z = signal.sosfiltfilt(lp,z)
            fm = np.angle(z[1:]*np.conj(z[:-1]))
            a = signal.sosfiltfilt(bp,fm)
            a = signal.resample_poly(a,up,down)
            l = (start-lo)*SAMPLE_RATE//rate
            r = (end-lo)*SAMPLE_RATE//rate
            out.writeframes(np.clip(a[l:r]/math.pi*32767,-32768,32767).astype("<i2").tobytes())

def decode(source, output, rate=None):
    if not source.is_file() or source.is_symlink():
        raise ValueError("Input must be an existing regular file")
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".sstv-", dir=output) as temp:
        t = Path(temp)
        wav = t/"input.wav"
        if rate is None:
            audio_wav(source,wav)
        else:
            iq_wav(source,wav,rate)
        subprocess.run([DECODER,str(wav),str(t)],check=True,timeout=60)
        frames = sorted(t.glob("frame-*.png"))
        return publish(frames, output)

def publish(frames, output):
    # Manual CLI names are unique and never clobber prior results.
    if not frames:
        return []
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    paths=[]
    for i, frame in enumerate(frames,1):
        p = output/f"sstv_{stamp}_{i:03}.png"
        os.link(frame,p)
        paths.append(p)
    return paths

def live_frames_for(output, oid, timestamp):
    """Return complete native images from the observation-specific live spool."""
    parent = output / ".sstv-live"
    stage = parent / f"{oid}-{timestamp}"
    if parent.is_symlink() or stage.is_symlink() or not stage.is_dir():
        return None, [], False, False
    frames = sorted(p for p in stage.glob("frame-*.png")
                    if p.is_file() and not p.is_symlink() and p.stat().st_size
                    and re.fullmatch(r"frame-[0-9]{3}\.png", p.name))
    clean = False
    try:
        status = json.loads((stage/"status.json").read_text(encoding="utf-8"))
        clean = status.get("clean") is True and status.get("frames") == len(frames)
    except (OSError, ValueError, AttributeError):
        pass
    return stage, frames, clean, (stage/"published.json").is_file()

def post(args):
    oid, timestamp, script = args.observation_id, args.timestamp, args.script
    if not re.fullmatch(r"[1-9][0-9]{0,18}",oid) or not TIMESTAMP.fullmatch(timestamp):
        raise ValueError("Invalid observation ID or timestamp")
    if not script.startswith("satnogs_sstv") or not script.endswith(".py"):
        return
    if os.getenv("SSTV_DECODE_ENABLED","true").lower() not in ("true","yes","1"):
        return
    output = Path(os.getenv("SATNOGS_OUTPUT_PATH","/tmp/.satnogs/data"))
    live_stage, live_frames, live_clean, already_published = live_frames_for(output, oid, timestamp)
    if already_published:
        LOG.info("SSTV observation %s already published from live/post-decode stage", oid)
        return
    audio = output/f"receiving_satnogs_{oid}_{timestamp}.out"
    if not audio.is_file():
        audio = output/f"satnogs_{oid}_{timestamp}.ogg"
    # Prefer the verified complete live result, never decode and publish it a
    # second time from OGG. If the live branch fails, the recorded audio is
    # authoritative; use surviving complete live frames only when offline
    # recovery fails or has no result. No partial frames are published.
    with tempfile.TemporaryDirectory(prefix=f".sstv-{oid}-",dir=output) as tmp:
        t = Path(tmp)
        frames = live_frames if live_clean and live_frames else []
        method = "live" if frames else "recorded audio"
        if not frames and audio.is_file() and not audio.is_symlink() and shutil.which(DECODER):
            wav=t/"input.wav"
            budget = min(90, max(5, int(os.getenv("SSTV_DECODE_TIMEOUT", "20"))))
            deadline = time.monotonic() + budget
            try:
                audio_wav(audio,wav,timeout=budget)
                subprocess.run([DECODER,str(wav),str(t)],check=True,
                               timeout=max(0.1, deadline-time.monotonic()))
                frames=sorted(t.glob("frame-*.png"))
            except Exception:
                if not live_frames:
                    raise
                LOG.warning("Recorded audio fallback failed for %s; using complete live frame(s)",oid)
        if not frames and live_frames:
            frames=live_frames
            method="live (recovered complete frame)"
        if not frames:
            if not audio.is_file() or audio.is_symlink():
                LOG.warning("No completed audio for observation %s",oid)
            elif not shutil.which(DECODER):
                LOG.warning("Native decoder missing; retaining legacy outputs")
            else:
                LOG.info("No complete VIS image for %s; keeping any existing legacy output",oid)
            return
        # The old flowgraph uses data_<id>_<timestamp>.png or receiving_data...
        # Preserve these separately in the app directory before uploader scans
        # data. Never match a different observation or remove a non-PNG file.
        now = dt.datetime.now(dt.timezone.utc)
        stamp = now.strftime("%Y%m%dT%H%M%S.%fZ")
        # Same filesystem as the uploader's spool; the uploader is not recursive.
        archive = output/"sstv-legacy"/f"{oid}-{stamp}"
        old=[]
        pat=re.compile(rf"(?:receiving_)?data_{oid}_(?:[0-9]{{8}}|[0-9]{{4}}-[0-9]{{2}}-[0-9]{{2}})T(?:[0-9]{{6}}|[0-9]{{2}}-[0-9]{{2}}-[0-9]{{2}})(?:\.[0-9]+)?Z?\.png")
        # Also match the old observer's own exact receiving_data timestamp.
        exact={f"receiving_data_{oid}_{timestamp}.png",f"data_{oid}_{timestamp}.png"}
        for p in output.iterdir():
            if p.is_file() and not p.is_symlink() and (pat.fullmatch(p.name) or p.name in exact):
                old.append(p)
        archive.mkdir(parents=True, exist_ok=False)
        moved=[]; created=[]
        try:
            for p in old:
                dst=archive/p.name
                try:
                    p.rename(dst)
                except FileNotFoundError:
                    # The normal uploader can race with the hook; do not fail
                    # the new result just because a legacy file was sent.
                    continue
                moved.append((p,dst))
            for i,frame in enumerate(frames,1):
                frame_stamp=(now+dt.timedelta(microseconds=i)).strftime("%Y%m%dT%H%M%S.%fZ")
                name=output/f"data_{oid}_{frame_stamp}.png"
                os.link(frame,name)
                created.append(name)
        except Exception:
            for p in created: p.unlink(missing_ok=True)
            for original,dst in moved:
                if not original.exists(): dst.rename(original)
            raise
        # Mark the exact observation only after all complete output files exist.
        # The live path is deliberately private until this single post hook.
        if live_stage is not None:
            marker = live_stage / ".published.tmp"
            marker.write_text(json.dumps({"method":method,"count":len(created)}),encoding="utf-8")
            marker.replace(live_stage / "published.json")
            for frame in live_frames:
                frame.unlink(missing_ok=True)
        LOG.info("Observation %s: %d complete automatic VIS image(s) from %s; %d legacy file(s) preserved in %s",
                 oid,len(created),method,len(old),archive)

def main():
    logging.basicConfig(level=logging.INFO,format="%(name)s - %(levelname)s - %(message)s")
    p=argparse.ArgumentParser(description=__doc__)
    subs=p.add_subparsers(dest="command",required=True)
    m=subs.add_parser("decode",help="Decode recorded audio or ci16_le IQ")
    m.add_argument("source",type=Path); m.add_argument("output",type=Path)
    m.add_argument("--iq-rate",type=int)
    h=subs.add_parser("post",help="SatNOGS post-observation hook")
    h.add_argument("observation_id");h.add_argument("timestamp");h.add_argument("script")
    args=p.parse_args()
    try:
        if args.command=="post":
            post(args)
        else:
            paths=decode(args.source,args.output,args.iq_rate)
            for path in paths: print(path)
    except Exception as exc:
        LOG.warning("SSTV processing failed: %s",exc)
        return 1
    return 0
if __name__=="__main__":
    raise SystemExit(main())
