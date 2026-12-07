#!/bin/bash
# A7S III (5.01): READ-ONLY check (n36) for nrmenu_s3_v1 (Video NR menu + Custom Key + 2560p playback classifier). Zero writes.
cd "$(dirname "$0")" || exit 1
exec "$PWD/run.sh" check nrmenu-check "$@"
