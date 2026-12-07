#!/bin/bash
# A7S III (5.01): Apply (n36 check + n37) for nrmenu_s3_v1 (Video NR native menu + Custom Key + 2560p playback classifier).
# OFFLINE-EMULATED ONLY — NOT YET RUN ON PHYSICAL HARDWARE.
cd "$(dirname "$0")" || exit 1
exec "$PWD/run.sh" apply nrmenu "$@"
