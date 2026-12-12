#!/bin/bash
set -euo pipefail
cd -- "$(dirname -- "$0")"

fail() { printf '%s\n' "$*" >&2; exit 1; }

mode=${MODE:-local}
tag=${TAG:-lsf-dev-addons}
namespace=${IMAGE_NAMESPACE:-antzi}
install_sdrplay=${INSTALL_SDRPLAY:-0}
build_satdump=${BUILD_SATDUMP:-}
no_push=${NO_PUSH:-0}
images=${IMAGES:-both}

[[ $tag =~ ^[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,127}$ ]] || fail "Invalid image tag: $tag"
[[ $namespace =~ ^[a-z0-9]+([_.-][a-z0-9]+)*$ ]] || fail "Invalid Docker Hub namespace: $namespace"
if [[ -z $build_satdump ]]; then
    build_satdump=1
    [[ $tag != lsf-addons ]] || build_satdump=0
fi
for flag in "$install_sdrplay" "$build_satdump" "$no_push"; do
    [[ $flag == 0 || $flag == 1 ]] || fail 'INSTALL_SDRPLAY, BUILD_SATDUMP and NO_PUSH accept 0 or 1.'
done
case $images in
    both|client|scheduler) ;;
    *) fail 'IMAGES must be both, client or scheduler.' ;;
esac

case $mode in
    local)
        case $(uname -m) in
            x86_64) native=linux/amd64 ;;
            aarch64|arm64) native=linux/arm64 ;;
            *) native= ;;
        esac
        platforms=${PLATFORMS:-$native}
        output=(--load)
        [[ $platforms == linux/amd64 || $platforms == linux/arm64 ]] \
            || fail 'MODE=local requires a single supported platform.'
        ;;
    validate)
        platforms=${PLATFORMS:-linux/amd64,linux/arm64}
        output=(--output type=cacheonly)
        ;;
    publish)
        [[ $no_push == 0 ]] || fail 'NO_PUSH=1 forbids MODE=publish.'
        platforms=${PLATFORMS:-linux/amd64,linux/arm64}
        output=(--push)
        ;;
    *) fail 'MODE must be local, validate or publish.' ;;
esac
case $platforms in
    linux/amd64|linux/arm64|linux/amd64,linux/arm64|linux/arm64,linux/amd64) ;;
    *) fail "Unsupported platform list: $platforms" ;;
esac

client_args=(--build-arg "INSTALL_SDRPLAY=$install_sdrplay" --build-arg "BUILD_SATDUMP=$build_satdump")
if [[ $images != scheduler && $install_sdrplay == 1 ]]; then
    installer=${SDRPLAY_INSTALLER:-$PWD/sdrplay_api.run}
    [[ -f $installer && -r $installer && -s $installer ]] || fail \
        "SDRplay installer missing or unreadable: $installer. Supply a local Linux API installer with SDRPLAY_INSTALLER=/absolute/path/to/installer.run."
    [[ $installer != *,* && $installer != *\"* && $installer != *$'\n'* ]] \
        || fail 'The SDRPLAY_INSTALLER path cannot contain a comma, double quote or newline.'
    if [[ $mode == publish && ${SDRPLAY_REDISTRIBUTION_CONFIRMED:-0} != 1 ]]; then
        fail 'Verify permission to redistribute the SDRplay API binaries before setting SDRPLAY_REDISTRIBUTION_CONFIRMED=1.'
    fi
    digest=$(sha256sum < "$installer")
    client_args+=(--secret "id=sdrplay_installer,src=$installer"
                  --build-arg "SDRPLAY_INSTALLER_SHA256=${digest%% *}")
fi

docker buildx version >/dev/null || fail 'Docker Buildx is required.'
printf 'Building %s for %s in %s mode (%s:%s)\n' "$images" "$platforms" "$mode" "$namespace" "$tag"
common=(--platform "$platforms" "${output[@]}")
if [[ $images != scheduler ]]; then
    docker buildx build "${common[@]}" "${client_args[@]}" \
        -t "$namespace/satnogs-client:$tag" .
fi
if [[ $images != client ]]; then
    docker buildx build "${common[@]}" -f Dockerfile.scheduler \
        -t "$namespace/satnogs-auto-scheduler:$tag" .
fi
