#!/bin/bash
# A7S III (firmware 5.01): RED Log3G10 + RWG (LG16 + RW16). OFFLINE-EMULATED ONLY (NOT yet tested on physical hardware).
# Set Picture Profile Gamma=S-Log3 and Color Mode=S-Gamut3.Cine. Mutually exclusive with ARRI LogC4/AWG4.
VERSION="1.0"
export KIT_LAUNCHER="A7S III RED Log3G10 + RWG apply" KIT_VERSION="$VERSION"
printf '\033]0;%s\007' "A7S III RED Log3G10 + RWG apply - kit $VERSION"
echo "==== A7S III RED Log3G10 + RWG apply, kit $VERSION ===="
echo "A7S III open gate test kit $VERSION (build 0a87f0ef7f662a9f6288584e93f0d6e8) - Copyright (C) 2026 Arcane Lantern, https://github.com/ArcaneLantern"
echo "GPL-3.0-only with additional terms (see NOTICE). No warranty: patching a camera is at your own risk."
cd "$(dirname "$0")" || exit 1
exec "$PWD/run.sh" apply red-look "$@"
