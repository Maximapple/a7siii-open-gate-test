#!/bin/bash
# A7S III (firmware 5.01): put Cine EI suite (i38, t42, o42) back to stock.
# OFFLINE-EMULATED ONLY — NOT YET RUN ON PHYSICAL HARDWARE. Switch Log Shooting to Off first or cold boot (10s battery pull).
cd "$(dirname "$0")" || exit 1
exec "$PWD/run.sh" apply cineei-putback "$@"
