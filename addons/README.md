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
