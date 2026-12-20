#!/bin/bash
# A7S III (firmware 5.01): put back HDMI 3:2 framing (hdmi32_s3_v1). Restores all 24 sites back to stock (m45).
cd "$(dirname "$0")" || exit 1
exec "$PWD/run.sh" apply hdmi32-putback "$@"
