#!/bin/bash
# Build the SatNOGS client image with addons.
#
# Default: development tag lsf-dev-addons (multi-arch, pushed, SatDump included).
#   TAG=lsf-addons ./build.sh        # build the stable tag instead (no SatDump)
#   NO_PUSH=1 ./build.sh             # build locally, do not push
#   BUILD_SATDUMP=0 ./build.sh       # dev build without the (heavy) SatDump step
set -euo pipefail
export DOCKER_BUILDKIT=1

TAG="${TAG:-lsf-dev-addons}"

# SatDump build is heavy: default ON for the dev tag, OFF for the stable tag.
if [ -z "${BUILD_SATDUMP:-}" ]; then
  if [ "$TAG" = "lsf-addons" ]; then BUILD_SATDUMP=0; else BUILD_SATDUMP=1; fi
fi

PUSH_ARGS=(--push)
[ "${NO_PUSH:-0}" = "1" ] && PUSH_ARGS=()

SATDUMP_ARGS=()
[ "$BUILD_SATDUMP" = "1" ] && SATDUMP_ARGS=(--build-arg BUILD_SATDUMP=1)

docker buildx build \
    --platform linux/amd64,linux/arm64 \
    --build-arg INSTALL_SDRPLAY=1 \
    "${SATDUMP_ARGS[@]}" \
    -t "antzi/satnogs-client:${TAG}" \
    "${PUSH_ARGS[@]}" \
    .

# Build the auto-scheduler image (same tag namespace)
docker buildx build \
    --platform linux/amd64,linux/arm64 \
    -t "antzi/satnogs-auto-scheduler:${TAG}" \
    "${PUSH_ARGS[@]}" \
    -f Dockerfile.scheduler \
    .