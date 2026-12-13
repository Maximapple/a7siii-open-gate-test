#!/bin/bash
# A7S III (firmware 5.01): One-Button Dual Base ISO Toggle (dualbaseiso_s3_v1, q36/q37).
# OFFLINE-EMULATED ONLY -- not yet tested on physical hardware.
cd "$(dirname "$0")" || exit 1
exec "$PWD/run.sh" apply dualbaseiso "$@"
