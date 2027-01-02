# SatNOGS Client Docker (trixie + Latest SoapySDR)

This is a customized Docker image for SatNOGS client based on `knegge/satnogs-client-docker` addons, updated for Debian trixie and latest SoapySDR.

## Changes from Original

1. **Debian trixie** base image (from bookworm)
2. **Latest SoapySDR** (2.1.5.2)
3. **Updated packages**: `libtiff5` → `libtiff6` for trixie compatibility
4. **Target Docker Hub**: `antzi/satnogs-client:lsf-addons`

## Prerequisites

- Docker installed and running
- Docker Hub account (username: `antzi`)
- Logged in to Docker Hub: `docker login`

## Building the Image

Development/experimental work goes to the `lsf-dev-addons` tag; the stable
`lsf-addons` tag is only updated once a change is validated on station.

```bash
cd ~/Desktop/SatNOGS/docker
./build.sh                        # builds + pushes antzi/satnogs-client:lsf-dev-addons
TAG=lsf-addons ./build.sh         # build/push the stable tag
NO_PUSH=1 ./build.sh              # build locally without pushing
```

## Features

- Full SatNOGS client with all addons
- SDRplay RSPduo support (hwVer 6)
- gr-satellites integration
- Image decoding (Geoscan, StratoSat, CAS-5A, etc.)
- Meteor-M2 demodulator
- SatDump integration
- Direwolf APRS decoder
- Bandscan capabilities
- GPIO control (MCP2221)

## Configuration

Create a `station.env` file with your station settings:
```bash
SATNOGS_STATION_ID=YOUR_STATION_ID
SATNOGS_SOAPY_RX_DEVICE=driver=sdrplay
SATNOGS_ANTENNA=A
```

## Running

```bash
docker run -d \
  --name satnogs \
  --device /dev/bus/usb \
  --device-cgroup-rule 'c 189:* rwm' \
  -p 57356:57356/udp \
  -v satnogs-data:/var/lib/satnogs-client \
  antzi/satnogs-client:lsf-addons
```
## Optional SDRplay backend: LibMiriSDR-6

The common image installs an independent `mirisdr` SoapySDR module from
[LibMiriSDR-6](https://github.com/BertoldVdb/libmirisdr-6) (pinned commit).
Linux builds link the library privately into the module and retain existing
legacy modules and the optional vendor `sdrplay` driver. The public image does
not need the proprietary SDK for the `mirisdr` backend.

Use exactly one driver per physical receiver, for example:

    SATNOGS_SOAPY_RX_DEVICE=driver=mirisdr,usb_port=1:3,probe_serial=false,rom_on_close=true

Choose the actual port from `SoapySDRUtil --find="driver=mirisdr,probe_serial=false"`.
The module defaults to not reading the serial from ROM on generic enumeration,
and returns to ROM on close; explicitly probing the EEPROM serial can
briefly claim USB. Do not write firmware into EEPROM. Select the vendor driver
with `driver=sdrplay,serial=...` in a locally built SDK image. Recreate the client container after changing the selected backend so the
previous backend and its service are stopped. Do not mix the two backends
for one receiver in a frequency-to-device map, or run independent vendor API
services against an active LibMiri receiver. The vendor service is started
only for the selected vendor backend. Check the actual gain, bandwidth and
antenna settings: the drivers expose different gain stages and filter
choices; do not copy vendor RFGR/IFGR values unchanged.
The source and license notices are installed under
`/usr/share/doc/libmirisdr-6`. Hardware streaming and handover were tested on a Raspberry Pi 3B with
an RSP1B on 2027-01-02: SDRplay -> LibMiri -> SDRplay, each with
2,097,152 received samples at 2 MS/s and 137.9 MHz with no read errors.
The official driver selected 600 kHz bandwidth, while LibMiri selected
1.536 MHz for the same requested bandwidth. The test did not establish
equal gain, SNR, or full observation throughput; validate those separately
before opting a station into the alternate backend.

## Tracking performance

For a fixed antenna set `SATNOGS_ROT_ENABLED=False`; rotator tracking is disabled
while Doppler corrections continue unchanged. The frequency worker computes only
range/range rate; when rotation is enabled the independent tracking worker still
updates azimuth/elevation at its normal interval.

The image defaults to `OPENBLAS_NUM_THREADS=1` to avoid busy-spinning helper
threads between the small, frequent tracking calculations. Override it explicitly
in the station environment if a different value is required. This setting does
not change Doppler or pointing accuracy, update intervals, or GNU Radio thread
settings. On a Pi 3B field test, client CPU time fell from 93.3% to 6.8% of one
core (combined tracking and BLAS changes, with different LRPT rates).
The default rotator-enabled setting is unchanged.

## Automatic SSTV decoder (VIS)

The existing SSTV flowgraph produces FM audio, waterfall and a legacy
PD120-only image. The add-on post-observation hook now runs a native
`satnogs-sstv-decode` decoder on that exact observation's audio. It detects
the transmitted SSTV mode from VIS (Robot 36/72, PD modes, Martin, Scottie,
Wrasse and Pasokon), supports multiple transmissions, and publishes only
complete automatically identified images as ordinary `data_<id>_*.png`
artifacts. No frequency-specific or satellite-specific mode assumption is
made.

The existing flowgraph, audio, IQ recording, scheduler and capture settings
are untouched. If VIS cannot be decoded, the input is missing, the decoder
is unavailable, or the timeout expires, normal upload continues with the
existing legacy output. If a valid new VIS image is decoded, matching old
PD120 PNGs from that observation still in the spool are moved to
`SATNOGS_OUTPUT_PATH/sstv-legacy/` (not deleted), outside the uploader's
top-level file scan. Already uploaded legacy pictures cannot be withdrawn.
Other observation files are not changed. Keep an eye on and clean up this
local legacy archive according to your station's retention policy.

No settings are needed beyond the existing post hook. Optional station env:
```sh
SSTV_DECODE_ENABLED=true  # default; false restores legacy-only behavior
SSTV_DECODE_TIMEOUT=20    # total synchronous hook budget, seconds (5–90)
```

Offline replay on an installed add-on image (audio can be OGG, WAV, or
other FFmpeg-supported input):
```sh
sstv_decode.py decode recording.ogg /tmp/sstv-images
sstv_decode.py decode iq_15786467_66560.raw /tmp/sstv-images --iq-rate 66560
```
The second command assumes **Doppler-corrected** ci16_le complex IQ,
interleaved I then Q, with the supplied true sample rate. It applies a
4 kHz complex lowpass, FM phase discrimination, SSTV audio filter and
12 kHz resampling in bounded chunks. It does not modify the source
recording. Do not feed real RF or differently encoded IQ with this option.

The Rust CLI is built natively in a separate Rust image stage, using
a pinned MIT-licensed `sstv` upstream revision
`becf18d13a3feeec2ffc6a440168e6a4ba0945c0` from
https://github.com/unexcellent/sstv; `Cargo.lock` pins dependencies.
It does not depend on a Python ABI-specific SSTV wheel, so the same source
can be built natively for amd64/arm64/armv7. Native Rust minimum is 1.88.
FFmpeg, NumPy and SciPy are installed in the add-on image.

Regression checks:
```sh
cd addons/sstv-decoder
cargo test --locked --release
cd ../..
python3 -m unittest discover -s addons/tests -p test_sstv_post.py
```
The native test constructs a synthetic Robot 36 + PD120 transmission,
checks both dimensions and a simple color pattern, and verifies that
noise and truncated images do not generate output. The Python tests check
observation scoping, preserved originals, and fail-open behavior. The
decoder was also exercised on both actual ISS SSTV observations 15786462
and 15786467 (OGG and archived ci16_le IQ), with one complete Robot36 image
from each. Actual received images and recordings are not part of this repo.

### Isolated ARM64 development test build

Use the existing locally supplied SDRplay API installer as
`addons/sdrplay_api.run` (not committed). The following example builds only
the ARM64 client image locally; it does not push an image or build the
scheduler. SatDump is optional and its existing build is unchanged; this
SSTV test build deliberately leaves it disabled to bound resources.

```sh
docker buildx build --platform linux/arm64 --load \
  --build-arg INSTALL_SDRPLAY=1 --build-arg BUILD_SATDUMP= \
  -t satnogs-client:lsf-dev-sstv-test-arm64 addons
```
