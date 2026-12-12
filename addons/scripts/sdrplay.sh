#!/bin/bash
# Legacy launcher. The observer and optional check-sdr.sh boot gate manage SDRplay.
cd || exit
exec "$@"
