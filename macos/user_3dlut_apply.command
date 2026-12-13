#!/bin/bash
# A7S III (firmware 5.01): Native 17^3 User 3D-LUT (PPLUT1-4 + Display LUT + User1-16 .cube;
# 100% volatile RAM-only LC37+UA37). OFFLINE-EMULATED ONLY — not yet tested on physical hardware.
# WRITES into the camera's memory (not firmware, not settings). A cold boot (battery out for 10 seconds) returns it to stock.
cd "$(dirname "$0")" || exit 1
exec "$PWD/run.sh" apply --user-3dlut-only "$@"
