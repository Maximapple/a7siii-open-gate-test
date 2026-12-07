#!/bin/bash
# A7S III (5.01): Apply (l36 check + l37 COW mprotect) for pal25_hevc_422_s3_v1 (XAVC S 4K 25p 4:2:2 10-bit 140M -> HEVC 4:2:2 10-bit).
# OFFLINE-EMULATED ONLY — NOT YET RUN ON PHYSICAL HARDWARE.
cd "$(dirname "$0")" || exit 1
exec "$PWD/run.sh" apply pal25-hevc422 "$@"
