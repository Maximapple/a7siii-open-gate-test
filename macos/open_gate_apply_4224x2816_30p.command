#!/bin/bash
# A7S III (firmware 5.01): OFFLINE-EMULATED ONLY — not yet tested on physical A7S III hardware.
# Apply 4224x2816 open gate at 24p (23.98p) and 30p (29.97p), including SteadyShot Active modes (0x8c0, 0x28c0, 0x820, 0x2820):
# output planes (N16), sensor (TW5), output size (K16), encoder (TW19, or pass --rate300 for TWR19 / --no-meta for TWN19), plus screen steps.
# Do NOT record at 50p/60p/120p. Put back with open_gate_putback_4224x2816_30p.command (with matching flags).
cd "$(dirname "$0")" || exit 1
exec "$PWD/run.sh" apply apply4224-30 "$@"
