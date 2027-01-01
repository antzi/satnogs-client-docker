#!/bin/sh
set -eu
# Debian 11 has reached the end of LTS. Do not change newer images.
. /etc/os-release
[ "${VERSION_CODENAME:-}" = bullseye ] || exit 0
for file in /etc/apt/sources.list /etc/apt/sources.list.d/*.list; do
    [ -f "$file" ] || continue
    sed -i '/bullseye-security/s|deb.debian.org/debian-security|archive.debian.org/debian-security|g' "$file"
    # The original OBS key in the old SatNOGS image predates the 2025 rotation.
    # The pinned replacement is independently present in the Debian 12 official image.
    if grep -q '^[[:space:]]*deb .*download.opensuse.org/repositories/home:/librespace:/satnogs2/Debian_11' "$file"; then
        install -D -m 0644 /usr/src/apt/satnogs-bullseye.asc /etc/apt/keyrings/satnogs-bullseye.asc
        sed -i '\|^[[:space:]]*deb .*download.opensuse.org/repositories/home:/librespace:/satnogs2/Debian_11|c\deb [signed-by=/etc/apt/keyrings/satnogs-bullseye.asc] https://download.opensuse.org/repositories/home:/librespace:/satnogs2/Debian_11/ /' "$file"
    fi
done
