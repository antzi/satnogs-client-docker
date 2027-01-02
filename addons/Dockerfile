# syntax=docker/dockerfile:1
###############################################################################
# Dockerfile for satnogs-client with addons (lsf-addons)
# Multi-stage build based on knegge/satnogs-client-docker addons
###############################################################################

ARG SATNOGS_IMAGE_TAG=master@sha256:5f4a419a4dc61dc998509206b4b1eae83cab1e28c464293424d826c5cd138a8a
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

ARG INSTALL_SDRPLAY=0
ARG SDRPLAY_INSTALLER_SHA256
RUN --mount=type=secret,id=sdrplay_installer \
    set -eu; \
    case "$INSTALL_SDRPLAY" in \
        0|'') exit 0 ;; \
        1) ;; \
        *) echo 'INSTALL_SDRPLAY must be 0 or 1.' >&2; exit 1 ;; \
    esac; \
    installer=/run/secrets/sdrplay_installer; \
    if [ ! -s "$installer" ]; then \
        echo 'SDRplay installer missing. Supply --secret id=sdrplay_installer,src=/path/to/installer.run or use addons/build.sh.' >&2; \
        exit 1; \
    fi; \
    if [ -n "$SDRPLAY_INSTALLER_SHA256" ]; then \
        printf '%s  %s\n' "$SDRPLAY_INSTALLER_SHA256" "$installer" | sha256sum -c -; \
    fi

COPY packages.builder .
RUN apt-get update && \
    xargs -a packages.builder apt-get install -qy

RUN mkdir -p /target/usr && rm -rf /usr/local && ln -sf /target/usr /usr/local

# Extract and discard the installer payload in the same step. A tmpfs also
# keeps extraction intermediates out of the builder snapshot.
RUN --mount=type=secret,id=sdrplay_installer \
    --mount=type=tmpfs,target=/tmp/sdrplay-extract \
    set -eu; \
    if [ "$INSTALL_SDRPLAY" = 1 ]; then \
        sh /run/secrets/sdrplay_installer --noexec --target /tmp/sdrplay-extract/api; \
        dir="/tmp/sdrplay-extract/api/$(dpkg --print-architecture)"; \
        for lib in "$dir"/libsdrplay_api.so.3.*; do \
            if [ -f "$lib" ] && [ ! -L "$lib" ]; then break; fi; \
        done; \
        if [ ! -f "$lib" ] || [ -L "$lib" ] || [ ! -f "$dir/sdrplay_apiService" ]; then \
            echo "SDRplay installer has no API 3 payload for $(dpkg --print-architecture)." >&2; \
            exit 1; \
        fi; \
        install -d /target/usr/bin /target/usr/include /target/usr/lib; \
        install -m 755 "$dir/sdrplay_apiService" /target/usr/bin/; \
        install -m 644 /tmp/sdrplay-extract/api/inc/sdrplay_api*.h /target/usr/include/; \
        install -m 644 "$lib" /target/usr/lib/; \
        ln -sf "${lib##*/}" /target/usr/lib/libsdrplay_api.so.3; \
        ln -sf libsdrplay_api.so.3 /target/usr/lib/libsdrplay_api.so; \
    fi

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
RUN git init meteor_demod && cd meteor_demod && \
    git fetch --depth 1 https://github.com/dbdexter-dev/meteor_demod.git bf8f6eb14b1abd952c7ec46b4a9b6e64d4d4d885 && \
    git checkout --detach FETCH_HEAD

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
RUN git init meteor_decode && cd meteor_decode && \
    git fetch --depth 1 https://github.com/dbdexter-dev/meteor_decode.git e7ca456ea969dc4834b5544c3789de1dd5d2f663 && \
    git checkout --detach FETCH_HEAD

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
ARG BUILD_SATDUMP=0
RUN if [ "$BUILD_SATDUMP" = 1 ]; then \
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

# Skip the observation before launching hooks or flowgraphs if SDRplay is unavailable.
RUN --mount=type=bind,source=patches/observer-readiness.py,target=/tmp/observer-readiness.py \
    python3 /tmp/observer-readiness.py

# Register LRPT and generate its wideband flowgraph from the installed FM script.
RUN --mount=type=bind,source=patches/lrpt-client.py,target=/tmp/lrpt-client.py \
    --mount=type=bind,source=patches/lrpt-flowgraph.py,target=/tmp/lrpt-flowgraph.py \
    python3 /tmp/lrpt-flowgraph.py && python3 /tmp/lrpt-client.py

# Guard the optional IQ subscriber on the actual output filesystem.
RUN --mount=type=bind,source=patches/iq-space-guard.py,target=/tmp/iq-space-guard.py \
    python3 /tmp/iq-space-guard.py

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
