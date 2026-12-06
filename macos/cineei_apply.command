#!/bin/bash
# A7S III (firmware 5.01): unlock Cine EI / Cine EI Quick, Base ISO (800 / 12800), and Exposure Index (cineei2 + ceiiso + bkclamp3).
# OFFLINE-EMULATED ONLY — NOT YET RUN ON PHYSICAL HARDWARE. 100% volatile RAM-only (zero flash/NVRAM/Backup writes).
# Runs read-only checks (o40, t40, i36) first, then applies o41, t41, i37. Apply in Stills with Log Shooting = Off.
cd "$(dirname "$0")" || exit 1
exec "$PWD/run.sh" apply cineei "$@"
