#!/bin/bash
# A7S III (firmware 5.01): read-only coprocessor RAM probe (h15) for hfr_fallback_s3_v3.
# Reads *(uint16_t*)0x12a4ba8 and surrounding Imager/debug/C-col words and verifies guards/sites; zero writes.
cd "$(dirname "$0")" || exit 1
exec "$PWD/run.sh" apply hfr-probe "$@"
