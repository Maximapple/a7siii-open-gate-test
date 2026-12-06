#!/bin/bash
# A7S III (firmware 5.01): apply HFR 50p/60p/120p 16:9 auto-fallback (hfr_fallback_s3_v3). OFFLINE-EMULATED ONLY — NOT YET RUN ON PHYSICAL HARDWARE.
# Run hfr_probe first. Enables seamless 3:2 open gate (<=25p) alongside L5/L19 with automatic 16:9 fallback at 29.97p/50p/59.94p/100p/119.88p and S&Q >25fps.
cd "$(dirname "$0")" || exit 1
exec "$PWD/run.sh" apply hfr-fallback "$@"
