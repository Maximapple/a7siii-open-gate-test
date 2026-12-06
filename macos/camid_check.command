#!/bin/bash
# A7S III (firmware 5.01): read-only check for camid_s3_v1 (W18). OFFLINE-EMULATED ONLY (NOT YET RUN ON PHYSICAL HARDWARE).
# Reads av-cam.bin guards, appFw.so support array / .rodata / .data.rel.ro sites, and 0x7f83a3e .bss inhibit byte. Writes nothing.
cd "$(dirname "$0")" || exit 1
exec "$PWD/run.sh" apply camid-check "$@"
