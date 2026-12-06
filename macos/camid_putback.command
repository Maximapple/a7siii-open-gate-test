#!/bin/bash
# A7S III (firmware 5.01): put back camid_s3_v1 (W20). Switch File Name Format back to Standard on camera first.
cd "$(dirname "$0")" || exit 1
exec "$PWD/run.sh" apply camid-putback "$@"
