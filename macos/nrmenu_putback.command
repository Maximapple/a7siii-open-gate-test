#!/bin/bash
# A7S III (5.01): Put back (n38) for nrmenu_s3_v1 to stock appFw.so bytes.
cd "$(dirname "$0")" || exit 1
exec "$PWD/run.sh" putback nrmenu-putback "$@"
