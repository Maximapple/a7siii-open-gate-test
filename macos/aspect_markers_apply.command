#!/bin/bash
# Sony A7S III (firmware 5.01): unlock all 8 stock-gated Aspect Marker options (16/16 ratios, AB37 clamp + AS37).
# Variable Shutter (HIGH_RES_SS) is already 100% enabled in stock A7S III 5.01 firmware.
# OFFLINE-EMULATED ONLY — not yet tested on physical hardware.
# 100% volatile RAM-only appFw.so patch (zero flash, NAND, Backup.bin, or sdboot-loader writes).
echo "==== A7S III Aspect Markers Apply (16 ratios, RAM-only) ===="
echo "OFFLINE-EMULATED ONLY — not yet tested on physical hardware."
cd "$(dirname "$0")" || exit 1
exec "$PWD/run.sh" apply aspect-markers "$@"
