#!/bin/bash
if [[ "${1^^}" == STOP ]]; then
    exec timeout -k 0.2s 2s sdr-aux.py stop direwolf
fi
if [[ ! "${DIREWOLF_ENABLE^^}" =~ (TRUE|YES|1) ]]; then exit; fi
# exit if pipeline fails or unset variables
set -eu

# default values
: "${DIREWOLF_FREQ:=144800000}"
: "${DIREWOLF_CONF:=/etc/direwolf.conf}"
: "${SATNOGS_PPM_ERROR:=0}"
: "${SATNOGS_RF_GAIN:=0}"
: "${SATNOGS_APP_PATH:=/tmp/.satnogs}"
: "${SDR_BIN:=rx_fm}"
: "${DIREWOLF_BIN:=direwolf}"
: "${DIREWOLF_SAMPLERATE:=48000}"

if [ "${1^^}" == "START" ]; then
    echo "Starting direwolf"
    read -r -a receiver <<< "$SDR_BIN"
    read -r -a decoder <<< "$DIREWOLF_BIN"
    receiver+=(-d "$SATNOGS_SOAPY_RX_DEVICE" -a "$SATNOGS_ANTENNA" -p "$SATNOGS_PPM_ERROR" -g "$SATNOGS_RF_GAIN" -f "$DIREWOLF_FREQ" -s "$DIREWOLF_SAMPLERATE" -)
    exec sdr-aux.py start direwolf "${#receiver[@]}" "${receiver[@]}" "${decoder[@]}" -c "$DIREWOLF_CONF" -r "$DIREWOLF_SAMPLERATE" -D 1 -t 0
fi
