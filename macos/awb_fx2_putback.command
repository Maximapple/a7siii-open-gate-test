#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-only. Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
# A7S III (firmware 5.01): FX2-style AWB Priority tuning put back (awb_fx2_s3_v1, O17).
# WRITES into the camera's memory to restore stock cpapp-b.bin LDRB.W instructions. A 10-second battery pull also restores stock.
VERSION="1.0"
export KIT_LAUNCHER="A7S III FX2 AWB Priority putback" KIT_VERSION="$VERSION"
printf '\033]0;%s\007' "A7S III FX2 AWB Priority putback - kit $VERSION"
echo "==== A7S III FX2 AWB Priority putback, kit $VERSION ===="
echo "A7S III open gate test kit $VERSION (build 0a87f0ef7f662a9f6288584e93f0d6e8) - Copyright (C) 2026 Arcane Lantern, https://github.com/ArcaneLantern"
echo "GPL-3.0-only with additional terms (see NOTICE). No warranty: patching a camera is at your own risk."
cd "$(dirname "$0")" || exit 1
exec "$PWD/run.sh" apply awb-fx2-putback "$@"
