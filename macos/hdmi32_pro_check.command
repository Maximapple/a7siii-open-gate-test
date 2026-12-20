#!/bin/bash
# A7S III (firmware 5.01): read-only check (m46) for HDMI 3:2 Cinema OSD (hdmi32_pro_s3_v1). OFFLINE-EMULATED ONLY - NOT YET RUN ON PHYSICAL HARDWARE.
# READ-ONLY (zero memory writes): inspects all 7 guards and 60 sites.
cd "$(dirname "$0")" || exit 1
exec "$PWD/run.sh" apply hdmi32-pro-check "$@"
