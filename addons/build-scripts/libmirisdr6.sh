#!/bin/sh
# Install only the statically linked SoapySDR module: do not replace the legacy
# libmirisdr shared-library ABI or the official SDRplay API.
set -eu
rev=154ff16594c61d48b759a96d81408e0de1eb95ff
firmware_rev=82ae0619037b6f294f43336fe39f2fd4ad6f20e9
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
arch=$(dpkg-architecture -qDEB_HOST_MULTIARCH)
target=/target/usr
doc="$target/share/doc/libmirisdr-6"
git init -q "$work/source"
git -C "$work/source" fetch --depth 1 https://github.com/BertoldVdb/libmirisdr-6.git "$rev"
git -C "$work/source" checkout --detach FETCH_HEAD
test "$(git -C "$work/source" rev-parse HEAD)" = "$rev"
cmake -S "$work/source" -B "$work/build" \
    -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX=/usr \
    -DCMAKE_INSTALL_LIBDIR="lib/$arch" -DCMAKE_SKIP_RPATH=ON \
    -DSoapySDR_DIR="$target/share/cmake/SoapySDR" \
    -DENABLE_SOAPY=ON -DSOAPY_PROBE_SERIAL=OFF -DSOAPY_ROM_ON_CLOSE=ON
cmake --build "$work/build" --target mirisdrSupport --parallel "${CMAKE_BUILD_PARALLEL_LEVEL:-2}"
module="$work/build/src/soapy/libmirisdrSupport.so"
test -f "$module"
# The upstream Linux module statically embeds libmirisdr-6. Never ship
# another copy of libmirisdr.so or include an EEPROM-writing tool.
if readelf -d "$module" | grep -Eq 'NEEDED.*(libmirisdr|libsdrplay_api)'; then
    echo 'Unexpected driver dependency' >&2
    exit 1
fi
install -D -m755 "$module" "$target/lib/$arch/SoapySDR/modules0.8/libmirisdrSupport.so"
install -D -m644 "$work/source/COPYING" "$doc/COPYING"
git -C "$work/source" archive --format=tar.gz --prefix=libmirisdr-6/ HEAD > "$doc/libmirisdr-6-$rev.tar.gz"
git init -q "$work/firmware"
git -C "$work/firmware" fetch --depth 1 https://github.com/BertoldVdb/msi2500-pps.git "$firmware_rev"
git -C "$work/firmware" checkout --detach FETCH_HEAD
test "$(git -C "$work/firmware" rev-parse HEAD)" = "$firmware_rev"
install -m644 "$work/firmware/LICENSE" "$doc/LICENSE-firmware"
git -C "$work/firmware" archive --format=tar.gz --prefix=msi2500-pps/ HEAD > "$doc/msi2500-pps-$firmware_rev.tar.gz"
printf 'libmirisdr-6 %s\nmsi2500-pps %s (source for RAM firmware)\n' "$rev" "$firmware_rev" > "$doc/SOURCE"
