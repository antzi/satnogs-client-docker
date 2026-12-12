#!/bin/bash
# Preserve the legacy boot warm-up. check-sdr.sh provides its own gated probe.
cd || exit
if [[ "${1##*/}" != check-sdr.sh ]]; then
    check-sdr.sh --warmup "$SATNOGS_SOAPY_RX_DEVICE" ||
        echo 'SDRplay boot warm-up failed. Observation-time recovery remains enabled.' >&2
fi
exec "$@"
