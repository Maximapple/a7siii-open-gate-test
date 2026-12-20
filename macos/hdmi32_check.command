#!/bin/bash
# A7S III (firmware 5.01): read-only check (m43) for HDMI 3:2 framing (hdmi32_s3_v1). OFFLINE-EMULATED ONLY - NOT YET RUN ON PHYSICAL HARDWARE.
# READ-ONLY (zero memory writes): inspects all 12 guards and 24 sites.
cd "$(dirname "$0")" || exit 1
exec "$PWD/run.sh" apply hdmi32-check "$@"
