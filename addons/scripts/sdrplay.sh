#!/bin/bash
cd || exit
# Only the vendor backend needs the SDRplay API service.  Starting it
# with the LibMiri backend can claim the same physical receiver.
if [[ "$SATNOGS_SOAPY_RX_DEVICE" =~ (^|,)[[:space:]]*driver[[:space:]]*=[[:space:]]*sdrplay[[:space:]]*(,|$) ]]; then
    sdrplay_apiService &
fi
exec "$@"
