#!/bin/bash
# A7S III (firmware 5.01): put back HDMI 3:2 Cinema OSD (hdmi32_pro_s3_v1). Restores hooks/sites and zeroes the cave (m48).
cd "$(dirname "$0")" || exit 1
exec "$PWD/run.sh" apply hdmi32-pro-putback "$@"
