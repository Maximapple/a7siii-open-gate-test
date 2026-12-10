#!/usr/bin/env python3
"""Build merged 4-mode 29.97p (30p) Open Gate sensor designs & headers for Sony A7S III (ILCE-7SM3 5.01).

Generates:
  windows/tools/modding/designs/ogsq_s3_30_v1.json                  (3840x2560, ratio 16/19, 23.98p + 29.97p)
  windows/tools/modding/designs/ogh2816_s3_30_v1.json               (4224x2816, ratio 27/32, 23.98p + 29.97p)
  windows/tools/camera_tests/CT6_memory_read_check/helper/expected_sites_ogsq_s3_30_v1.h
  windows/tools/camera_tests/CT6_memory_read_check/helper/expected_sites_ogh2816_s3_30_v1.h

Modes patched (single 59.94 Hz timing variant per mode on A7S III, REC = 0x15c = 348 B):
  - 0x8c0  (index 12) + 0x28c0 (index 13): 23.98p open-gate readout (from 0xe011 index 37; VMAX=4788/4780)
  - 0x820  (index 10) + 0x2820 (index 11): 29.97p open-gate readout (from 0xe011 index 37; VMAX=3836/4600)
  - Shared left/right picture records 0xbcfff8 & 0xbd0bb0 (taken from ogsq_s3_v5 / ogh2816_s3_v1).

Self-checks against A7S III 5.01 cpapp-b.bin in ARM32 Thumb-2 Unicorn:
  1. All 40 stock records match helper_s3/s3_reference.json emulated_stock_records bit-for-bit.
  2. Only modes {0x820, 0x2820, 0x8c0, 0x28c0} change across all 40 modes.
  3. Mode 0x8c0 record under ogsq_s3_30_v1 / ogh2816_s3_30_v1 matches ogsq_s3_v5 / ogh2816_s3_v1 bit-for-bit.
  4. Mode 0x820 / 0x2820 timings match (313, 3836, 137, 19) / (313, 4600, 23, 1) and height=2832.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import struct
from pathlib import Path

from unicorn import UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_THUMB, UC_PROT_ALL, Uc
from unicorn.arm_const import (
    UC_ARM_REG_C1_C0_2,
    UC_ARM_REG_FPEXC,
    UC_ARM_REG_LR,
    UC_ARM_REG_PC,
    UC_ARM_REG_R0,
    UC_ARM_REG_R1,
    UC_ARM_REG_R2,
    UC_ARM_REG_SP,
)

HERE = Path(__file__).resolve().parent
MOD = HERE.parent
DES = MOD / "designs"
ROOT = HERE.parents[3]
HELPER = ROOT / "windows/tools/camera_tests/CT6_memory_read_check/helper"
HELPER_S3 = ROOT / "windows/tools/camera_tests/CT6_memory_read_check/helper_s3"

BASE = 0x108000
REC_BASE = 0x1FE0504
NMODES = 40
SRC_IDX = 37  # 0xe011
REC_SIZE = 0x15C  # 348 B

# ARM32 Thumb-2 sensor calc coordinates in A7S III 5.01 cpapp-b.bin
CTOR = 0x86D716
CALC = 0x86F63E
LOG_FN = 0x9FAA12
OBJ_ADDR = 0x08010000
CTRL_DRVPARAM = 0x698
CFG_PTR = OBJ_ADDR + 0x548

# Sensor tables (RAM addresses; file_off = ram - BASE)
TBL_IDS = 0xC70624
TBL_COLMAP = (0xC703CC, 8)
TBL_RX = (0xC70E44, 12)
TBL_RX2 = (0xC717A4, 16)
TBL_D = (0xC71A24, 28)
TBL_TIM = (0xC71024, 24)
TBL_TIM_B = (0xC713E4, 24)
TBL_WIN = (0xD67C00, 38)
TBL_ST1 = (0xD681F0, 38)
TBL_LC = (0xD687E0, 14)
TBL_CROP = (0xC706C4, 20)
TBL_GEO = (0xC17F8C, 12)
TBL_RL = (0xD68A16, 18)

ALL_MODE_TARGETS = [
    (12, 0x8C0,  (313, 4788, 57, 34),  (313, 4780, 239, 193), (1174, 1172, 728, 728)),
    (13, 0x28C0, (313, 4788, 57, 34),  (313, 4780, 239, 193), (1174, 1172, 728, 728)),
    (10, 0x820,  (313, 3836, 137, 19), (313, 4600, 23, 1),    (936, 1127, 728, 728)),
    (11, 0x2820, (313, 3836, 137, 19), (313, 4600, 23, 1),    (936, 1127, 728, 728)),
]

VARIANTS = {
    "ogsq_s3_30_v1": {
        "ref_v5": "ogsq_s3_v5",
        "title": "3840x2560 Open Gate at 23.98p and 29.97p (0x8c0/0x28c0 + 0x820/0x2820, 4-mode MULTI_REC, ratio 16/19)",
        "out_raster": [3840, 2560],
        "aspect_ratio": [16, 19],
        "ratio_tuple": (16, 19),
    },
    "ogh2816_s3_30_v1": {
        "ref_v5": "ogh2816_s3_v1",
        "title": "4224x2816 Open Gate at 23.98p and 29.97p (0x8c0/0x28c0 + 0x820/0x2820, 4-mode MULTI_REC, ratio 27/32)",
        "out_raster": [4224, 2816],
        "aspect_ratio": [27, 32],
        "ratio_tuple": (27, 32),
    },
}


def find_cpapp(explicit_path: str | None = None) -> Path:
    cands: list[Path] = []
    if explicit_path:
        cands.append(Path(explicit_path))
    if os.environ.get("A7S3_CPAPP_B"):
        cands.append(Path(os.environ["A7S3_CPAPP_B"]))
    if os.environ.get("A7S3_FW_DEV"):
        d = Path(os.environ["A7S3_FW_DEV"])
        cands.extend([d / "nflasha8_unpacked/cpapp-b.bin", d / "nflasha8/cpapp-b.bin"])
    cands.extend([
        ROOT / "work/extracted/a7s3_501/0700_part_image/dev/nflasha8_unpacked/cpapp-b.bin",
        ROOT / "work/extracted/k2/0700_part_image/dev/nflasha8_unpacked/cpapp-b.bin",
    ])
    for p in cands:
        if p.is_file():
            return p
    raise FileNotFoundError("A7S III 5.01 cpapp-b.bin not found; pass --cpapp PATH or set A7S3_CPAPP_B")


def run_all_calc(cp: bytes, hz_flag: int = 0) -> list[bytes]:
    """Run cpapp-b.bin Thumb-2 sensor calculator across all 40 modes."""
    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    uc.mem_map(0x00100000, 0x03000000, UC_PROT_ALL)
    uc.mem_write(BASE, cp)
    uc.mem_map(OBJ_ADDR, 0x00200000, UC_PROT_ALL)
    uc.mem_map(0x00000000, 0x00010000, UC_PROT_ALL)
    uc.mem_map(0xF0000000, 0x06000000, UC_PROT_ALL)

    uc.reg_write(UC_ARM_REG_C1_C0_2, 0x00F00000)
    uc.reg_write(UC_ARM_REG_FPEXC, 0x40000000)

    def hk_log(u, addr, size, _):
        u.reg_write(UC_ARM_REG_R0, 0)
        u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))

    uc.hook_add(UC_HOOK_CODE, hk_log, begin=LOG_FN & ~1, end=(LOG_FN & ~1) + 2)

    HALT = 0x0000F000
    SP = 0x081F0000

    uc.reg_write(UC_ARM_REG_R0, OBJ_ADDR)
    uc.reg_write(UC_ARM_REG_SP, SP)
    uc.reg_write(UC_ARM_REG_LR, HALT | 1)
    uc.emu_start(CTOR | 1, HALT, count=500_000)

    param_ptr = struct.unpack("<I", uc.mem_read(OBJ_ADDR + CTRL_DRVPARAM, 4))[0]
    uc.reg_write(UC_ARM_REG_R0, param_ptr)
    uc.reg_write(UC_ARM_REG_R1, hz_flag)
    uc.reg_write(UC_ARM_REG_R2, CFG_PTR)
    uc.reg_write(UC_ARM_REG_SP, SP)
    uc.reg_write(UC_ARM_REG_LR, HALT | 1)
    uc.emu_start(CALC | 1, HALT, count=20_000_000)

    return [bytes(uc.mem_read(REC_BASE + i * REC_SIZE, REC_SIZE)) for i in range(NMODES)]


def trow(h: int, v: int, p: int, e: int) -> bytes:
    return struct.pack("<3I", h, v, 1 | (p << 8) | (e << 16)) * 2


def build_variant(name: str, cfg: dict, cp_stock: bytes, stock_recs: list[bytes]) -> tuple[dict, bytes]:
    ref_v5 = json.loads((DES / f"{cfg['ref_v5']}.json").read_text(encoding="utf8"))
    ref_lrc = [p for p in ref_v5["patches"] if p["kind"] == "R"]
    assert len(ref_lrc) == 2

    cp = bytearray(cp_stock)
    patches: list[dict] = []

    def emit(kind: str, ram: int, new: bytes, note: str) -> None:
        fo = ram - BASE
        old = bytes(cp_stock[fo : fo + len(new)])
        assert old != new, f"no-op patch at {ram:#x}: {note}"
        assert bytes(cp[fo : fo + len(new)]) == old, f"double patch at {ram:#x}"
        cp[fo : fo + len(new)] = new
        patches.append({
            "kind": kind,
            "addr": hex(ram),
            "old": old.hex(),
            "new": new.hex(),
            "note": note,
            "where": "file",
        })

    def tbl_ram(base: int, stride: int, idx: int) -> int:
        return base + idx * stride

    # Build L/R record patches first (same ordering style as ogsq_zv_30_v1, or sorted cleanly later)
    for rp in ref_lrc:
        emit("R", int(rp["addr"], 16), bytes.fromhex(rp["new"]), rp["note"])

    # Colmap[mode] = [0x01, mode_idx] (src 0xe011 index 37 -> [1, 37] in byte+u16? Copy exact bytes from src_idx!)
    src_col = cp_stock[tbl_ram(*TBL_COLMAP, SRC_IDX) - BASE : tbl_ram(*TBL_COLMAP, SRC_IDX) - BASE + 8]
    src_rx = cp_stock[tbl_ram(*TBL_RX, SRC_IDX) - BASE : tbl_ram(*TBL_RX, SRC_IDX) - BASE + 12]
    src_rx2 = cp_stock[tbl_ram(*TBL_RX2, SRC_IDX) - BASE : tbl_ram(*TBL_RX2, SRC_IDX) - BASE + 16]
    src_d = cp_stock[tbl_ram(*TBL_D, SRC_IDX) - BASE : tbl_ram(*TBL_D, SRC_IDX) - BASE + 28]
    src_win = cp_stock[tbl_ram(*TBL_WIN, SRC_IDX) - BASE : tbl_ram(*TBL_WIN, SRC_IDX) - BASE + 38]
    src_st1 = cp_stock[tbl_ram(*TBL_ST1, SRC_IDX) - BASE : tbl_ram(*TBL_ST1, SRC_IDX) - BASE + 38]
    src_lc = cp_stock[tbl_ram(*TBL_LC, SRC_IDX) - BASE : tbl_ram(*TBL_LC, SRC_IDX) - BASE + 14]
    src_crop = cp_stock[tbl_ram(*TBL_CROP, SRC_IDX) - BASE : tbl_ram(*TBL_CROP, SRC_IDX) - BASE + 20]
    src_geo = cp_stock[tbl_ram(*TBL_GEO, SRC_IDX) - BASE : tbl_ram(*TBL_GEO, SRC_IDX) - BASE + 12]

    for idx, mid, tim_t, tim_b_t, rl_t in ALL_MODE_TARGETS:
        mlab = hex(mid)
        # 1. geo: u16 at +0xa (2 bytes)
        emit("S", tbl_ram(*TBL_GEO, idx) + 0xA, src_geo[0xA:0xC], f"{mlab}: geo+0xa -> {src_geo[0xA:0xC].hex()} (V offset -> 0)")
        # 2. colmap: u32 at +0x0 (4 bytes)
        emit("S", tbl_ram(*TBL_COLMAP, idx), src_col[0:4], f"{mlab}: colmap+0 -> 0xe011 value (full height)")
        # 3. crop: +0x6 (2 bytes) & +0x12 (2 bytes)
        emit("S", tbl_ram(*TBL_CROP, idx) + 0x6, src_crop[0x6:0x8], f"{mlab}: crop+0x6 -> {src_crop[0x6:0x8].hex()}")
        emit("S", tbl_ram(*TBL_CROP, idx) + 0x12, src_crop[0x12:0x14], f"{mlab}: crop+0x12 -> {src_crop[0x12:0x14].hex()}")
        # 4. rx: +0 (2 bytes) & +4 (2 bytes)
        emit("S", tbl_ram(*TBL_RX, idx), src_rx[0:2], f"{mlab}: rx+0 -> 0xe011 value")
        emit("S", tbl_ram(*TBL_RX, idx) + 4, src_rx[4:6], f"{mlab}: rx+4 -> 0xe011 value")
        # 5. tim & tim_b: 24 bytes each = trow(...)
        emit("S", tbl_ram(*TBL_TIM, idx), trow(*tim_t),
             f"{mlab}: tim -> HMAX={tim_t[0]} VMAX={tim_t[1]} PE=({tim_t[2]},{tim_t[3]})")
        emit("S", tbl_ram(*TBL_TIM_B, idx), trow(*tim_b_t),
             f"{mlab}: tim_b -> HMAX={tim_b_t[0]} VMAX={tim_b_t[1]} PE=({tim_b_t[2]},{tim_b_t[3]})")
        # 6. rx2: +0 (2 bytes) & +4 (2 bytes)
        emit("S", tbl_ram(*TBL_RX2, idx), src_rx2[0:2], f"{mlab}: rx2+0 -> 0xe011 value")
        emit("S", tbl_ram(*TBL_RX2, idx) + 4, src_rx2[4:6], f"{mlab}: rx2+4 -> 0xe011 value")
        # 7. d: +4 (2 bytes)
        emit("S", tbl_ram(*TBL_D, idx) + 4, src_d[4:6], f"{mlab}: d+4 -> 0xe011 value")
        # 8. win: +0x12 (4 bytes) & +0x1a (2 bytes)
        emit("S", tbl_ram(*TBL_WIN, idx) + 0x12, src_win[0x12:0x16], f"{mlab}: win+0x12 -> 0xe011 value")
        emit("S", tbl_ram(*TBL_WIN, idx) + 0x1A, src_win[0x1A:0x1C], f"{mlab}: win+0x1a -> 0xe011 value")
        # 9. st1: +0x16 (2 bytes), +0x1a (2 bytes), +0x1e (2 bytes)
        emit("S", tbl_ram(*TBL_ST1, idx) + 0x16, src_st1[0x16:0x18], f"{mlab}: st1+0x16 -> 0xe011 value")
        emit("S", tbl_ram(*TBL_ST1, idx) + 0x1A, src_st1[0x1A:0x1C], f"{mlab}: st1+0x1a -> 0xe011 value")
        emit("S", tbl_ram(*TBL_ST1, idx) + 0x1E, src_st1[0x1E:0x20], f"{mlab}: st1+0x1e -> 0xe011 value")
        # 10. lc: +0x8 (2 bytes), +0xc (2 bytes)
        emit("S", tbl_ram(*TBL_LC, idx) + 0x8, src_lc[0x8:0xA], f"{mlab}: lc+0x8 -> 0xe011 value")
        emit("S", tbl_ram(*TBL_LC, idx) + 0xC, src_lc[0xC:0xE], f"{mlab}: lc+0xc -> 0xe011 value")
        # 11. rl: +4 (8 bytes: 4 x u16)
        emit("S", tbl_ram(*TBL_RL, idx) + 4, struct.pack("<4H", *rl_t),
             f"{mlab}: rl+4 -> {rl_t}")

    # Sort patches by RAM address and verify non-overlap
    patches.sort(key=lambda p: int(p["addr"], 16))
    spans = [(int(p["addr"], 16), len(p["old"]) // 2) for p in patches]
    assert all(a + la <= b for (a, la), (b, _) in zip(spans, spans[1:])), "overlapping sites!"
    assert len(patches) == 78, f"expected 78 sites, got {len(patches)}"

    # ARM32 Unicorn verification on patched cpapp-b.bin
    patched_recs = run_all_calc(bytes(cp), hz_flag=0)
    changed_indices = [i for i in range(NMODES) if patched_recs[i] != stock_recs[i]]
    assert changed_indices == [10, 11, 12, 13], f"unexpected modes changed: {changed_indices}"

    # Apply aspect-ratio bytes (+6, +7) in the 4 target stored records (16/19 for 3840x2560, 27/32 for 4224x2816)
    ratio_bytes = bytes(cfg["ratio_tuple"])
    final_recs = [bytearray(x) for x in patched_recs]
    for idx, *_ in ALL_MODE_TARGETS:
        assert final_recs[idx][6:8] == b"\x01\x01", f"idx={idx}: {final_recs[idx][6:8]}"
        final_recs[idx][6:8] = ratio_bytes
    patched_recs = [bytes(x) for x in final_recs]

    # Verify 0x8c0 (idx 12) stored record matches v5 reference bit-for-bit!
    v5_design = bytes.fromhex(ref_v5["stored_record"]["design"])
    assert patched_recs[12] == v5_design, f"{name}: 0x8c0 design mismatch vs {cfg['ref_v5']}"

    # Verify 0x820 (idx 10) and 0x2820 (idx 11) timings + height=2832
    tim_check = {}
    rec_offs_set: set[int] = set()
    rec_diffs = []
    for idx, mid, tim_t, tim_b_t, _ in ALL_MODE_TARGETS:
        r = patched_recs[idx]
        s = stock_recs[idx]
        # Stored record timings: +0x24/+0x28/+0x2c? Wait let's verify offsets +0x24..+0x34 against tim_t!
        hmax, vmax, pe_word = struct.unpack_from("<III", r, 0x24)
        hmax2, vmax2, pe2_word = struct.unpack_from("<III", r, 0x30)
        assert (hmax, vmax) == (tim_t[0], tim_t[1]), f"{mid:#x} tim={(hmax, vmax)} != {tim_t[:2]}"
        assert (hmax2, vmax2) == (tim_t[0], tim_t[1]), f"{mid:#x} tim2={(hmax2, vmax2)} != {tim_t[:2]}"
        assert pe_word == (1 | (tim_t[2] << 8) | (tim_t[3] << 16))
        h_out = struct.unpack_from("<H", r, 0x62)[0]
        w_out = struct.unpack_from("<H", r, 0x50)[0]
        assert h_out == 2832 and w_out == 4240, f"{mid:#x} out {w_out}x{h_out} != 4240x2832"
        tim_check[hex(mid)] = {"hmax": hmax, "vmax": vmax, "pe_word": hex(pe_word), "out_wh": [w_out, h_out]}
        diffs = [k for k in range(REC_SIZE) if r[k] != s[k]]
        rec_offs_set.update(diffs)
        rec_diffs.append((idx, mid, s, r))

    rec_offs = sorted(rec_offs_set)
    # Build stored_records list in target order (0x8c0, 0x28c0, 0x820, 0x2820)
    stored_records = []
    for idx, mid, s, r in rec_diffs:
        stored_records.append({
            "mode_id": hex(mid),
            "mode_index": idx,
            "stock": s.hex(),
            "design": r.hex(),
            "rec_stock_hex": bytes(s[k] for k in rec_offs).hex(),
            "rec_new_hex": bytes(r[k] for k in rec_offs).hex(),
        })

    doc = {
        "design": name,
        "title": cfg["title"],
        "status": "OFFLINE-EMULATED ONLY — not yet tested on physical A7S III hardware",
        "build": "a7s3_501",
        "camera": "ILCE-7SM3 (A7S III) 5.01",
        "generated_by": "windows/tools/modding/s3/build_sensor30_s3.py",
        "replaces": cfg["ref_v5"],
        "mode_id": "0x8c0, 0x28c0, 0x820, 0x2820",
        "modes": [hex(m[1]) for m in ALL_MODE_TARGETS],
        "out_raster": cfg["out_raster"],
        "aspect_ratio": cfg["aspect_ratio"],
        "artifact": "cpapp-b.bin (coprocessor partition nflasha8)",
        "artifact_sha256": hashlib.sha256(cp_stock).hexdigest(),
        "summary": {
            "sites": len(patches),
            "bytes": sum(len(p["old"]) // 2 for p in patches),
            "modes": len(ALL_MODE_TARGETS),
            "rec_variants": 1,
            "rec_bytes": len(rec_offs),
        },
        "timings_emulated": tim_check,
        "patches": patches,
        "rec_offs": rec_offs,
        "stored_records": stored_records,
    }
    return doc, bytes(cp)


def emit_header(doc: dict, out_path: Path) -> None:
    patches = doc["patches"]
    rec_offs = doc["rec_offs"]
    recs = doc["stored_records"]
    sha16 = doc["artifact_sha256"][:16]
    tot_bytes = doc["summary"]["bytes"]

    lines = [
        f"/* Generated by windows/tools/modding/s3/build_sensor30_s3.py from {doc['design']}.json (A7S III 5.01). Do not edit. */",
        f"/* {len(patches)} sites, {tot_bytes} bytes. Stock bytes compared with cpapp-b.bin {sha16}. Build with -DMULTI_REC (4 modes, 59.94 Hz). */",
    ]
    fmt_bytes = lambda b: ", ".join(f"0x{x:02x}" for x in b)
    for i, p in enumerate(patches):
        old_b = bytes.fromhex(p["old"])
        new_b = bytes.fromhex(p["new"])
        lines.append(f"static const u8 site{i}_old[{len(old_b)}] = {{ {fmt_bytes(old_b)} }};")
        lines.append(f"static const u8 site{i}_new[{len(new_b)}] = {{ {fmt_bytes(new_b)} }};")

    lines.append(f"static const unsigned short rec_offs[{len(rec_offs)}] = {{ {', '.join(hex(x) for x in rec_offs)} }};")
    for r_idx, rec in enumerate(recs):
        sb = bytes.fromhex(rec["rec_stock_hex"])
        nb = bytes.fromhex(rec["rec_new_hex"])
        lines.append(f"static const u8 rec_stock_{r_idx}_0[{len(sb)}] = {{ {fmt_bytes(sb)} }};")
        lines.append(f"static const u8 rec_new_{r_idx}_0[{len(nb)}] = {{ {fmt_bytes(nb)} }};")

    lines.append(f"#define N_RECS {len(recs)}")
    lines.append("#define REC_VARIANTS 1")
    lines.append('#define REC_VARIANTS_TEXT "59.94 Hz"')
    lines.append(f"static const u32 rec_modes[N_RECS] = {{ {', '.join(r['mode_id'] for r in recs)} }};")
    lines.append(f"static const char *const rec_mode_text[N_RECS] = {{ {', '.join(json.dumps(r['mode_id']) for r in recs)} }};")
    lines.append('static const char *const rec_variant_name[REC_VARIANTS] = { "59.94 Hz (NTSC)" };')
    lines.append(
        "static const u8 *const rec_stock[N_RECS][REC_VARIANTS] = { "
        + ", ".join(f"{{ rec_stock_{i}_0 }}" for i in range(len(recs)))
        + " };"
    )
    lines.append(
        "static const u8 *const rec_new[N_RECS][REC_VARIANTS] = { "
        + ", ".join(f"{{ rec_new_{i}_0 }}" for i in range(len(recs)))
        + " };"
    )
    lines.append(f"#define REC_BYTES {len(rec_offs)}")
    lines.append(f'#define SITES_TEXT "{len(patches)}"')
    lines.append(f'#define ALL_TEXT "{len(patches) + len(recs)}"')
    lines.append("#define MODE_ID 0x8c0U")
    lines.append('#define MODE_TEXT "0x8c0"')
    lines.append("/* offs: null for a site whose `length` bytes all change; else the offsets, inside `length` bytes, of the noffs bytes that change. */")
    lines.append("struct cp_site { u64 address; u32 length; const u8 *stock; const u8 *changed; const unsigned short *offs; u32 noffs; };")
    lines.append("static const struct cp_site cp_sites[] = {")
    for i, p in enumerate(patches):
        ln = len(p["old"]) // 2
        lines.append(f"    {{ {p['addr']}, {ln}, site{i}_old, site{i}_new, 0, 0 }},")
    lines.append("};")
    out_path.write_text("\n".join(lines) + "\n", encoding="utf8")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cpapp", help="Path to A7S III 5.01 cpapp-b.bin")
    args = ap.parse_args()

    cp_path = find_cpapp(args.cpapp)
    cp_stock = cp_path.read_bytes()

    # Check stock emulation against s3_reference.json
    s3_ref = json.loads((HELPER_S3 / "s3_reference.json").read_text(encoding="utf8"))
    ref_recs = [bytes.fromhex(s3_ref["emulated_stock_records"][m]) for m in s3_ref["mode_ids"]]
    stock_recs = run_all_calc(cp_stock, hz_flag=0)
    assert stock_recs == ref_recs, "stock Thumb-2 calc mismatch against s3_reference.json!"

    for name, cfg in VARIANTS.items():
        doc, _ = build_variant(name, cfg, cp_stock, stock_recs)
        (DES / f"{name}.json").write_text(json.dumps(doc, indent=1) + "\n", encoding="utf8")
        emit_header(doc, HELPER / f"expected_sites_{name}.h")
        print(
            f"wrote {name}: {doc['summary']['sites']} sites ({doc['summary']['bytes']} B), "
            f"{doc['summary']['modes']} modes, rec_bytes={doc['summary']['rec_bytes']}"
        )


if __name__ == "__main__":
    main()
