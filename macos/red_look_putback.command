#!/bin/bash
# A7S III (firmware 5.01): put back RED Log3G10 + REDWideGamutRGB to stock S-Log3 + S-Gamut3.Cine (RW17, LG17).
VERSION="1.0"
export KIT_LAUNCHER="A7S III RED Log3G10 + RWG put back" KIT_VERSION="$VERSION"
printf '\033]0;%s\007' "A7S III RED Log3G10 + RWG put back - kit $VERSION"
echo "==== A7S III RED Log3G10 + RWG put back, kit $VERSION ===="
echo "A7S III open gate test kit $VERSION (build 0a87f0ef7f662a9f6288584e93f0d6e8) - Copyright (C) 2026 Arcane Lantern, https://github.com/ArcaneLantern"
echo "GPL-3.0-only with additional terms (see NOTICE). No warranty: patching a camera is at your own risk."
cd "$(dirname "$0")" || exit 1
exec "$PWD/run.sh" apply red-look-putback "$@"
