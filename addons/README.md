# SatNOGS client and scheduler images

The addons client uses the Debian bookworm SatNOGS client base, SoapySDR **0.8.1**, and optionally the proprietary SDRplay **API 3.15** and the **SoapySDRPlay3 0.5.1** driver module. The client also provides gr-satellites integration, Meteor demodulation and decoding, optional SatDump, Direwolf, bandscan, and MCP2221 GPIO support. The auto-scheduler uses its own Debian trixie base.

## Build and publish

Run `./addons/build.sh` from the checkout. Docker with Buildx is required. `IMAGES` accepts `both` (default), `client`, or `scheduler`. The image names are `${IMAGE_NAMESPACE}/satnogs-client:${TAG}` and `${IMAGE_NAMESPACE}/satnogs-auto-scheduler:${TAG}`. The namespace defaults to `antzi` and the tag to `lsf-dev-addons`. `BUILD_SATDUMP` defaults to `0` for `lsf-addons` and `1` for other tags.

```bash
# Load the native platform images into the local Docker image store.
BUILD_SATDUMP=0 ./addons/build.sh

# Build both architectures for validation. Results stay in the builder cache.
MODE=validate NO_PUSH=1 BUILD_SATDUMP=0 ./addons/build.sh

# Opt in to publishing after Docker Hub login and validation.
MODE=publish IMAGE_NAMESPACE=my-dockerhub-namespace TAG=reviewed-candidate ./addons/build.sh
```

`PLATFORMS` may select `linux/amd64` or `linux/arm64` in any mode. Validation and publishing default to both. The builder needs native workers or working emulation for the requested platforms. `NO_PUSH=1` allows local and validation builds and rejects `MODE=publish` before contacting Docker. `NO_PUSH=0` leaves the selected mode in effect. See the [Buildx exporters](https://docs.docker.com/build/exporters/).

The client and scheduler base indexes, the scheduler source, the patched Meteor tools, and the Soapy releases are pinned. The remaining inherited APT and pip packages, Git default branches, and optional SatDump fork still resolve at build time. Fully reproducible builds would require package snapshots and testing fixed revisions of those addons on both architectures. `medet` builds on amd64 because its Free Pascal source uses x86 assembly.

### Optional SDRplay installer

`INSTALL_SDRPLAY=0` is the default and needs no installer. For an SDRplay client, obtain a Linux API 3.15 installer from SDRplay under its applicable terms. Use a package containing the payload for each target architecture. An API installer at `addons/sdrplay_api.run` is picked up by default when enabled, or `SDRPLAY_INSTALLER` can point to an absolute path outside the checkout. Builds use a BuildKit secret and hash the file for cache invalidation. The installer and extraction intermediates are excluded from image layers and `.run` files are ignored by Git and the build context. See the [SDRplay Hardware API](https://sdrplay.com/hardware-api/) and [Docker build secrets](https://docs.docker.com/build/building/secrets/).

```bash
IMAGES=client INSTALL_SDRPLAY=1 BUILD_SATDUMP=0 \
  SDRPLAY_INSTALLER=/private/path/SDRplay_RSP_API-Linux-3.15.2.run ./addons/build.sh
```

For a direct `docker buildx build` from `addons/`, use `--build-arg INSTALL_SDRPLAY=1 --secret id=sdrplay_installer,src=/absolute/path/to/installer.run --no-cache-filter builder`. The cache filter makes BuildKit recheck the secret when bypassing the script and its installer digest.

An SDRplay-enabled image contains the API daemon and shared library. Removing the installer from layers does not resolve binary redistribution. Permission to distribute this combination through a public or private registry, and any accompanying notice or license obligations, remain unverified. Review the terms for the exact installer and confirm the intended distribution with SDRplay before setting `SDRPLAY_REDISTRIBUTION_CONFIRMED=1` for a publish. Until then use local builds on authorized machines. [SDRplay contact information](https://sdrplay.com/contact-us/).

## USB access and station configuration

Use the [Compose examples](../lsf/docker-compose.yml) or the equivalent `docker run` options. Binding the whole USB bus path and allowing USB character major 189 lets replacement nodes appear when a receiver re-enumerates. The host udev rules must grant write access to the container user or a supplementary group. Map the host's numeric `plugdev` GID with `group_add` or `--group-add` if needed. Keep the receiver's current sample rate, antenna, gain, and Soapy device settings. Include a Soapy `serial=` selector when multiple SDRplay receivers are connected.

```bash
docker run -d --init --name satnogs \
  --env-file station.env \
  --mount type=bind,source=/dev/bus/usb,target=/dev/bus/usb \
  --device-cgroup-rule 'c 189:* rwm' \
  -p 57356:57356/udp \
  -v satnogs-data:/var/lib/satnogs-client \
  antzi/satnogs-client:lsf-addons
```

At observation start, the addons observer passes the frequency-selected Soapy device to its readiness gate. All receiver types stop managed bandscan and Direwolf pipelines first. Each pipeline has its own supervisor, which collects and stops the processes started by receiver and decoder wrappers, including descendants that detach into a new session. The gate requires confirmation that these processes exited before opening the receiver or running any observation hooks. A wrapper that delegates SDR access to an external process or service outside the pipeline cannot be tracked by the supervisor.

For `driver=sdrplay`, the gate checks access to an SDRplay USB node, checks the exact in-container API service executable and its `Open`/`Close` response, and uses `SoapySDRUtil --probe` with the full Soapy selector to discover and open the receiver. `SDRPLAY_USB_PRODUCT_ID` optionally limits the preliminary USB check to one hexadecimal product ID. Soapy performs the final selection, including any configured serial number.

| Setting | Default | Accepted seconds |
| --- | ---: | ---: |
| `SDRPLAY_API_TIMEOUT` | 1 | 1–5 |
| `SDRPLAY_SOAPY_TIMEOUT` | 2 | 1–8 |
| `SDRPLAY_RECOVERY_TIMEOUT` | 10 | 5–30 |

Use whole seconds. The recovery timeout must cover a 1-second USB probe plus the configured API and Soapy probes. Set longer limits within these ranges if probe timeout logs show that a slower host needs more time. The defaults and configuration validation are covered by automated tests. Raspberry Pi 3B probe timings still need hardware measurement.

The service and probes run as the container client user. A healthy service stays running. An API or Soapy timeout on a running service gets one confirmation attempt before a restart. When recovery is needed, the gate makes at most one service start or restart, and waits up to 1 second after SIGTERM and another 0.5 seconds after SIGKILL for the old process to exit before starting a replacement. Checks share the recovery budget, with 250 ms intervals between normal retries. Each auxiliary stop has a 2-second timeout plus 200 ms kill grace. The readiness wrapper caps recovery at 30.7 seconds including kill grace and the observer caps the complete gate at 36 seconds.

A failed auxiliary stop, unavailable SDRplay receiver, or expired observation aborts before decoder, rotator, or flowgraph startup. The client logs the observation ID and the gate prints the failing readiness phase. The regular hook's exit code alone is ignored by upstream. During an aborted observation the post-observation hook does not run. Managed auxiliaries can resume after the next completed observation or through a manual start. Recovery only runs at the observation boundary or through the optional `check-sdr.sh` boot gate. A disconnect during an active observation may lose that observation. The readiness probe opens the selected receiver and the flowgraph activates the stream.

PID-safe process control requires Linux 5.3 or later and Python 3.9 or later, with `pidfd_open`, `pidfd_send_signal`, and `prctl(PR_SET_CHILD_SUBREAPER)` available in the container. The addons base provides Python 3.11. See the [Python pidfd documentation](https://docs.python.org/3/library/os.html#os.pidfd_open) and [Linux subreaper manual](https://man7.org/linux/man-pages/man2/PR_SET_CHILD_SUBREAPER.2const.html).

Use `satnogs-client` as the command to allow observation-time recovery when a receiver is absent at container start. Existing `sdrplay.sh check-sdr.sh satnogs-client` commands still apply the explicit boot gate. `sdrplay.sh satnogs-client` alone warms a directly configured SDRplay receiver at boot and allows the client to start if the warm-up fails. Non-SDRplay observations retain their normal flowgraphs and addon hooks. See the [station guide](../lsf/LSF-GUIDE.md) for hook configuration.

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

## LRPT IQ and Meteor

Network observations explicitly marked `LRPT` select `satnogs_lrpt.py`. Signed 16-bit interleaved I/Q, in native byte order (little-endian on the supported images), comes from the same wideband Doppler-corrected stream as the waterfall and the Meteor UDP tap. The tap defaults to `UDP_DUMP_PORT + 2`. Set `UDP_READ_PORT2` to override the port for both the flowgraph and Meteor. The override must be distinct from `UDP_DUMP_PORT`. Both gr-satellites paths skip LRPT and the Meteor decoder consumes the wideband UDP stream for configured `METEOR_NORAD` entries. The standard audio and UDP tap retain their 48 kS/s path. FM continues to use the stock `satnogs_fm.py` and FSK keeps its existing dispatcher path.

| LRPT symbol rate | IQ sample rate |
| --- | ---: |
| 72,000 symbols/s | 288,000 samples/s |
| 80,000 symbols/s | 320,000 samples/s |

Set `ENABLE_IQ_DUMP=True`, `IQ_DUMP_FILENAME=/srv/iq/iq`, and `IQ_DUMP_RENAME=True` to write `iq_<observation_id>_<sample_rate>.raw`. With renaming disabled, the configured prefix yields a fixed `.raw` file. Mount the selected directory with write access and adequate space. The post hook still supports optional `IQ_DUMP_COMPRESS=True`. The receive sample rate and RF bandwidth must carry the LRPT signal. A correct file rate preserves the expected input to offline tools. Meteor image decoding still depends on reception, modulation details, and decoder lock.

## Upgrade and rollback

1. Record the current client and scheduler image digests, Compose file, and station settings. Preserve the existing volume and outputs. Use a distinct local candidate tag for validation.
2. On a test station, review the USB bind mount, cgroup rule, permissions, and any file overrides. The dispatcher and flowgraphs must be executable (`0755`), including host bind-mounted copies. Remove obsolete dispatcher and FM overrides before testing the image versions.
3. Between passes, recreate the test client with the candidate image. Start with a healthy SDRplay receiver, then disconnect and reconnect it between passes. Check that the bus node changes, the recoverable case opens the selected receiver, and the absent case exits within the documented budget. Validate auxiliary stop and restart, a non-SDRplay observation, and 72/80 kbaud LRPT captures. Check the `4 bytes/sample` file growth and decode offline separately. Follow with the scheduler only if its image is also changing.
4. To roll back, restore the previous image references, Compose file, and overrides, then recreate the affected services between passes. Keep named volumes and outputs. Start with fresh auxiliary PID files in the new container. If `/tmp/.satnogs` is persistent, stop the old container before clearing legacy `bandscan.pid` and `direwolf.pid` files or state left by a supervisor that exited unexpectedly.

## Tests

Run `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s addons/tests -v`. To also exercise the image patches, set `SATNOGS_BASE_FIXTURE` to an extracted, unpatched base tree containing `/usr/bin/satnogs_*.py`, the dispatcher and its entrypoint, and `/opt/pipx/venvs/satnogs-client/lib/python*/site-packages/satnogsclient`, preserving paths and modes. The checks use mocked probes and synthetic IQ bytes. Physical USB recovery, configured stream activation, satellite reception, and Meteor image decoding require separate hardware validation.

In a locally built candidate, run the suite with the pinned base fixture mounted read-only and `SATNOGS_OBSERVER_INTEGRATION=1` using `/opt/pipx/venvs/satnogs-client/bin/python`. Run `test_lrpt_throughput.py` with `/usr/bin/python3` and `SATNOGS_LRPT_SYNTHETIC=1` in an isolated candidate container. This sends a finite synthetic input through the real Doppler blocks and counts CS16 samples and UDP samples on loopback.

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

The SSTV post hook does not change standard SDR flowgraph, audio or scheduler settings. If VIS cannot be decoded, the input is missing, the decoder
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

Use an existing, authorized local SDRplay API installer through the
BuildKit secret (see Optional SDRplay installer). The following example
builds only the ARM64 client in the local Docker image store; it does not
publish or build the scheduler. SatDump is disabled to bound resources.

```sh
IMAGES=client MODE=local NO_PUSH=1 PLATFORMS=linux/arm64 \
  TAG=lsf-dev-sstv-lrpt-iq-test BUILD_SATDUMP=0 INSTALL_SDRPLAY=1 \
  SDRPLAY_INSTALLER=/private/path/SDRplay_RSP_API-Linux-3.15.2.run ./addons/build.sh
```

### IQ disk-space guard

The current client writes the optional IQ file in an independent ZMQ
subscriber. Set `IQ_MIN_FREE_MIB` to a positive whole number of MiB to reserve
space; the default is 1024 MiB. The guard checks available blocks
(`f_bavail`, accessible to the non-root station user) on the configured IQ
output directory before creating/truncating the file, and on the actual
opened output filesystem before writes. It allows enough room for the next
packet plus the reserve. Writes use unbuffered file descriptors, and an
insufficient reserve, a filesystem-check failure, ENOSPC, or EDQUOT stops
only this optional subscriber. Radio reception, ordinary audio, waterfall,
and decoders remain independent. Other simultaneous writers can alter
available space between checking and writing; the OS-level write errors
remain a final guard, not a reservation of disk blocks.

A stopped capture is a partial recording, not an observation failure.
Complete packets already saved remain under the observation-specific raw
filename; a possibly incomplete final packet is truncated when possible.
An explicit IQ guard log identifies the incomplete/skipped result.
Post-processing will not rename old timestamped recordings as the current
observation. With optional `IQ_DUMP_COMPRESS=True`, incomplete captures
stay raw. Complete captures are compressed via a guarded stream on the same
filesystem; if reserve is reached or compression fails, temporary output
is removed and the raw source retained. Existing compressed outputs are not
overwritten. This guard neither deletes old archives nor applies remote
capture policies. Project-specific admission/retention/policy agents, such
as BARES, can be layered separately.

## Optional BARES-specific capture policy

The separate `Dockerfile.bares` image layer adds local read-only grant
validation on top of a verified generic combined image. See
[BARES capture policy](bares/README.md) for configuration, safety boundaries
and test commands. It is not required for ordinary IQ capture.
