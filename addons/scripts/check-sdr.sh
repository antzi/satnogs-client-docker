#!/bin/bash

# The observer supplies the device selected for this observation's frequency.
if [[ "$1" == --observation ]]; then
    device="$2"
    if [[ ! "$device" =~ (^|,)[[:space:]]*driver[[:space:]]*=[[:space:]]*sdrplay[[:space:]]*(,|$) ]]; then
        exit 0
    fi
    bandscan.sh stop || exit 1
    direwolf.sh stop || exit 1
    exec timeout -k 0.2s 10.5s sdrplay-ready.py "$device"
fi

cd || exit
# A frequency-to-device map can only be probed after the observer selects a device.
if [[ "$SATNOGS_SOAPY_RX_DEVICE" == *' '* && "$SATNOGS_SOAPY_RX_DEVICE" =~ ^[0-9.]+-[0-9.]+: ]]; then
    exec "$@"
fi

echo 'Checking SDR...'
if [[ "$SATNOGS_SOAPY_RX_DEVICE" =~ (^|,)[[:space:]]*driver[[:space:]]*=[[:space:]]*sdrplay[[:space:]]*(,|$) ]]; then
    timeout -k 0.2s 10.5s sdrplay-ready.py "$SATNOGS_SOAPY_RX_DEVICE" || exit 1
elif ! timeout -k 0.2s 3s SoapySDRUtil --probe="$SATNOGS_SOAPY_RX_DEVICE" >/dev/null 2>&1; then
    echo 'SDR Error, restarting.' >&2
    sleep 5
    exit 1
fi
echo 'SDR OK.'
exec "$@"
