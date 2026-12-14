#!/bin/bash
# Sony A7S III (firmware 5.01): read-only check for Backup_write clamp (AB36) and 16-ratio Aspect Markers (AS36).
# Variable Shutter (HIGH_RES_SS) is already 100% enabled in stock A7S III 5.01 firmware.
# OFFLINE-EMULATED ONLY — not yet tested on physical hardware.
# Zero writes: reads appFw.so RAM only.
echo "==== A7S III Aspect Markers Check (read-only, zero writes) ===="
echo "OFFLINE-EMULATED ONLY — not yet tested on physical hardware."
cd "$(dirname "$0")" || exit 1
exec "$PWD/run.sh" apply aspect-markers-check "$@"
