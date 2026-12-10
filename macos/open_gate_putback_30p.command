#!/bin/bash
# A7S III (firmware 5.01): OFFLINE-EMULATED ONLY — not yet tested on physical A7S III hardware.
# Put back 3840x2560 24p+30p open gate and screen steps (TO20, L17, TO6, C20, S17). Pass --si or --no-meta if applied with them.
cd "$(dirname "$0")" || exit 1
exec "$PWD/run.sh" apply putback30 "$@"
