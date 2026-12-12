#!/bin/bash
# exit if pipeline fails or unset variables
set -eu

# Launch with: {command} {{ID}} {{FREQ}} {{TLE}} {{TIMESTAMP}} {{BAUD}} {{SCRIPT_NAME}}
CMD="$1"     # $1 [start|stop]
ID="$2"      # $2 observation ID
#FREQ="$3"    # $3 frequency
TLE="$4"     # $4 used tle's
DATE="$5"    # $5 timestamp Y-m-dTH-M-S
BAUD="$6"    # $6 baudrate
SCRIPT="$7"  # $7 script name, satnogs_bpsk.py

# default values
: "${METEOR_NORAD:=57166 59051 60203}"
: "${UDP_DUMP_PORT:=57356}"
: "${UDP_READ_PORT2:=$((UDP_DUMP_PORT + 2))}"
: "${SATNOGS_APP_PATH:=/tmp/.satnogs}"
: "${SATNOGS_OUTPUT_PATH:=/tmp/.satnogs/data}"

METEOR_UDP_PORT=$UDP_READ_PORT2
PRG="Meteor demod+decode"
METEOR_PID="$SATNOGS_APP_PATH/meteor_$SATNOGS_STATION_ID.pid"
IMAGE="$SATNOGS_OUTPUT_PATH/data_${ID}_${DATE}.png"
SATNAME=$(echo "$TLE" | jq .tle0 | sed -e 's/ /_/g' | sed -e 's/[^A-Za-z0-9._-]//g')
NORAD=$(echo "$TLE" | jq .tle2 | awk '{print $2}')

if [[ "${CMD^^}" == START && "$SCRIPT" == satnogs_lrpt.py ]]; then
  if [ -z ${METEOR_NORAD+x} ] || [[ " ${METEOR_NORAD} " =~ .*\ ${NORAD}\ .* ]]; then
    echo "$PRG: $ID, Norad: $NORAD, Name: $SATNAME, Script: $SCRIPT"
    if [ -z "${UDP_DUMP_HOST:-}" ]; then
      echo "Warning: UDP_DUMP_HOST not set, no data will be sent to the demod"
    fi
    SAMP=$(find_samp_rate.py "$BAUD" "$SCRIPT")
    if [ -z "$SAMP" ]; then
        SAMP=144000
        echo "WARNING: find_samp_rate.py did not return valid sample rate!"
    fi
    SYMRATE=$BAUD
    if [ ${SYMRATE} == 80000 ]; then
      INTERLACE="--int"
    else
      INTERLACE=""
    fi
    METEOR_LOG="$SATNOGS_OUTPUT_PATH/meteor_${ID}.log"
    DEMOD_LOG="$SATNOGS_OUTPUT_PATH/meteor_demod_${ID}.log"
    DECODE_LOG="$SATNOGS_OUTPUT_PATH/meteor_decode_${ID}.log"
    mkdir -p "$SATNOGS_OUTPUT_PATH"
    echo "$PRG: SAMP=$SAMP SYMRATE=$SYMRATE UDP_PORT=$METEOR_UDP_PORT LOG=$METEOR_LOG"

    # --- Start pipeline ---
    echo "$PRG $(date -u +%FT%T): starting pipeline SAMP=$SAMP SYMRATE=$SYMRATE" >> "$METEOR_LOG"
    # meteor_demod: --stdout puts soft symbols on stdout; patched to print lock status on stderr
    # meteor_decode: writes progress to stdout (not used for data), errors to stderr
    ( udp2ishort.py -p "$METEOR_UDP_PORT" 2>>"$METEOR_LOG" & echo $! > "$METEOR_PID" ) | \
    meteor_demod -O 8 -f 128 -s "$SAMP" -r "$SYMRATE" -m oqpsk --bps 16 --stdout - 2>>"$DEMOD_LOG" | \
    meteor_decode ${INTERLACE:+"$INTERLACE"} --diff -a 65,65,64 -o "$IMAGE" - >>"$DECODE_LOG" 2>&1 &
    echo "$PRG $(date -u +%FT%T): pipeline launched" >> "$METEOR_LOG"
  fi
fi

if [ "${CMD^^}" == "STOP" ]; then
  if [ -f "$METEOR_PID" ]; then
    kill "$(cat "$METEOR_PID")" 2>/dev/null || true
    rm -f "$METEOR_PID"
  fi
fi
