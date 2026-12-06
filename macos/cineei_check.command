#!/bin/bash
# A7S III (firmware 5.01): READ-ONLY check (o40, t40, i36) for Cine EI suite (cineei2 + ceiiso + bkclamp3).
# OFFLINE-EMULATED ONLY — NOT YET RUN ON PHYSICAL HARDWARE. Zero memory writes.
cd "$(dirname "$0")" || exit 1
exec "$PWD/run.sh" apply cineei-check "$@"
