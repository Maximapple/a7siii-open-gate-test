#!/bin/bash
# A7S III (firmware 5.01): put back HFR 50p/60p/120p 16:9 auto-fallback (hfr_fallback_s3_v3) back to stock.
# Restores libmpr.so (h38) and 4 atomic cpapp hooks (k17) first, then zeroes cave (h17). Cold boot also restores stock.
cd "$(dirname "$0")" || exit 1
exec "$PWD/run.sh" apply hfr-fallback-putback "$@"
