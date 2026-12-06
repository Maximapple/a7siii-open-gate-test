#!/bin/bash
# A7S III (firmware 5.01): Camera ID, Reel Number, Camera Position, and Cam ID + Reel# file naming (camid_s3_v1).
# OFFLINE-EMULATED ONLY (NOT YET RUN ON PHYSICAL HARDWARE). 100% volatile RAM-only (zero flash/NVRAM/Backup writes).
# Runs read-only check W18 first, then applies all 36 sites atomically in W19. Switch File Name Format back to Standard before cold boot or camid_putback.
cd "$(dirname "$0")" || exit 1
exec "$PWD/run.sh" apply camid "$@"
