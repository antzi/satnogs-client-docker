# Changes: `knegge/satnogs-client` base → `antzi/satnogs-client:lsf-addons`

This document records the complete delta introduced on top of the upstream
knegge/satnogs-client docker image to reach `antzi/satnogs-client:lsf-addons`
(dev twin: `lsf-dev-addons`). Each item includes the motivation and, where a
change was driven by a real field failure, the observed symptom and how it was
verified.

The majority of these changes pre-existed in this repo; changes made during the
debugging work documented in the "Field failures" sections (obs-level validation
of the METEOR LRPT pipeline on RSPduo stations sn4094/sn4272) are explicitly
flagged as **session changes**.

---

## Unreleased

- Reserve LRPT UDP decoding for Meteor. Both gr-satellites paths skip LRPT. The generated flowgraph and Meteor share the `UDP_READ_PORT2` override or default to `UDP_DUMP_PORT + 2`.
- Stop managed auxiliary descendants before opening any SDR receiver. Confirm a transient SDRplay probe timeout before restarting the service and allow bounded per-probe and overall timeout settings.

- Gate SDRplay observations on USB node access, a responsive API service, and a successful Soapy probe of the selected receiver. Stop and wait for managed auxiliaries first. Attempt at most one service recovery within the observation-start budget.
- Mount the USB bus dynamically in the Compose examples. Keep the USB character-device rule and existing station configuration.
- Route LRPT through the dedicated executable `satnogs_lrpt.py`. Record CS16 IQ from the wideband Doppler path at 288 kS/s for 72 kbaud or 320 kS/s for 80 kbaud. Preserve the narrowband FM path and the IQ naming controls.
- Use a local BuildKit secret for optional SDRplay installation. Default to local builds and require explicit publish mode. Pin the base indexes, scheduler source and patched Meteor tools.
- Added mocked recovery and build tests plus image-patch tests using synthetic IQ. Built both amd64 images locally without SDRplay or SatDump. Receiver hotplug, RF observations and Meteor image reception remain field checks.

The sections below describe the baseline import and its historical field observations.

## 1. Platform / base image

| Change | Motivation |
|---|---|
| `libtiff6` and updated builder/client package sets | The validated pinned client base is Debian bookworm. Builder deps include `gnuradio-dev`, `libsoapysdr-dev`, USB/serial tooling; client deps include `direwolf`, `soapyremote-server`, `imagemagick`, `netcat-openbsd`, `zstd` |
| Normalize the `satnogs-client` user to UID/GID 999 | The base image may use a different UID, and a conflicting group (e.g. `systemd-journal`, which historically owns GID 999) may already exist. Step walks conflicting groups to another free GID and re-chowns the filesystem so the persistent `/var/lib/satnogs-client` volume and runtime user always agree on ownership |
| Purge system `python3-matplotlib` | Its old `Axes3D`/`matplotlib.backends.backend_agg` symbols clash with the pipx venv copy of matplotlib and crash the client's waterfall plotting on import |
| `HOME`/`MPLCONFIGDIR`/`XDG_CACHE_HOME` → `/var/lib/satnogs-client/.cache` + pre-created `matplotlib`/`fontconfig` dirs | The client writes an FFTW wisdom lockfile and matplotlib/fontconfig caches; under the container default these landed in an unwritable home and broke plotting/processing |
| `packages.pip`: `pymcp2221` | Python driver for the MCP2221 GPIO/ADC bridge used by station rotor/park control |

## 2. SDR device support (builder stage → `/target`)

| Change | Motivation |
|---|---|
| SoapySDR 0.8.1 built from source | Newer than what the base image ships |
| SDRplay API 3.15 (*optional*, `--build-arg INSTALL_SDRPLAY=1`): `sdrplay_apiService` + `libsdrplay_api.so.*` + headers, installed with `MAJ` symlinks | RSPduo (hwVer 6) support. The API is split: the service daemon owns the USB device and the client library talks to it over a shared-memory/IPC segment — so *both* layers must be present and the service must be up before the client opens a device |
| SoapySDRPlay3 v0.5.1 (built only when the SDRplay API is present), staged into `lib/{aarch64,x86_64}-linux-gnu/SoapySDR/modules0.8/` | Looks up the module per-architecture on both station platforms |
| mirisdr (`libmirisdr-5`) + SoapyMiri | Mirics-based dongle support |
| SoapyRTLTCP | Network RTL-TCP remotes |
| kalibrate-rtl, rx_tools (`rx_fm`/`rx_power`/`rx_sdr`), rffft (strf) | Frequency calibration and wideband spectrum tooling |
| GNU Radio `conf.d` tuning files | GR 3.10 block/module preferences |

**Field failure (sample rate) — motivates the station env below, not the image:**
First failing obs on this project (14750276, METEOR LRPT) died at stream start
with `activateStream() - Init() failed: sdrplay_api_Fail`. Probe/build evidence
established that `SATNOGS_RX_SAMP_RATE=2.048e6` is **rejected** by
SoapySDRPlay3 v0.5.1 for an RSPduo opened in mode `Unknown` (device string
`driver=sdrplay`, antenna `A`): `Settings.cpp:920-955`
`getInputSampleRateAndDecimation()` returns -1 for an RSPduo not in
`Single_Tuner` (ST) tuner mode, so `setSampleRate()` logs
`invalid sample rate. Sample rate unchanged.` and `sdrplay_api_Init()` ends in
`sdrplay_api_Fail`. On-station confirmation on sn4272:
`listSampleRates` advertises 2.048e6, but the probe showed
`2048000.0 -> NOT APPLIED (rejected)` vs `2000000.0 -> ACCEPTED`. The supported
set for mode-Unknown tops out at 2e6 (2.048e6 needs tuner mode ST).

**Fix (station env, applied to both 4094 and 4272):** `SATNOGS_RX_SAMP_RATE=2e6`.
Nothing in the image needed to change for this; 2e6 comfortably carries the
~160 kHz LRPT band and is confirmed accepted by the RSPduo.

## 3. LRPT client support (build-time Python patches) — superseded

The original LRPT-to-FM routing and `has_baudrate: False` entry below are historical. The current dispatcher selects the dedicated LRPT flowgraph and forwards baudrate.

The upstream client has no LRPT mode. One `RUN` block patches six files; each
is traceable to a failure mode of the meteor pipeline:

| File | Change | Motivation |
|---|---|---|
| `satnogsclient/radio/flowgraphs.py` | Register `'LRPT': 'satnogs_lrpt.py'` script and an `LRPT` mode (`has_baudrate: False, has_framing: False`) | The client refuses unknown transmitters; GRC dispatch needs the script name lookup |
| `satnogsclient/radio/flowgraphs.py` | IQ dump path in the old convention `iq_<obsid>_<samprate>.raw`: forward `iq-file-no-suffix`, build `iq-file-path` from `IQ_DUMP_FILENAME` + `observation_id` + `iq_sampling_rate` | Existing station tooling expects the classic name, not the `_cs16_<utc>` flavour |
| `satnogsclient/observer/observer.py` | Call `find_sample_rate(str(self.baud), script)` and pass `observation_id=` + `iq_sampling_rate=` into the Flowgraph | Feeds the IQ naming path (and computes the right sps for LRPT IQ) |
| `satnogsclient/settings.py` | Expose `IQ_DUMP_RENAME` | Runtime toggle for the renaming |
| `satnogsclient/radio/grsat.py` | `find_sample_rate`: `_lrpt` → `4 * baudrate` | The generic path returned the 48 kHz audio rate; LRPT needs 4 samples/symbol (288 k for 72 kbaud, 320 k for 80 kbaud). Wrong rate silently breaks demod clock recovery |
| `flowgraph_dispatcher.py` | `LRPT` mode routed to `satnogs_fm.py` (the FM flowgraph) instead of gr-satellites-only handling | `satnogs_fm.py` is the flowgraph we extend with the wideband tap + waterfall; LRPT must land there |
| `flowgraph_dispatcher.py`, `zmq_subs/helper_functions/parsers.py`, `zmq_iq_sub.py` | Optional `--iq-file-no-suffix`; with it `zmq_iq_sub` writes exactly `<prefix>.raw`, otherwise unchanged | Clean IQ filenames for post-processing |

## 4. `meteor_demod` / `meteor_decode` (addons + patches)

| Change | Motivation |
|---|---|
| `meteor_demod` built (CLI: `--batch --quiet -O 8 -f 128 -s <samp> -r <symrate> -m oqpsk --bps 16 --stdout`; reads raw headerless stdin) | OQPSK LRPT demodulator; the `udp2ishort | meteor_demod | meteor_decode` pipeline is the decode core |
| Patch: new `message_stderr()`; batch messages/`@@` lines go to **stderr**, and `--stdout` mode no longer forces `quiet` | In `--stdout` the status lines were interleaved into the symbol stream and corrupted it, and quiet hid the lock status. Now lock/carrier/symbol-rate stays visible in the obs log while stdout carries cleansoft bits |
| Patch: remove `-march=native` / `-mcpu=native` from `CMakeLists.txt` | Documented project reason: build-host-native instructions SIGILL on the station's Cortex-A53; produces one portable binary for ARMv8/x86_64 |
| `meteor_decode` built + same portable-flag patch | LDPC/Viterbi LRPT decoder reading the demod soft-bit stream |
| `ssdv` (@daniestevez: DSLWP + JY1SAT modes) | SSDV image decoding |
| `aptdec` | NOAA APT imagery |
| SatDump (optional, headless CLI, `-DBUILD_GUI=OFF`, scripting plugin) | General-purpose decoder for manual/deep processing |

## 5. `satnogs_fm.py` — wideband LRPT tap (image patch, part pre-existing) — superseded

The stock flowgraph taps **doppler-corrected audio** (`doppler_compensation_0`
at 48 kHz) for the UDP wiretap, the waterfall and the demod path — 48 kHz cannot
carry the ~160 kHz LRPT OQPSK band used by `meteor_demod`.

- **Session change: waterfall widening (final component).** The obs waterfall
  (`satnogs.waterfall_sink`) is created at `audio_samp_rate=48000` and fed from
  the audio-path doppler block, so every obs waterfall was capped at **±24 kHz**
  with no way to confirm the LRPT band on the public obs page. The client's
  renderer is agnostic: `satnogsclient/waterfall.py` reads a header
  (`timestamp, nchan, samp_rate, nfft_per_row, center_freq, endianness`) and
  plots `freq = linspace(-0.5*samp_rate, +0.5*samp_rate, nchan)`. The patch
  therefore: for `baudrate > 0`, create the sink at
  `udp_dump_rate if baudrate > 0 else audio_samp_rate` and connect it from
  `doppler_compensation_1` (the wideband path); for non-LRPT keep the original
  48 kHz feed. Result: LRPT waterfalls render **±160 kHz** at 320 kS/s with the
  1024-pt FFT. Verified on obs 14750142 (band centered, well defined).

- **Pre-existing (see `RUN python3 << 'PATCH_EOF'` block):**
  - `--baudrate` arg; `udp_dump_rate = (4 * baudrate) if baudrate > 0 else
    audio_samp_rate`.
  - Second doppler chain `doppler_compensation_1 @ udp_dump_rate` →
    `network_udp_sink_1` on `udp_dump_port + 2` (57358), so `meteor_demod`
    receives full-rate I/Q as `CF32` over UDP while the original 57356 audio
    tap stays untouched for non-LRPT obs.
  - A **separate** `rigctl_doppler_correction` object `variable_rigctl_1` for
    the second doppler block: `doppler_correction_cc` calls `rig_open()` on
    `start()`, so sharing one object would have opened the rig twice (and the
    second `rigctl` param set mirrors `rig_pathname`).

## 6. SDRplay service reliability (`scripts/satnogs-pre`) — superseded

The hook-based recovery below is historical. The observer now owns the bounded receiver gate, including auxiliary release and the Soapy receiver probe.

Second field failure, on 4094 obs 14765430: `sdrplay_api_Open() Error:
sdrplay_api_Fail`, `shm_open: No such file or directory`, then `RuntimeError:
no available RSP devices`. Reproduced locally against the amd64 lib: with the
service down the client prints **exactly** `shm_open: No such file or
directory` and `sdrplay_api_Open` returns rc=1. Root cause: the old
`ensure_sdrplay_service` killed the `sdrplay_apiService` **before every obs**
and then slept only 1 s — a cold-start race where the client opened the API
before the service had bound its shared-memory segment.

Rewrite:
- `readiness_probe()`: load `libsdrplay_api.so*` via ctypes, call
  `sdrplay_api_Open()` then `Close()`; exit 0 only on success — a *functional*
  health check, not a process check.
- Keep a **running and healthy** service untouched (no more kill-per-obs).
- Only restart when the service is absent or the probe fails; wait up to
  **30 × 1 s** for real readiness before giving up (exit 1), instead of 1 s.

Rolled into image digest `sha256:5fbac771…`; verified in the pushed artifact
(readiness_probe present) and in the field on obs 14765459 (FSK pass, clean):
`Pre-observation script … sdrplay_apiService already running and healthy`,
device opened, no Init/Open errors, artifacts uploaded. The compose `command`
(`sdrplay.sh check-sdr.sh satnogs-client`) is deliberately unchanged: the boot
warm-up (`sdrplay_apiService &`) plus SDR probe gate stays, and the new
ensure-logic now detects that warm service as healthy instead of racing it.

## 7. Meteor pipeline (`scripts/meteor.sh`, `grc/udp2ishort.py`) — demod polarity toggle is a **session change**

- Pipeline: `udp2ishort.py -p <udp_dump_port+2>` → `meteor_demod --batch
  --quiet -O 8 -f 128 -s <SAMP> -r <SYMRATE> -m oqpsk --bps 16 --stdout` →
  `meteor_decode` (which also emits `--int` interlace at 80 kbaud). `SAMP` is
  resolved as `4 * baudrate` for `_lrpt` (`find_samp_rate.py`/`grsat.py`).
  Obs log banner: `Meteor demod+decode: SAMP=… SYMRATE=… UDP_PORT=57358`.
- `udp2ishort.py` (from `grc/`, copied to `/usr/bin`): UDP `CF32` →
  `multiply_const_cc(16768)` → `complex_to_interleaved_short` → `/dev/stdout`,
  i.e. raw interleaved int16 with **no WAV header** (correct: `meteor_demod`
  treats a missing WAV header as "raw input" and uses the CLI `-s` rate —
  confirmed by reading `main.c`).
- **Session change:** env-gated **`METEOR_INVERT`** (`1`/`true`/`yes`) inserts
  `blocks.conjugate_cc()` between the UDP source and the multiplier → runtime
  spectrum-polarity flip. Background: obs 14750617 (M2-4, 80 kbaud) streamed
  the whole wideband pass cleanly (1,112,413 pkts / 1.63 GB, 125/125 pipeline
  intervals with data) yet `meteor_demod` never locked (`Carrier: +3175.2 Hz`,
  `Symbol rate: 80019.1 Hz`, `Locked: No`, `MPDUs received: 0`). Because this
  demod fork has no invert option, an inverted spectrum (carrier tracking + PLL
  never acquiring ≈ classic inversion signature) was the prime suspect, hence
  the toggle. Default is off; obs 14750142 later locked **without** it, so the
  M2-4 no-lock is now judged more likely pass-quality than polarity — the
  toggle stays as the A/B experiment for the next M2-4 pass.
- `scripts/satnogs-post`: per-obs diagnostics printed into the obs log —
  kernel UDP socket stats (bound bytes/queues for 57356/57358 from
  `/proc/net/udp`), pipeline fill (`[udp2ishort] pkts=… bytes=… buf=…`,
  `pipeline intervals: N empty, M with data`), demod lock status
  (`Carrier:/Symbol rate:/Locked:`), decoder stats (`MPDUs received:
  …`, `vit(avg)`, `rs(sum)`), and image existence. This turns every pass into a
  self-diagnosing record.

## 8. Validation log (field observations, this project)

| Obs | Satellite / mode | Result | What it proved |
|---|---|---|---|
| 14750276 | METEOR LRPT | Init failed (`sdrplay_api_Fail`) | Sample-rate rejection root cause (§2) |
| 14765430 | — (4094) | `shm_open: No such file…` | Service cold-start race (§6) |
| 14765459 | FSK (UND ROADS 2) | clean, artifacts uploaded | `satnogs-pre` readiness fix; `Total frames: 0` = weak pass, not failure |
| 14750617 | M2-4, 80 kbaud | SDR+UDP fully clean, demod never locked | Wideband tap proven (1.63 GB); polarity/quality investigation (§7) |
| 14750142 | M2-3, 72 kbaud | **Locked**, 321 MPDUs / 376 lines, partial composite PNG, waterfall ±160 kHz | Full pipeline end-to-end success; waterfall widening verified; no inversion needed |

Obs 14750142 specifics: lock window mid-pass (`Carrier: -2466 Hz`,
`Symbol rate: 72009.8 Hz`, `Locked: Yes`), dropped before pass end (back to
`+332.2 Hz`, `Locked: No`); `Onboard time elapsed 00:00:57.863`; udp2ishort
≈ 989 k pkts / 1.456 GB with a stable ~0.5 MB buffer (no drops, no empty
pipeline intervals). The partial composite is the direct consequence of the
partial lock (SNR/elevation), not of the plumbing.

## 9. Operations scripts (image-delivered)

`grsat.py` (gr_satellites wrapper: `--samp_rate 4*baudrate`, `--iq --udp
--udp_raw`, KISS→JSON frame export, per-obs logs), `satdump.sh`, `bandscan.sh`,
`direwolf.sh`, `rotor-park.sh`, `gpio.py` (MCP2221, env-gated), `meminfo.py`,
`find_samp_rate.py` (shared `_lrpt → 4*baudrate` logic), `iq_dump_rename.sh`,
`imagedecode.py` (several satellite image formats incl. a **JY1SAT SSDV decode
fix**), `liveupdate-satyaml.sh`, `test-flowgraph.sh`, `process_meteor.py`,
`wf2png.py`, and boot-side `check-sdr.sh` (gate on `SoapySDRUtil --probe`) +
`sdrplay.sh` (warms `sdrplay_apiService`, execs the command chain).

## 10. Image housekeeping / build notes

- `grc/*.py` flowgraph scripts are shipped pre-compiled to `/usr/bin` —
  `grcc` is incompatible with GR 3.10, so flowgraphs are maintained as Python
  here (the `.grc` copies under `flowgraphs/` are reference only).
- Configs copied with correct ownership: `direwolf.conf`, `sat.cfg`
  (gr-satellites), `satdump_cfg.json`.
- `buildx` quirk worth remembering: a multi-platform `--push` build is **not**
  loaded into the local docker daemon — verify a fresh push by
  `docker pull <tag>` first (a stale local tag silently masks image changes).
- Current pushed images: `antzi/satnogs-client:lsf-addons` and dev twin
  `lsf-dev-addons`, both `sha256:c7cc3ea…` (amd64 + arm64 + attestations).
  `build.sh` defaults to the dev tag; `TAG=lsf-addons` / `NO_PUSH=1` override.
- **Auto-scheduler image** (`Dockerfile.scheduler`): builds
  `antzi/satnogs-auto-scheduler:lsf-addons` (and dev twin) on top of the
  upstream `satnogs-auto-scheduler:master` image, upgrading to the latest git
  code. Fixes `KeyError: <satellite_id>` crashes and "Search passes for 0
  satellites" caused by a SatNOGS network API change in late August 2026.
  `build.sh` now builds both images in sequence.

## 11. Known open items

1. **M2-4 no-lock (obs 14750617)** — retest on the next M2-4 pass with the
   widened waterfall: if the band is clearly strong/centered and the demod
   still won't lock, run the A/B with `METEOR_INVERT=1` on one station.
2. **Image completeness** — lock only held for ~58 s mid-pass. Candidate
   levers, in expected order: LNA + 137 MHz pre-filter at the antenna, gain
   A/B on the RSPduo, demod `-O 16 -f 256` (env-configurable), ppm correction
   if carrier residuals are consistent, and multi-pass LRPT merging of the
   partial composites.
## Live automatic SSTV decoding (2027-01-02)
- The generated SSTV flowgraph feeds a new 12 kHz native VIS sink during reception. A short bounded PCM queue isolates the receiver from decoder overload; a stalled or failed decoder never blocks the normal audio/IQ/waterfall branches. Legacy PD120 processing is disconnected whenever native VIS is enabled and installed, preventing pre-hook uploads of invalid PD120 images.
- The native decoder now accepts streamed signed 16-bit little-endian PCM. Complete images are atomically written into an observation-specific private stage before the input closes. The post-observation hook publishes the complete live frame(s) once, or uses the original OGG as a fallback if live decoding fails/incomplete. No old PD120 garbage or duplicate live/offline frame is uploaded in automatic mode.
- `SSTV_DECODE_ENABLED=false` enables the stock legacy path instead. `SSTV_LIVE_ENABLED=false` retains automatic VIS-only post-observation decoding without the live branch. The native decoder must be installed for automatic mode.
- Tested on the actual 15790614 received Robot36 audio, both amd64 and ARM64 GNU Radio replay; the ARM64 station-compatible image decoded the frame before stream EOF (4,745,296 live 12k samples, all 18,981,184 48k audio samples retained, exactly one complete PNG). Full field validation remains a distinct gate.
