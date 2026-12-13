#!/bin/bash
# A7S III (firmware 5.01): Put back One-Button Dual Base ISO Toggle (q38).
cd "$(dirname "$0")" || exit 1
exec "$PWD/run.sh" apply dualbaseiso-putback "$@"
