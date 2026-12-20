#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-only. Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
# Build the A7S III write libraries from the A7 IV helper's source (helper/readcheck.c), with this build's tables and constants.
# usage: build_s3_write.sh        (writes libJit_s3_<step>.so into this folder; L19/L20 use ogfile2560_hs_s_s3_v2, N19 uses ogfile2560_hs_s_s3_v1)
# Flags are those of helper/rebuild.sh. Differences from an A7 IV build: the headers of gen_s3_write.py, the A7S III libsencore.so to
# link against, and for levels 5/6 the sensor object's address and the offset of its drive-parameter pointer (modding/A7S3_PORT.md).
set -e
H="$(cd "$(dirname "$0")" && pwd)"
if [ -n "${S3_LIBSENCORE:-}" ]; then
  SEN="$S3_LIBSENCORE"
elif [ -f "$H/../../../work/extracted/a7s3_501/0700_part_image/dev/nflasha15/lib/libsencore.so" ]; then
  SEN="$H/../../../work/extracted/a7s3_501/0700_part_image/dev/nflasha15/lib/libsencore.so"
else
  SEN="$H/../../../../../../firmwares/a7siii/ghidra_targets/libsencore.so"
fi
if [ -n "${ZIG_PYTHON:-}" ]; then
  PY="$ZIG_PYTHON"
elif [ -x "$H/../../../work/venv_zig/Scripts/python.exe" ]; then
  PY="$H/../../../work/venv_zig/Scripts/python.exe"
else
  PY="python3"
fi
cd "$H/../helper"
CC=("$PY" -m ziglang cc -target aarch64-linux-gnu -std=gnu11 -O1 -Wall -Wextra -Werror -fPIC -shared -nostdlib -ffreestanding
    -fno-stack-protector -fno-builtin -fno-asynchronous-unwind-tables -Wl,-soname,libJit.so -Wl,--no-undefined -Wl,-z,now -g0 -s -Wl,-z,max-page-size=4096)
if [ "${1:-}" != "--only-ddxbase" ] && [ "${1:-}" != "--only-hdmi32" ]; then
for L in 5 6; do
  "${CC[@]}" -DLEVEL=$L '-DSITES_H="expected_sites_ogsq_s3_v5.h"' '-DDESIGN_LABEL="ogsq_s3_v5"' -DIMAGER=0x12a41f0UL -DCTRL_DRVPARAM=0x698U \
    readcheck.c "$SEN" -o "$H/libJit_s3_L$L.so"
done
for L in 16 17; do
  "${CC[@]}" -DLEVEL=$L '-DWORDS_H="expected_words_outsz2560_s3_v1.h"' readcheck.c "$SEN" -o "$H/libJit_s3_L$L.so"
done
for L in 19 20; do
  "${CC[@]}" -DLEVEL=$L '-DMP_H="expected_mp_ogfile2560_hs_s_s3_v2.h"' -DAVCAM_PHYS=0x401000000UL readcheck.c -o "$H/libJit_s3_L$L.so"
done
"${CC[@]}" -DLEVEL=19 '-DMP_H="expected_mp_ogfile2560_hs_s_s3_v1.h"' -DAVCAM_PHYS=0x401000000UL readcheck.c -o "$H/libJit_s3_N19.so"
# The rear-screen steps (modding/A7S3_PORT.md sections 26 and 27): the same levels with other tables. S = screen ratio words, C = C3 routine in appFw.so.
for L in 16 17; do
  "${CC[@]}" -DLEVEL=$L '-DWORDS_H="expected_words_lcdratio32_s3_v1.h"' readcheck.c "$SEN" -o "$H/libJit_s3_S$L.so"
done
for L in 19 20; do
  "${CC[@]}" -DLEVEL=$L '-DMP_H="expected_mp_lcdcycle_s3_v3.h"' -DAVCAM_PHYS=0x401000000UL readcheck.c -o "$H/libJit_s3_C$L.so"
done
# The 4224 x 2816 state (modding/A7S3_PORT.md section 32): the same levels with other tables. H = sensor side with the first stage passed one
# to one (ogh2816_s3_v1), D = output planes (dmm7slot_s3_v1), K = output size and encoder side at 4224 x 2816, J = the encoder side without the
# MP4 header size (K20 puts it back too: its sites are K19's without the nine header instructions), R = the encoder side at 300 Mbps.
for L in 5 6; do
  "${CC[@]}" -DLEVEL=$L '-DSITES_H="expected_sites_ogh2816_s3_v1.h"' '-DDESIGN_LABEL="ogh2816_s3_v1"' -DIMAGER=0x12a41f0UL -DCTRL_DRVPARAM=0x698U     readcheck.c "$SEN" -o "$H/libJit_s3_H$L.so"
done
for L in 16 17; do
  "${CC[@]}" -DLEVEL=$L '-DWORDS_H="expected_words_dmm7slot_s3_v1.h"' readcheck.c "$SEN" -o "$H/libJit_s3_D$L.so"
  "${CC[@]}" -DLEVEL=$L '-DWORDS_H="expected_words_outsz4224_s3_v1.h"' readcheck.c "$SEN" -o "$H/libJit_s3_K$L.so"
done
for L in 19 20; do
  "${CC[@]}" -DLEVEL=$L '-DMP_H="expected_mp_ogfile4224_s3_v1.h"' -DAVCAM_PHYS=0x401000000UL readcheck.c -o "$H/libJit_s3_K$L.so"
  "${CC[@]}" -DLEVEL=$L '-DMP_H="expected_mp_ogfile4224r300_s3_v1.h"' -DAVCAM_PHYS=0x401000000UL readcheck.c -o "$H/libJit_s3_R$L.so"
done
"${CC[@]}" -DLEVEL=19 '-DMP_H="expected_mp_ogfile4224nm_s3_v1.h"' -DAVCAM_PHYS=0x401000000UL readcheck.c -o "$H/libJit_s3_J19.so"
# N16 / N17 (2026-11-29, F1263; modding/A7S3_PORT.md section 34): the output planes with the HD layout's last 0x3f6 slot as a spacer
# (dmm7slot_s3_v2). D16's enlarged HD plane put that layout over its block and movie mode froze; N16 replaces D16 in apply4224.
for L in 16 17; do
  "${CC[@]}" -DLEVEL=$L '-DWORDS_H="expected_words_dmm7slot_s3_v2.h"' readcheck.c "$SEN" -o "$H/libJit_s3_N$L.so"
done
# Noise reduction control levers (CamNrv 3DNR bypass, CAMNRS spatial NR bypass, LIM28 bypass).
for P in "V nrvoff" "Y nrsoff" "U lim28off" "Z nrslim28off"; do
  set -- $P
  for L in 16 17; do
    "${CC[@]}" -DLEVEL=$L "-DWORDS_H=\"expected_words_$2_s3_v1.h\"" readcheck.c "$SEN" -o "$H/libJit_s3_$1$L.so"
  done
done
# Animal Eye AF in video (A16/A17 = cpapp-b.bin CameraParamImpl::vfn2 movie gate bypass; A19/A20 = appFw.so feature matrix + HAITA count).
for L in 16 17; do
  "${CC[@]}" -DLEVEL=$L '-DWORDS_H="expected_words_animaleye_cp_s3_v1.h"' readcheck.c "$SEN" -o "$H/libJit_s3_A$L.so"
done
for L in 19 20; do
  "${CC[@]}" -DLEVEL=$L '-DMP_H="expected_mp_animaleye_appfw_s3_v1.h"' -DAVCAM_PHYS=0x401000000UL readcheck.c -o "$H/libJit_s3_A$L.so"
done
# V5 / V6 (ogsq60_s3_v1), Y19 / Y20 (ogfile2560_60p_s3_v1), Z19 / Z20 (encmem_s3_v1): 3840x2560 59.94p / 50p (OFFLINE-EMULATED ONLY - not yet tested on physical hardware).
for L in 5 6; do
  "${CC[@]}" -DLEVEL=$L '-DSITES_H="expected_sites_ogsq60_s3_v1.h"' '-DDESIGN_LABEL="ogsq60_s3_v1"' -DIMAGER=0x12a41f0UL -DCTRL_DRVPARAM=0x698U \
    readcheck.c "$SEN" -o "$H/libJit_s3_V$L.so"
done
for L in 19 20; do
  "${CC[@]}" -DLEVEL=$L '-DMP_H="expected_mp_ogfile2560_60p_s3_v1.h"' -DAVCAM_PHYS=0x401000000UL readcheck.c -o "$H/libJit_s3_Y$L.so"
  "${CC[@]}" -DLEVEL=$L '-DMP_H="expected_mp_encmem_s3_v1.h"' -DAVCAM_PHYS=0x401000000UL readcheck.c -o "$H/libJit_s3_Z$L.so"
done
fi
if [ "${1:-}" != "--only-hdmi32" ]; then
  # Open-gate dead/hot-pixel fix (ddxbase_s3_v1): read-only check (B15), cave (E16/E17), single atomic commit word (B16/B17).
  "${CC[@]}" -Wno-unused-function -Wno-unused-const-variable -Wno-unused-variable -DDUMP=0 \
    -I "$H/../helper" -I "$H" "$H/ddxbase_check.c" "$SEN" -o "$H/libJit_s3_B15.so"
  for L in 16 17; do
    "${CC[@]}" -DLEVEL=$L '-DWORDS_H="expected_words_ddxbase_s3_cave_v1.h"' readcheck.c "$SEN" -o "$H/libJit_s3_E$L.so"
    "${CC[@]}" -DLEVEL=$L '-DWORDS_H="expected_words_ddxbase_s3_commit_v1.h"' readcheck.c "$SEN" -o "$H/libJit_s3_B$L.so"
  done
fi
if [ "${1:-}" != "--only-ddxbase" ] && [ "${1:-}" != "--only-hdmi32" ]; then
  # Big 6 Home Screen (big6_s3_v1, 2026-12-06; port of the A7 IV's big6_v1): Sony's HOME function on the movie custom keys, three key-type
  # bytes of appFw.so's custom-key table. Levels 36 (check, read-only), 37 (apply), 38 (put back) of helper/readcheck.c with -DPB_H; the
  # libraries print the design's build id, which s3_run.py checks.
  for L in 36 37 38; do
    "${CC[@]}" -DLEVEL=$L '-DPB_H="expected_pb_big6_s3_v1.h"' readcheck.c -o "$H/libJit_s3_G$L.so"
  done
fi
if [ "${1:-}" = "" ] || [ "${1:-}" = "--only-hdmi32" ]; then
  # HDMI 3:2 framing + Cinema OSD (hdmi32_s3_v1: m43..m45; hdmi32_pro_s3_v1: m46..m48).
  for L in 43 44 45; do
    "${CC[@]}" -DLEVEL=$L '-DWORDS_H="expected_words_hdmi32_s3_v1.h"' readcheck.c "$SEN" -o "$H/libJit_s3_m$L.so"
  done
  for L in 46 47 48; do
    "${CC[@]}" -DLEVEL=$L '-DWORDS_H="expected_words_hdmi32_pro_s3_v1.h"' readcheck.c "$SEN" -o "$H/libJit_s3_m$L.so"
  done
fi
if [ "${1:-}" != "--only-ddxbase" ] && [ "${1:-}" != "--only-hdmi32" ]; then
  # 4-Axis Anamorphic IBIS Roll Lock (disable Roll axis compensation, preserve Pitch/Yaw/X/Y; OFFLINE-EMULATED ONLY — NOT YET RUN ON PHYSICAL HARDWARE).
  for L in 16 17; do
    "${CC[@]}" -DLEVEL=$L '-DWORDS_H="expected_words_ibisroll_s3_v1.h"' readcheck.c "$SEN" -o "$H/libJit_s3_r$L.so"
  done
fi
if [ "${1:-}" != "--only-ddxbase" ] && [ "${1:-}" != "--only-hdmi32" ]; then
  # M16 / M17 (2026-12-10; EXPERIMENTAL, NOT RUN): Blackmagic RAW metadata to a Video Assist. M16 writes new coprocessor code into the code
  # section's padding and then three hook words (brawmeta_s3_v1; its undo runs backwards, WORDS_UNDO_REVERSE); M17 puts back the hooks only.
  "${CC[@]}" -DLEVEL=16 '-DWORDS_H="expected_words_brawmeta_s3_v1.h"' readcheck.c "$SEN" -o "$H/libJit_s3_M16.so"
  "${CC[@]}" -DLEVEL=17 '-DWORDS_H="expected_words_brawhooks_s3_v1.h"' readcheck.c "$SEN" -o "$H/libJit_s3_M17.so"
fi
# 4-Axis Anamorphic IBIS Roll Lock (disable Roll axis compensation, preserve Pitch/Yaw/X/Y; OFFLINE-EMULATED ONLY — NOT YET RUN ON PHYSICAL HARDWARE).
for L in 16 17; do
  "${CC[@]}" -DLEVEL=$L '-DWORDS_H="expected_words_ibisroll_s3_v1.h"' readcheck.c "$SEN" -o "$H/libJit_s3_r$L.so"
done
# 4K 100p/120p Gyroflow metadata (gyro120_s3_v1: 1 instruction in libmpr.so mpr::GetLmbMlogRecStatus; OFFLINE-EMULATED ONLY — not yet tested on physical hardware).
for L in 19 20; do
  "${CC[@]}" -DLEVEL=$L '-DMP_H="expected_mp_gyro120_s3_v1.h"' -DAVCAM_PHYS=0x401000000UL readcheck.c -o "$H/libJit_s3_W$L.so"
done
cd "$H"
hash_file() {
  if command -v sha256sum >/dev/null 2>&1; then sha256sum "$1" | cut -d' ' -f1; else shasum -a 256 "$1" | cut -d' ' -f1; fi
}
if [ "${1:-}" = "--only-ddxbase" ]; then
  for N in B15 E16 E17 B16 B17; do echo "$(hash_file libJit_s3_$N.so) $(wc -c < libJit_s3_$N.so | tr -d ' ') step $N"; done
elif [ "${1:-}" = "--only-hdmi32" ]; then
  for N in m43 m44 m45 m46 m47 m48; do echo "$(hash_file libJit_s3_$N.so) $(wc -c < libJit_s3_$N.so | tr -d ' ') step $N"; done
else
  for L in 5 6 16 17 19 20; do echo "$(hash_file libJit_s3_L$L.so) $(wc -c < libJit_s3_L$L.so | tr -d ' ') level $L"; done
  for N in S16 S17 C19 C20 N19 H5 H6 D16 D17 K16 K17 K19 K20 J19 R19 R20 N16 N17 V16 V17 Y16 Y17 U16 U17 Z16 Z17 A16 A17 A19 A20 B15 E16 E17 B16 B17 G36 G37 G38 M16 M17 r16 r17 V5 V6 Y19 Y20 Z19 Z20 W19 W20 m43 m44 m45 m46 m47 m48; do echo "$(hash_file libJit_s3_$N.so) $(wc -c < libJit_s3_$N.so | tr -d ' ') step $N"; done
fi
