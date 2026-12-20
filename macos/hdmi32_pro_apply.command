#!/bin/bash
# A7S III (firmware 5.01): HDMI 3:2 Cinema OSD full-height active/letterbox (hdmi32_pro_s3_v1). OFFLINE-EMULATED ONLY - NOT YET RUN ON PHYSICAL HARDWARE.
# WRITES into the camera's volatile RAM only (60 sites, 0xb79200..0xb793d0 cave). Put back with hdmi32_pro_putback or a 10-second battery pull.
cd "$(dirname "$0")" || exit 1
exec "$PWD/run.sh" apply hdmi32-pro "$@"
