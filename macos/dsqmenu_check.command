#!/bin/bash
# A7S III (firmware 5.01): read-only check for De-Squeeze Display menu (dsqmenu_s3_v1).
# OFFLINE-EMULATED ONLY — NOT YET RUN ON PHYSICAL HARDWARE.
# READ-ONLY (zero memory, flash, NVRAM, or Backup writes): checks M36 sites, guards, pointers, RB-trees, and block.
cd "$(dirname "$0")" || exit 1
exec "$PWD/run.sh" apply dsqmenu-check "$@"
