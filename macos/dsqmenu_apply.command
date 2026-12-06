#!/bin/bash
# A7S III (firmware 5.01): De-Squeeze Display menu (dsqmenu_s3_v1).
# OFFLINE-EMULATED ONLY — NOT YET RUN ON PHYSICAL HARDWARE.
# 100% volatile RAM-only (zero flash, NVRAM, or Backup writes): adds Setup -> Display Option -> De-Squeeze Display
# (Off, 1.25x, 1.33x, 1.5x, 1.6x, 1.66x, 1.8x, 2.0x, 1.33x Turned), movie & stills, assignable to custom key.
# Runs M36 (read-only check) then M37 (apply). Put back with dsqmenu_putback or a 10-second battery pull.
cd "$(dirname "$0")" || exit 1
exec "$PWD/run.sh" apply dsqmenu "$@"
