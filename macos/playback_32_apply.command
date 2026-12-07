#!/bin/bash
# A7S III (firmware 5.01): apply in-camera 3:2 playback fix for 3840x2560 10-bit clips (a29, avdec32_s3_v2; offline-emulated only, NOT yet run on a physical A7S III).
# WRITES into the camera's memory (not firmware, not settings). A cold boot (battery out for 10 seconds) returns it to stock.
cd "$(dirname "$0")" || exit 1
exec "$PWD/run.sh" apply playback "$@"
