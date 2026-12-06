#!/bin/bash
# A7S III (firmware 5.01): put back De-Squeeze Display menu (dsqmenu_s3_v1).
# OFFLINE-EMULATED ONLY — NOT YET RUN ON PHYSICAL HARDWARE.
# 100% volatile RAM-only: runs M38 to remove the menu entry and restore all sites, pointers, and RB-trees.
cd "$(dirname "$0")" || exit 1
exec "$PWD/run.sh" apply dsqmenu-putback "$@"
