#!/bin/bash
# A7S III (firmware 5.01): put back in-camera 3:2 playback fix (a30, avdec32_s3_v2).
# WRITES into the camera's memory (not firmware, not settings). A cold boot (battery out for 10 seconds) also returns it to stock.
cd "$(dirname "$0")" || exit 1
exec "$PWD/run.sh" apply playback-putback "$@"
