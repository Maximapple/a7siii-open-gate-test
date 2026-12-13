#!/bin/bash
# A7S III (firmware 5.01): Put back Native 17^3 User 3D-LUT (UA38+LC38).
# OFFLINE-EMULATED ONLY — not yet tested on physical hardware.
# WRITES into the camera's memory (not firmware, not settings). A cold boot (battery out for 10 seconds) returns it to stock.
cd "$(dirname "$0")" || exit 1
exec "$PWD/run.sh" apply --user-3dlut-putback "$@"
