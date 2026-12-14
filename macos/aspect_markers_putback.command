#!/bin/bash
# Sony A7S III (firmware 5.01): put Aspect Markers (AS38) and Backup_write clamp (AB38) back to stock.
# OFFLINE-EMULATED ONLY — not yet tested on physical hardware.
# 100% volatile RAM-only appFw.so patch.
echo "==== A7S III Aspect Markers Put Back (RAM-only) ===="
echo "OFFLINE-EMULATED ONLY — not yet tested on physical hardware."
cd "$(dirname "$0")" || exit 1
exec "$PWD/run.sh" apply aspect-markers-putback "$@"
