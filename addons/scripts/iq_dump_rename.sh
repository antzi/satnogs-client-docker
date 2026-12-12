#!/bin/bash
# suggested variables to set in config
# ENABLE_IQ_DUMP="True"
# IQ_DUMP_FILENAME="/srv/iq"
# IQ_DUMP_RENAME="True"
# IQ_DUMP_COMPRESS="True"

if [[ "${ENABLE_IQ_DUMP^^}" =~ (TRUE|YES|1) ]] && [[ "${IQ_DUMP_RENAME^^}" =~ (TRUE|YES|1) ]]; then
    SAMP=$(find_samp_rate.py "$5" "$6")
    NAME="${IQ_DUMP_FILENAME}_${1}_${SAMP}.raw"

    if [[ -f "${NAME}" ]]; then
        # Already in old convention (iq_<obsid>_<samprate>.raw) via
        # zmq_iq_sub --iq-file-no-suffix. Rename is a no-op; clean stale leftovers.
        rm -f "${IQ_DUMP_FILENAME}"_cs16_*.raw
    else
        # Original zmq_iq_sub naming (iq_<prefix>_cs16_<utc>.raw).
        # Rename only the newest file; drop stale ones from earlier runs.
        NEWEST=$(ls -1t "${IQ_DUMP_FILENAME}"_cs16_*.raw 2>/dev/null | head -n 1)
        if [[ -n "${NEWEST}" && -f "${NEWEST}" ]]; then
            mv -f "${NEWEST}" "${NAME}"
        fi
        rm -f "${IQ_DUMP_FILENAME}"_cs16_*.raw
    fi

    if [[ "${IQ_DUMP_COMPRESS^^}" =~ (TRUE|YES|1) ]]; then
        zstd --no-progress --rm -f "${NAME}"
    fi
fi
