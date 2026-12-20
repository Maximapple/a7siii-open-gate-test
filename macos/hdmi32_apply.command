#!/bin/bash
# A7S III (firmware 5.01): HDMI 3:2 framing + desqueeze + bar framing (hdmi32_s3_v1). OFFLINE-EMULATED ONLY - NOT YET RUN ON PHYSICAL HARDWARE.
# WRITES into the camera's volatile RAM only (24 sites). Put back with hdmi32_putback or a 10-second battery pull.
cd "$(dirname "$0")" || exit 1
exec "$PWD/run.sh" apply hdmi32 "$@"
