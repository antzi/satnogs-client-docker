###############################################################################
# Dockerfile for satnogs-client with addons (lsf-addons)
# Multi-stage build based on knegge/satnogs-client-docker addons
###############################################################################

ARG SATNOGS_IMAGE_TAG=master
ARG REPO_ROOT=librespace
ARG RUST_IMAGE_TAG=bullseye

# Native SSTV decoder; Rust stage independent of the client Python ABI.
FROM rust:${RUST_IMAGE_TAG} AS sstv-rust
WORKDIR /usr/src/sstv-decoder
COPY sstv-decoder .
RUN CARGO_NET_GIT_FETCH_WITH_CLI=true cargo build --locked --release && \
    install -D -m 755 target/release/satnogs-sstv-decode /target/usr/bin/satnogs-sstv-decode && \
    install -D -m 644 LICENSE.sstv-engine /target/usr/share/doc/satnogs-sstv-decode/LICENSE.sstv-engine

###############################################################################
# Stage 1: Builder - compile all addons into /target
###############################################################################
FROM ${REPO_ROOT}/satnogs-client:${SATNOGS_IMAGE_TAG} AS builder
LABEL maintainer="antzi"
WORKDIR /usr/src
USER root

COPY packages.builder .
RUN apt-get update && \
    xargs -a packages.builder apt-get install -qy

RUN mkdir -p /target/usr && rm -rf /usr/local && ln -sf /target/usr /usr/local

# Build SoapySDR 0.8.1 from source (newer than what's in base image)
RUN git clone --depth 1 -b soapy-sdr-0.8.1 https://github.com/pothosware/SoapySDR.git && \
    cd SoapySDR && \
    mkdir build && cd build && \
    cmake .. -DCMAKE_INSTALL_PREFIX=/target/usr && \
    make -j$(nproc) && \
    make install && \
    cd / && rm -rf SoapySDR

# install mirisdr
RUN git clone --depth 1 https://github.com/ericek111/libmirisdr-5.git && \
    cd libmirisdr-5 && \
    cmake -B build -DCMAKE_INSTALL_PREFIX=/target/usr -DCMAKE_BUILD_TYPE=Release && \
    cmake --build build --target install && \
    cd / && rm -rf libmirisdr-5

# install soapymiri
RUN git clone --depth 1 https://github.com/ericek111/SoapyMiri.git && \
    cd SoapyMiri && \
    cmake -B build -DCMAKE_INSTALL_PREFIX=/target/usr -DCMAKE_BUILD_TYPE=Release && \
    cmake --build build --target install && \
    cd / && rm -rf SoapyMiri

# SDRplay services install (optional)
# Place the SDRplay API .run installer as 'sdrplay_api.run' in the build context
# and pass --build-arg INSTALL_SDRPLAY=1 to enable
ARG INSTALL_SDRPLAY=""
COPY sdrplay_api.run /tmp/sdrplay_api.run
RUN if [ -n "$INSTALL_SDRPLAY" ]; then \
        sh /tmp/sdrplay_api.run --noexec --target sdrplay && \
        MAJVERS=3 && \
        DIR=$(dpkg --print-architecture) && \
        VERS=$(ls sdrplay/${DIR}/libsdrplay_api.so.* | sed 's/.*libsdrplay_api.so.//' | head -1) && \
        install -m 755 sdrplay/${DIR}/sdrplay_apiService /target/usr/bin/ && \
        install -m 644 sdrplay/inc/sdrplay_api*.h /target/usr/include/ && \
        install -m 644 sdrplay/${DIR}/libsdrplay_api.so.${VERS} /target/usr/lib/ && \
        ln -sf libsdrplay_api.so.${VERS} /target/usr/lib/libsdrplay_api.so.${MAJVERS} && \
        ln -sf libsdrplay_api.so.${MAJVERS} /target/usr/lib/libsdrplay_api.so && \
        ldconfig && \
        rm -rf sdrplay /tmp/sdrplay_api.run ;\
    fi

# SoapySDRPlay3 from pothosware (requires SDRplay API)
RUN if [ -f /target/usr/include/sdrplay_api.h ]; then \
        git clone --depth 1 -b soapy-sdrplay3-0.5.1 https://github.com/pothosware/SoapySDRPlay3.git && \
        cd SoapySDRPlay3 && \
        cmake -B build -DCMAKE_INSTALL_PREFIX=/target/usr -DCMAKE_BUILD_TYPE=Release && \
        cmake --build build --target install && \
        for arch in aarch64-linux-gnu x86_64-linux-gnu; do \
            mkdir -p /target/usr/lib/${arch}/SoapySDR/modules0.8/ && \
            find /target/usr/lib/SoapySDR -name "*.so" -exec \
                cp {} /target/usr/lib/${arch}/SoapySDR/modules0.8/ \; 2>/dev/null ;\
        done ;\
        cd / && rm -rf SoapySDRPlay3 ;\
    fi

# Add LibMiriSDR-6 as a separate statically linked SoapySDR module.
# Never replace the legacy Miri shared libraries or start the SDRplay service.
RUN --mount=type=bind,source=build-scripts/libmirisdr6.sh,target=/tmp/libmirisdr6.sh \
    sh /tmp/libmirisdr6.sh

# SoapyRTLTCP from pothosware
RUN git clone --depth 1 https://github.com/pothosware/SoapyRTLTCP.git && \
    cd SoapyRTLTCP && \
    cmake -B build -DCMAKE_INSTALL_PREFIX=/target/usr -DCMAKE_BUILD_TYPE=Release && \
    cmake --build build --target install && \
    cd / && rm -rf SoapyRTLTCP

# SSDV with support for DSLWP and JY1SAT modes
RUN git clone --depth 1 https://github.com/daniestevez/ssdv.git && \
    cd ssdv && \
    make DESTDIR=/target install && \
    cd / && rm -rf ssdv

# install aptdec
RUN git clone --recursive --depth 1 https://github.com/Xerbo/aptdec.git && \
    cd aptdec && \
    cmake -B build -DCMAKE_INSTALL_PREFIX=/target/usr -DCMAKE_BUILD_TYPE=Release && \
    cmake --build build --target install && \
    cd / && rm -rf aptdec

# satellite orbit prediction for tle
RUN git clone --depth 1 https://github.com/la1k/libpredict.git && \
    cd libpredict && \
    sed -i 's/-Werror//g' CMakeLists.txt && \
    cmake -B build -DCMAKE_INSTALL_PREFIX=/target/usr -DCMAKE_BUILD_TYPE=Release -DBUILD_TESTING=OFF && \
    cmake --build build -j$(nproc) && \
    cmake --install build && \
    cd / && rm -rf libpredict

# kalibrate for rtl_sdr
RUN git clone --depth 1 https://github.com/steve-m/kalibrate-rtl.git && \
    cd kalibrate-rtl && \
    ./bootstrap && \
    CXXFLAGS='-W -Wall -O3' ./configure --prefix=/target/usr && \
    make -j$(nproc) && \
    make install && \
    cd / && rm -rf kalibrate-rtl

# rx_fm rx_power rx_sdr
RUN git clone --depth 1 https://github.com/rxseger/rx_tools.git && \
    cd rx_tools && \
    cmake -B build -DCMAKE_INSTALL_PREFIX=/target/usr -DCMAKE_BUILD_TYPE=Release && \
    cmake --build build --target install && \
    cd / && rm -rf rx_tools

# rffft from strf
RUN git clone --depth 1 https://github.com/cbassa/strf.git && \
    cd strf && make rffft && cp rffft /target/usr/bin && \
    cd / && rm -rf strf

# Meteor-M2 series demodulator
# Patched: route batch status to stderr (was stdout, mixing with --stdout symbol data),
# and don't force quiet in --stdout mode so lock status is visible.
RUN git clone --depth 1 https://github.com/dbdexter-dev/meteor_demod.git

RUN cd meteor_demod && python3 - << 'PATCH_EOF'
src = open('main.c').read()
src = src.replace(
    '#include <stdio.h>',
    '#include <stdarg.h>\n#include <stdio.h>'
)
src = src.replace(
    'static void noop(int x) { return; }',
    'static void noop(int x) { return; }\n\n'
    'static int message_stderr(const char *fmt, ...)\n'
    '{\n'
    '\tva_list args;\n'
    '\tva_start(args, fmt);\n'
    '\tint r = vfprintf(stderr, fmt, args);\n'
    '\tva_end(args);\n'
    '\treturn r;\n'
    '}'
)
src = src.replace(
    '\tif (stdout_mode) {\n'
    '\t\tbatch = 1;\n'
    '\t\tquiet = 1;\n'
    '\t}\n'
    '#ifdef ENABLE_TUI\n'
    '\tmessage = batch ? printf : tui_print_info;\n'
    '#endif',
    '\tif (stdout_mode) {\n'
    '\t\tbatch = 1;\n'
    '\t}\n'
    '#ifdef ENABLE_TUI\n'
    '\tmessage = batch ? message_stderr : tui_print_info;\n'
    '#else\n'
    '\tmessage = batch ? message_stderr : printf;\n'
    '#endif'
)
src = src.replace('\t\t\tfflush(stdout);', '\t\t\tfflush(stderr);')
assert 'message_stderr' in src, 'message_stderr insert failed'
assert '\tif (stdout_mode) {\n\t\tbatch = 1;\n\t\tquiet = 1;\n\t}' not in src, 'stdout-mode quiet removal failed'
assert '\t\t\tfflush(stderr);' in src, 'fflush stderr failed'
open('main.c', 'w').write(src)

# Portable build: drop -march=native/-mcpu=native so the binary runs on any
# ARMv8/x86_64 (the Cortex-A53 station SIGILLs on build-host-native instructions).
cmake = open('CMakeLists.txt').read()
cmake = cmake.replace(
    'set(CMAKE_C_FLAGS_RELEASE "${CMAKE_C_FLAGS_RELEASE} -march=native -ftree-vectorize")',
    'set(CMAKE_C_FLAGS_RELEASE "${CMAKE_C_FLAGS_RELEASE} -ftree-vectorize")'
)
cmake = cmake.replace(
    'set(CMAKE_C_FLAGS_RELEASE "${CMAKE_C_FLAGS_RELEASE} -mcpu=native -mfpu=auto")',
    'set(CMAKE_C_FLAGS_RELEASE "${CMAKE_C_FLAGS_RELEASE}")'
)
assert '-march=native' not in cmake and '-mcpu=native' not in cmake, 'meteor_demod native flags removal failed'
open('CMakeLists.txt', 'w').write(cmake)
print("patched meteor_demod main.c + CMakeLists.txt (portable build)")
PATCH_EOF

RUN cd meteor_demod && \
    cmake -B build -DCMAKE_INSTALL_PREFIX=/target/usr -DCMAKE_BUILD_TYPE=Release && \
    cmake --build build --target install && \
    cd / && rm -rf meteor_demod

# Meteor-M series LRPT decoder
RUN git clone --depth 1 https://github.com/dbdexter-dev/meteor_decode.git

RUN cd meteor_decode && python3 - << 'PATCH_EOF'
cmake = open('CMakeLists.txt').read()
cmake = cmake.replace(
    'set(CMAKE_C_FLAGS_RELEASE "${CMAKE_C_FLAGS_RELEASE} -march=native -ffast-math -ftree-vectorize")',
    'set(CMAKE_C_FLAGS_RELEASE "${CMAKE_C_FLAGS_RELEASE} -ffast-math -ftree-vectorize")'
)
cmake = cmake.replace(
    'set(CMAKE_C_FLAGS_RELEASE "${CMAKE_C_FLAGS_RELEASE} -mcpu=native -mfpu=auto")',
    'set(CMAKE_C_FLAGS_RELEASE "${CMAKE_C_FLAGS_RELEASE}")'
)
assert '-march=native' not in cmake and '-mcpu=native' not in cmake, 'meteor_decode native flags removal failed'
open('CMakeLists.txt', 'w').write(cmake)
print("patched meteor_decode CMakeLists.txt (portable build)")
PATCH_EOF

RUN cd meteor_decode && \
    cmake -B build -DCMAKE_INSTALL_PREFIX=/target/usr -DCMAKE_BUILD_TYPE=Release && \
    cmake --build build --target install && \
    cd / && rm -rf meteor_decode

# medet / meteor_decoder (Meteor-M LRPT decoder by artlav, Free Pascal console app)
# Handles interleaved 80k (M2-2/M2-4) recordings that meteor_demod struggles with.
# x86-only: tim.pas uses INTEL inline asm, which the arm64 FPC cannot compile.
# Stations are arm64 -> medet is an offline tool for the (amd64) host image.
RUN apt-get update && apt-get install -qy fp-compiler && \
    git clone --depth 1 https://github.com/artlav/meteor_decoder.git && \
    cd meteor_decoder && \
    if [ "$(dpkg --print-architecture)" = "amd64" ]; then \
        sh build_medet.sh && \
        cp medet /target/usr/bin/ && \
        chmod +x /target/usr/bin/medet ; \
    fi && \
    cd / && rm -rf meteor_decoder

# SatDump CLI (optional, lengthy build)
ARG BUILD_SATDUMP=""
RUN if [ -n "$BUILD_SATDUMP" ]; then \
        git clone --depth 1 https://github.com/antzi/SatDump.git && \
        cd SatDump && \
        CI=1 cmake -B build \
            -DCMAKE_INSTALL_PREFIX=/usr \
            -DCMAKE_INSTALL_LIBDIR=lib \
            -DCMAKE_BUILD_TYPE=Release \
            -DBUILD_GUI=OFF \
            -DPLUGIN_SCRIPTING=ON \
            -DBUILD_TOOLS=ON && \
        cmake --build build -j$(nproc) && \
        cmake --install build && \
        mkdir -p /target/usr && \
        cp -a /usr/bin/satdump* /target/usr/bin/ && \
        cp -a /usr/lib/libsatdump* /usr/lib/satdump /target/usr/lib/ && \
        cp -a /usr/share/satdump /target/usr/share/ && \
        cd / && rm -rf SatDump ;\
    fi

# Copy gnuradio configs
COPY gnuradio/*.conf /target/etc/gnuradio/conf.d/

# Copy GRC flowgraph scripts (pre-compiled, grcc incompatible with 3.10)
COPY grc/*.py /target/usr/bin/
RUN chmod 0755 /target/usr/bin/*.py

# Copy scripts
COPY scripts/* /target/usr/bin/
RUN chmod 0755 /target/usr/bin/*

# Copy flowgraphs for reference (not compiled, GR 3.10 incompatible with grcc)
COPY flowgraphs/*.grc /target/usr/share/satnogs-extras/flowgraphs/

# Copy configs
COPY --chown=satnogs-client:satnogs-client direwolf.conf /target/etc/
COPY --chown=satnogs-client:satnogs-client sat.cfg /target/var/lib/satnogs-client/.gr_satellites/sat.cfg
COPY --chown=satnogs-client:satnogs-client satdump_cfg.json /target/var/lib/satnogs-client/.config/satdump/satdump_cfg.json

###############################################################################
# Stage 2: Runner - final image
###############################################################################
FROM ${REPO_ROOT}/satnogs-client:${SATNOGS_IMAGE_TAG}
LABEL maintainer="antzi"

WORKDIR /usr/src
USER root

# Ensure satnogs-client runs as UID/GID 999 (base image may use another UID,
# and another group - e.g. systemd-journal - may already hold GID 999)
RUN set -e; U=$(id -u satnogs-client); G=$(id -g satnogs-client); \
    if [ "$U" != "999" ]; then \
        usermod -u 999 satnogs-client; \
        find / -xdev -user "$U" -exec chown -h 999 {} +; \
    fi; \
    if [ "$G" != "999" ]; then \
        if getent group 999 >/dev/null 2>&1; then \
            OTHER=$(getent group 999 | cut -d: -f1); \
            NEW_GID=1000; \
            while getent group "$NEW_GID" >/dev/null 2>&1; do NEW_GID=$((NEW_GID+1)); done; \
            groupmod -g "$NEW_GID" "$OTHER"; \
            find / -xdev -group 999 -exec chgrp -h "$NEW_GID" {} +; \
        fi; \
        groupmod -g 999 satnogs-client; \
        find / -xdev -group "$G" -exec chgrp -h 999 {} +; \
    fi

COPY packages.client .
RUN apt-get update && \
    xargs -a packages.client apt-get install -qy && \
    rm -rf /var/lib/apt/lists/*

# install python packages
COPY packages.pip .
RUN python3 -m pip install --break-system-packages $(cat packages.pip | tr '\n' ' ')

# copy the files built in builder stage
COPY --from=builder /target /
COPY --from=sstv-rust /target /

RUN ldconfig

# Create required directories
RUN mkdir -p /tmp/.satnogs/data/incomplete && \
    chown -R satnogs-client:satnogs-client /tmp/.satnogs

# Fix matplotlib Axes3D - remove system matplotlib to avoid conflict with pipx venv
RUN apt-get update && apt-get purge -y python3-matplotlib && apt-get clean

# Patch satnogs-client for METEOR LRPT support
# find_sample_rate returns 48000 for FM/unknown, but LRPT at 80k sym/s needs 2*baud sps
RUN python3 << 'PATCH_EOF'
import glob, os

# Find the pipx venv site-packages
sp = glob.glob('/opt/pipx/venvs/satnogs-client/lib/python*/site-packages')
if not sp:
    print("ERROR: satnogsclient not found")
    exit(1)
sitepkg = sp[0]
print(f"site-packages: {sitepkg}")

# 1. flowgraphs.py: add LRPT script + mode
fg = os.path.join(sitepkg, 'satnogsclient', 'radio', 'flowgraphs.py')
with open(fg) as f:
    src = f.read()

src = src.replace(
    "'SSTV': 'satnogs_sstv_pd120_demod.py'",
    "'LRPT': 'satnogs_lrpt.py',\n    'SSTV': 'satnogs_sstv_pd120_demod.py'"
)

src = src.replace(
    "'SSTV': {\n        'script_name': SATNOGS_FLOWGRAPH_SCRIPTS['SSTV'],",
    "'LRPT': {\n"
    "        'script_name': SATNOGS_FLOWGRAPH_SCRIPTS['LRPT'],\n"
    "        'has_baudrate': False,\n"
    "        'has_framing': False\n"
    "    },\n"
    "    'SSTV': {\n"
    "        'script_name': SATNOGS_FLOWGRAPH_SCRIPTS['SSTV'],"
)

# 1b. Build IQ dump path in old convention (iq_<obsid>_<samprate>) when enabled.
# Accept optional observation_id + iq_sampling_rate; set iq-file-no-suffix so
# zmq_iq_sub writes exactly <path>.raw instead of <path>_cs16_<utc>.raw.
src = src.replace(
    "    def __init__(self, device, sampling_rate, frequency, mode, baud, output_data):\n"
    "        \"\"\"Class constructor\"\"\"",
    "    def __init__(self, device, sampling_rate, frequency, mode, baud, output_data,\n"
    "                 observation_id=None, iq_sampling_rate=None):\n"
    "        \"\"\"Class constructor\"\"\""
)
old_params_anchor = (
    "        if baud:\n"
    "            # Baud rate is passed as {\"baud\": 9600.0,} from network."
)
new_params_block = (
    "        if client_settings.ENABLE_IQ_DUMP and client_settings.IQ_DUMP_FILENAME:\n"
    "            self.parameters['iq-file-no-suffix'] = True\n"
    "            if (client_settings.IQ_DUMP_RENAME and observation_id is not None\n"
    "                    and iq_sampling_rate is not None):\n"
    "                self.parameters['iq-file-path'] = '{}_{}_{}'.format(\n"
    "                    client_settings.IQ_DUMP_FILENAME, observation_id, iq_sampling_rate)\n"
    "            else:\n"
    "                # Rename disabled: keep the fixed IQ_DUMP_FILENAME and always\n"
    "                # overwrite the same file (original behavior).\n"
    "                self.parameters['iq-file-path'] = client_settings.IQ_DUMP_FILENAME\n"
    "\n"
    "        if baud:\n"
    "            # Baud rate is passed as {\"baud\": 9600.0,} from network."
)
assert old_params_anchor in src, 'flowgraphs.py: baud anchor not found'
src = src.replace(old_params_anchor, new_params_block, 1)

with open(fg, 'w') as f:
    f.write(src)
print("  patched flowgraphs.py")

# 1c. observer.py: pass observation_id + IQ sampling rate into the Flowgraph
obs = os.path.join(sitepkg, 'satnogsclient', 'observer', 'observer.py')
with open(obs) as f:
    src = f.read()
old = (
    "        flowgraph = satnogsclient.radio.flowgraphs.Flowgraph(\n"
    "            self.rx_device, settings.SATNOGS_RX_SAMP_RATE, self.frequency, self.mode, self.baud, {\n"
    "                'audio': self.observation_raw_file,\n"
    "                'waterfall': self.observation_waterfall_file,\n"
    "                'decoded': self.observation_decoded_data\n"
    "            })"
)
new = (
    "        iq_sampling_rate = find_sample_rate(str(self.baud), self.get_script_name())\n"
    "        flowgraph = satnogsclient.radio.flowgraphs.Flowgraph(\n"
    "            self.rx_device, settings.SATNOGS_RX_SAMP_RATE, self.frequency, self.mode, self.baud, {\n"
    "                'audio': self.observation_raw_file,\n"
    "                'waterfall': self.observation_waterfall_file,\n"
    "                'decoded': self.observation_decoded_data\n"
    "            }, observation_id=self.observation_id, iq_sampling_rate=iq_sampling_rate)"
)
assert old in src, 'observer.py: Flowgraph call anchor not found'
src = src.replace(old, new, 1)
with open(obs, 'w') as f:
    f.write(src)
print("  patched observer.py")

# 1d. settings.py: expose IQ_DUMP_RENAME so the client picks the IQ naming.
stg = os.path.join(sitepkg, 'satnogsclient', 'settings.py')
with open(stg) as f:
    src = f.read()
old = (
    "IQ_DUMP_FILENAME = environ.get('IQ_DUMP_FILENAME', None)\n"
    "DISABLE_DECODED_DATA"
)
new = (
    "IQ_DUMP_FILENAME = environ.get('IQ_DUMP_FILENAME', None)\n"
    "IQ_DUMP_RENAME = bool(strtobool(environ.get('IQ_DUMP_RENAME', 'False')))\n"
    "DISABLE_DECODED_DATA"
)
assert old in src, 'settings.py: IQ_DUMP_FILENAME anchor not found'
src = src.replace(old, new, 1)
with open(stg, 'w') as f:
    f.write(src)
print("  patched settings.py")

# 2. grsat.py: _lrpt pattern in find_sample_rate
gr = os.path.join(sitepkg, 'satnogsclient', 'radio', 'grsat.py')
with open(gr) as f:
    src = f.read()

src = src.replace(
    "if '_ssb' in script:",
    "if '_lrpt' in script:\n"
    "        return 4 * baudrate\n"
    "    if '_ssb' in script:"
)

with open(gr, 'w') as f:
    f.write(src)
print("  patched grsat.py")

# 3. flowgraph_dispatcher.py: LRPT mode -> satnogs_fm.py (for audio/waterfall)
disp = '/usr/share/flowgraph_dispatcher/flowgraph_dispatcher.py'
with open(disp) as f:
    src = f.read()

src = src.replace(
    "'SSTV': {\n        'script_name': SATNOGS_FLOWGRAPH_SCRIPTS['SSTV'],",
    "'LRPT': {\n"
    "        'script_name': SATNOGS_FLOWGRAPH_SCRIPTS['FM'],\n"
    "        'has_baudrate': True,\n"
    "        'has_framing': False,\n"
    "        'outputs_frames': False\n"
    "    },\n"
    "    'SSTV': {\n"
    "        'script_name': SATNOGS_FLOWGRAPH_SCRIPTS['SSTV'],"
)

# 3b. Add optional --iq-file-no-suffix arg + forward to the IQ subscriber.
# Default off so original zmq_iq_sub behavior (iq_<prefix>_cs16_<utc>.raw) is unchanged.
src = src.replace(
    "    parser.add_argument(\"--iq-file-path\",\n"
    "                        help=\"Set the iq dumps file path\",\n"
    "                        dest=\"iq-file-path\")",
    "    parser.add_argument(\"--iq-file-path\",\n"
    "                        help=\"Set the iq dumps file path\",\n"
    "                        dest=\"iq-file-path\")\n"
    "    parser.add_argument(\"--iq-file-no-suffix\",\n"
    "                        help=\"Write IQ dump to exactly --iq-file-path (no _cs16_<utc> suffix)\",\n"
    "                        nargs=\"?\",\n"
    "                        const=\"True\",\n"
    "                        default=\"False\",\n"
    "                        dest=\"iq-file-no-suffix\")"
)
src = src.replace(
    "        self.zmq_iq_parameters = ZMQ_IQ_DEFAULT_PARAMETERS\n"
    "        self.zmq_iq_parameters['iq-file-path'] = self.parameters['iq-file-path']",
    "        self.zmq_iq_parameters = ZMQ_IQ_DEFAULT_PARAMETERS\n"
    "        self.zmq_iq_parameters['iq-file-path'] = self.parameters['iq-file-path']\n"
        "        if str(self.parameters.get('iq-file-no-suffix', 'False')).lower() in ('true', '1', 'yes'):\n"
    "            self.zmq_iq_parameters['iq-file-no-suffix'] = True\n"
    "        self.parameters.pop('iq-file-no-suffix', None)"
)
assert 'iq-file-no-suffix' in src, 'flowgraph_dispatcher.py: iq-file-no-suffix missing'

with open(disp, 'w') as f:
    f.write(src)
print("  patched flowgraph_dispatcher.py")

# 3c. zmq_iq_sub.py + parsers.py: optional --iq-file-no-suffix support.
# With the flag, the IQ dump is written to exactly <iq-file-path>.raw
# (old convention iq_<obsid>_<samprate>.raw). Without it, behavior is unchanged.
for fpath in [
    '/usr/share/flowgraph_dispatcher/zmq_subs/helper_functions/parsers.py',
    '/usr/share/flowgraph_dispatcher/zmq_iq_sub.py',
]:
    if not os.path.exists(fpath):
        print(f"  ERROR: {fpath} not found")
        exit(1)

pp = '/usr/share/flowgraph_dispatcher/zmq_subs/helper_functions/parsers.py'
with open(pp) as f:
    src = f.read()
old = (
    '    parser.add_argument("--iq-file-path",\n'
    '                        default="/tmp/.satnogs/data/iq")'
)
new = (
    '    parser.add_argument("--iq-file-path",\n'
    '                        default="/tmp/.satnogs/data/iq")\n'
    '    parser.add_argument("--iq-file-no-suffix",\n'
    '                        nargs="?",\n'
    '                        const="True",\n'
    '                        default="False",\n'
    '                        help="Write IQ dump to exactly --iq-file-path (no _cs16_<utc> suffix)")'
)
assert old in src, 'parsers.py: iq-file-path anchor not found'
src = src.replace(old, new, 1)
with open(pp, 'w') as f:
    f.write(src)
print("  patched parsers.py")

ziq = '/usr/share/flowgraph_dispatcher/zmq_iq_sub.py'
with open(ziq) as f:
    src = f.read()
old = (
    '    prefix_path = prefix_path_args.iq_file_path\n'
    '    zmq_uri_args = zmq_uri_parser().parse_known_args()[0]\n'
    '    zmq_dump_host = zmq_uri_args.zmq_dump_host\n'
    '    zmq_dump_port = zmq_uri_args.zmq_dump_port\n'
    '\n'
    '    context, socket = open_sub_socket(zmq_dump_host, zmq_dump_port)\n'
    '    print(f\'ZMQ IQ SUB Connecting to {zmq_dump_host}:{zmq_dump_port}\')\n'
    '    # TODO: Add sampling rate to the filename\n'
    '    filename = f"{prefix_path}_cs16_{get_current_utc_time_str()}.raw"'
)
new = (
    '    prefix_path = prefix_path_args.iq_file_path\n'
    '    no_suffix = str(prefix_path_args.iq_file_no_suffix).lower() in ("true", "1", "yes")\n'
    '    zmq_uri_args = zmq_uri_parser().parse_known_args()[0]\n'
    '    zmq_dump_host = zmq_uri_args.zmq_dump_host\n'
    '    zmq_dump_port = zmq_uri_args.zmq_dump_port\n'
    '\n'
    '    context, socket = open_sub_socket(zmq_dump_host, zmq_dump_port)\n'
    '    print(f\'ZMQ IQ SUB Connecting to {zmq_dump_host}:{zmq_dump_port}\')\n'
    '    # TODO: Add sampling rate to the filename\n'
    '    if no_suffix:\n'
    '        filename = f"{prefix_path}.raw"\n'
    '    else:\n'
    '        filename = f"{prefix_path}_cs16_{get_current_utc_time_str()}.raw"'
)
assert old in src, 'zmq_iq_sub.py: filename anchor not found'
src = src.replace(old, new, 1)
with open(ziq, 'w') as f:
    f.write(src)
print("  patched zmq_iq_sub.py")

print("LRPT patches applied")
PATCH_EOF

# 4. satnogs_fm.py: add wideband LRPT UDP tap for the meteor pipeline.
# The stock fm.grc taps doppler-corrected audio (48 kHz), which cannot carry
# the ~160 kHz LRPT OQPSK band. Add a second doppler_compensation output at
# 4*baudrate feeding a second network_udp_sink on udp_dump_port + 2, so the
# meteor demod receives full-rate I/Q directly. Non-LRPT obs pass no baudrate
# and stay at audio_samp_rate to preserve the original 57356 tap.
RUN python3 << 'PATCH_EOF'
path = '/usr/bin/satnogs_fm.py'
with open(path) as f:
    src = f.read()

def rep(old, new):
    global src
    assert old in src, f'satnogs_fm.py: anchor not found: {old[:60]!r}'
    src = src.replace(old, new, 1)

# a) accept --baudrate param
rep(
    ", udp_dump_port=57356, waterfall_file_path=\"/tmp/waterfall.dat\"):",
    ", udp_dump_port=57356, baudrate=0, waterfall_file_path=\"/tmp/waterfall.dat\"):"
)
rep(
    "        self.udp_dump_port = udp_dump_port\n        self.waterfall_file_path = waterfall_file_path",
    "        self.udp_dump_port = udp_dump_port\n"
    "        self.baudrate = baudrate\n"
    "        self.waterfall_file_path = waterfall_file_path"
)
rep(
    "        self.audio_samp_rate = audio_samp_rate = 48000",
    "        self.audio_samp_rate = audio_samp_rate = 48000\n"
    "        self.udp_dump_rate = udp_dump_rate = (4 * baudrate) if baudrate > 0 else audio_samp_rate"
)

# b) second wideband doppler-compensation + UDP sink on port+2
# Use a SEPARATE rigctl_doppler_correction object (variable_rigctl_1): the
# doppler_correction_cc block calls start() -> rig_open() on its source, so
# sharing variable_rigctl between two blocks would open the rig twice.
rep(
    "        self.variable_rigctl = variable_rigctl = satnogs.rigctl_doppler_correction.make(rx_freq, Hamlib.RIG_MODEL_NETRIGCTL)",
    "        self.variable_rigctl = variable_rigctl = satnogs.rigctl_doppler_correction.make(rx_freq, Hamlib.RIG_MODEL_NETRIGCTL)\n"
    "        self.variable_rigctl_1 = variable_rigctl_1 = satnogs.rigctl_doppler_correction.make(rx_freq, Hamlib.RIG_MODEL_NETRIGCTL)"
)
rep(
    "    self.variable_rigctl.set_param(\"rig_pathname\", str(self.rigctl_host)+ \":\"+str(self.rigctl_port) )",
    "    self.variable_rigctl.set_param(\"rig_pathname\", str(self.rigctl_host)+ \":\"+str(self.rigctl_port) )\n"
    "    self.variable_rigctl_1.set_param(\"rig_pathname\", str(self.rigctl_host)+ \":\"+str(self.rigctl_port) )"
)
rep(
    "        self.satnogs_doppler_compensation_0 = satnogs.doppler_compensation(variable_rigctl, samp_rate_rx, rx_freq, lo_offset, audio_samp_rate, 1)",
    "        self.satnogs_doppler_compensation_0 = satnogs.doppler_compensation(variable_rigctl, samp_rate_rx, rx_freq, lo_offset, audio_samp_rate, 1)\n"
    "        self.satnogs_doppler_compensation_1 = satnogs.doppler_compensation(variable_rigctl_1, samp_rate_rx, rx_freq, lo_offset, udp_dump_rate, 1)"
)
rep(
    "        self.network_udp_sink_0_0 = network.udp_sink(gr.sizeof_gr_complex, 1, udp_dump_host, udp_dump_port, 0, 1472, False)",
    "        self.network_udp_sink_0_0 = network.udp_sink(gr.sizeof_gr_complex, 1, udp_dump_host, udp_dump_port, 0, 1472, False)\n"
    "        self.network_udp_sink_1 = network.udp_sink(gr.sizeof_gr_complex, 1, udp_dump_host, (udp_dump_port + 2), 0, 1472, False)"
)

# c) wire it: soapy -> doppler_compensation_1 -> udp_sink_1
rep(
    "        self.connect((self.soapy_source_0_0, 0), (self.satnogs_doppler_compensation_0, 0))",
    "        self.connect((self.soapy_source_0_0, 0), (self.satnogs_doppler_compensation_0, 0))\n"
    "        self.connect((self.soapy_source_0_0, 0), (self.satnogs_doppler_compensation_1, 0))\n"
    "        self.connect((self.satnogs_doppler_compensation_1, 0), (self.network_udp_sink_1, 0))"
)

# d) widen the waterfall for LRPT: the stock waterfall_sink is fed from the
# audio-rate doppler path (48 kHz), so the obs waterfall only shows +/-24 kHz.
# For LRPT, feed it from the wideband tap (udp_dump_rate = 4*baudrate) so the
# obs waterfall shows the full ~160 kHz band. The .dat header carries samp_rate,
# so the client plots the correct x-axis automatically.
rep(
    "        self.satnogs_waterfall_sink_0 = satnogs.waterfall_sink(audio_samp_rate, rx_freq, 10, 1024, waterfall_file_path, 1)",
    "        self.satnogs_waterfall_sink_0 = satnogs.waterfall_sink(udp_dump_rate if baudrate > 0 else audio_samp_rate, rx_freq, 10, 1024, waterfall_file_path, 1)"
)
rep(
    "        self.connect((self.satnogs_doppler_compensation_0, 0), (self.satnogs_waterfall_sink_0, 0))",
    "        if baudrate > 0:\n"
    "            self.connect((self.satnogs_doppler_compensation_1, 0), (self.satnogs_waterfall_sink_0, 0))\n"
    "        else:\n"
    "            self.connect((self.satnogs_doppler_compensation_0, 0), (self.satnogs_waterfall_sink_0, 0))"
)

# e) argparse --baudrate
rep(
    "    parser.add_argument(\n"
    "        \"--udp-dump-port\", dest=\"udp_dump_port\", type=intx, default=57356,\n"
    "        help=\"Set udp_dump_port [default=%(default)r]\")",
    "    parser.add_argument(\n"
    "        \"--udp-dump-port\", dest=\"udp_dump_port\", type=intx, default=57356,\n"
    "        help=\"Set udp_dump_port [default=%(default)r]\")\n"
    "    parser.add_argument(\n"
    "        \"--baudrate\", dest=\"baudrate\", type=intx, default=0,\n"
    "        help=\"Set baudrate for wideband UDP dump [default=%(default)r]\")"
)

# f) pass baudrate in main()
rep(
    "udp_dump_port=options.udp_dump_port, waterfall_file_path=options.waterfall_file_path)",
    "udp_dump_port=options.udp_dump_port, baudrate=options.baudrate, waterfall_file_path=options.waterfall_file_path)"
)

assert 'self.satnogs_doppler_compensation_1' in src, 'doppler_compensation_1 missing'
assert 'self.network_udp_sink_1' in src, 'network_udp_sink_1 missing'
assert 'self.variable_rigctl_1' in src, 'variable_rigctl_1 missing'
assert 'variable_rigctl_1.set_param("rig_pathname"' in src, 'variable_rigctl_1 rig_pathname missing'
assert '--baudrate' in src, '--baudrate missing'
assert 'baudrate=options.baudrate' in src, 'baudrate arg not forwarded in main()'
assert 'udp_dump_rate if baudrate > 0 else audio_samp_rate' in src, 'waterfall rate selector missing'
assert 'if baudrate > 0:' in src, 'waterfall conditional connect missing'
with open(path, 'w') as f:
    f.write(src)
print("  patched satnogs_fm.py with wideband LRPT tap")
PATCH_EOF

# Suppress false legacy PD120 uploads while the automatic VIS decoder runs.
RUN --mount=type=bind,source=patches/sstv-auto-exclusive.py,target=/tmp/sstv-auto-exclusive.py \
    python3 /tmp/sstv-auto-exclusive.py

# Feed live PCM to the native VIS decoder, retaining offline audio fallback.
RUN --mount=type=bind,source=patches/sstv-live-flowgraph.py,target=/tmp/sstv-live-flowgraph.py \
    python3 /tmp/sstv-live-flowgraph.py

# Avoid azimuth/elevation calculations in the Doppler-only worker.
RUN --mount=type=bind,source=patches/rotator-aware-pinpoint.py,target=/tmp/rotator-aware-pinpoint.py \
    python3 /tmp/rotator-aware-pinpoint.py

# Tracking uses small, frequent matrix operations; avoid spinning BLAS helpers.
# Stations can explicitly override this environment variable.
ENV OPENBLAS_NUM_THREADS=1

# Fix FFTW wisdom lockfile and cache directories
ENV HOME=/var/lib/satnogs-client
ENV MPLCONFIGDIR=/var/lib/satnogs-client/.cache/matplotlib
ENV XDG_CACHE_HOME=/var/lib/satnogs-client/.cache
RUN mkdir -p /var/lib/satnogs-client/.cache/matplotlib && \
    mkdir -p /var/lib/satnogs-client/.cache/fontconfig && \
    chown -R satnogs-client:satnogs-client /var/lib/satnogs-client
