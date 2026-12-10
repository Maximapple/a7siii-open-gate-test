#!/bin/bash
# A7S III (firmware 5.01): OFFLINE-EMULATED ONLY — not yet tested on physical A7S III hardware.
# Put back 4224x2816 24p+30p open gate and screen steps (TW20, K17, TW6, N17, C20, S17). Pass --rate300 or --no-meta if applied with them.
cd "$(dirname "$0")" || exit 1
exec "$PWD/run.sh" apply putback4224-30 "$@"
