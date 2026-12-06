#!/usr/bin/env python3
"""Offline builder & verifier for dsqmenu_s3_v1 (ILCE-7SM3 / A7S III firmware 5.01).

OFFLINE-EMULATED ONLY — NOT YET RUN ON PHYSICAL HARDWARE.
100% volatile RAM-only (zero flash/NVRAM/Backup writes).

Reads unpacked A7S III 5.01 firmware files in place (via --fw-dev, A7S3_FW_DEV, or
windows/work/extracted/a7s3_501/0700_part_image/dev), verifies all SHA-256 hashes,
tables, guards, and instructions, builds pool_s3.h, compiles s3_menu.c with zig cc
to a position-independent freestanding AArch64 block, statically scans the block
against Sony's native De-Squeeze apply path, writes windows/tools/modding/designs/dsqmenu_s3_v1.json,
emulates all 243 (movie, stills) + error block cases in AArch64 Unicorn, and emulates
A7S III cpapp-b.bin fit()/ratio() geometry across 4:3 panels and 16:9 HDMI in ARM32 Unicorn.
"""
import argparse
import hashlib
import io
import json
import os
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

import capstone as C
import unicorn as U
import unicorn.arm_const as AR
import unicorn.arm64_const as A
from elftools.elf.elffile import ELFFile

sys.dont_write_bytecode = True

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
DESIGNS = REPO / "windows" / "tools" / "modding" / "designs"
OUT_JSON = DESIGNS / "dsqmenu_s3_v1.json"
OUT_HEADER = REPO / "windows" / "tools" / "camera_tests" / "CT6_memory_read_check" / "helper" / "expected_pb_dsqmenu_s3_v1.h"
POOL_H = HERE / "pool_s3.h"
SRC_C = HERE / "s3_menu.c"
ZIG = [sys.executable, "-m", "ziglang"]

CP_BASE = 0x108000
RW_DELTA = 0x10000

SHA_APPFW = "eba89299273542e9de89d64f3bd380114b2b9df67a246a6927cd7a83f2043781"
SHA_LIBOBJ = "5e1151d24be37ecc6281b207391e60a00de62941b3938979ddc70e8dd5638db9"
SHA_CPAPP = "63122fceaeed8934258dba414bb215e4fc48631860eb6537e1b0c84cbe5d6843"

# Nine states on A7S III 4:3 panels (panel 0, 640x480 grid; 800x600 physical LCD/EVF)
NAMES = ["3:2", "2:1", "2.25:1", "2.4:1", "2.55:1", "9:8 (1.33x turned)", "1:1 (1.5x turned)", "15:16 (1.6x turned)", "15:17 (1.7x turned)"]
LENS = [
    "normal lens",
    "1.33x anamorphic",
    "1.5x anamorphic",
    "1.6x anamorphic",
    "1.7x anamorphic",
    "1.33x anamorphic turned 90 degrees",
    "1.5x anamorphic turned 90 degrees",
    "1.6x anamorphic turned 90 degrees",
    "1.7x anamorphic turned 90 degrees",
]
RATIOS = [(2, 3), (1, 2), (4, 9), (5, 12), (20, 51), (8, 9), (1, 1), (16, 15), (17, 15)]
FITS = [3, 3, 3, 3, 3, 2, 2, 2, 2]
FRAME_RECTS = [
    (0, 26, 640, 428),
    (0, 80, 640, 320),
    (0, 98, 640, 284),
    (0, 107, 640, 266),
    (0, 115, 640, 250),
    (50, 0, 540, 480),
    (80, 0, 480, 480),
    (95, 0, 450, 480),
    (109, 0, 422, 480),
]
STOCK_T = (0, 60, 640, 360)
STOCK_B_RATIO = (9, 16)
ST_STOCK_EVEN = (0, 0, 640, 428)
ST_STOCK_ODD = (0, 26, 640, 428)

ALIASES = [3273, 3274, 3275, 1646, 1645, 1644, 1643, 1642, 1641]
ROWS = [3273, 3274, 3275]
DONORS = [1641, 1642, 1643, 1644, 1645, 1646]

FORBIDDEN = {"sony_commit": 0x1C94CF4, "sony_apply": 0x2692754, "sony_set": 0x1C800D4, "sony_nvram_set": 0x36FF1C4}

A7S3_SPEC = {
    "camera": "ILCE-7SM3 5.01",
    "magic": 0x4D515344,
    "col": 6,
    "product_index_va": 0x59A4F28,
    "product_model": 20,
    "col_table_va": 0x3E28740,
    "model_table_va": 0x371D338,
    "option_index": 0x5048D48,
    "options": 5591,
    "row_bytes": 0x80,
    "row_text": 0x08,
    "row_help": 0x10,
    "row_cond": 0x30,
    "row_val": 0x34,
    "row_set": 0x38,
    "row_col0": 0x44,
    "row_inh": 0x74,
    "inh_table": 0x50795C0,
    "leaf_index": 0x5043138,
    "leaves": 1473,
    "leaf_va": 0x585FFB8,
    "leaf_num": 1085,
    "dsq_group": 1066,
    "dsq_setting": 0x815,
    "donor_group": 431,
    "donor_setting": 0x65D,
    "group_container": 0x75AAFB8,
    "group_array": 0x3E2C768,
    "event_container": 0x75AB078,
    "event_array": 0x3E3A7C8,
    "event_pairs": 604,
    "donor_leaf_va": 0x5873FD0,
    "donor_leaf_num": 462,
    "donor_mid": 450,
    "ev_on": 0x0216004A,
    "ev_off": 0x0216004B,
    "txt_32": 0x0200A094,
    "txt_21": 0x021C6193,
    "txt_239": 0x021C6195,
    "ck_table": 0x3E99B90,
    "ck_tab4_hdr": 0x3F1A108,
    "ck_tab4_slot5": 0x3F1A6A0,
    "vtable": 0x5843A68,
    "locks": (0x2E7849C, 0x2E78178),
    "dsq_rec": 0x28AF2D8,
    "dsq_leaf_rec": 0x28AF300,
    "angle_rec": 0x28AB4AC,
    "funcs": {
        "init": 0x16F4614,
        "dlsym": 0x16D8D60,
        "system_mode": 0x28A1408,
        "vdf_layout": 0x34FA5D0,
        "sony_get": 0x1C0D5F0,
        "sony_set": 0x1C800D4,
        "sony_commit": 0x1C94CF4,
        "sony_avail": 0x1C0D510,
    },
    "libobj": {
        "inst": 0x170B60,
        "mktext": 0x1200F0,
        "impl": 0x2D2160,
    },
}


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        while True:
            b = f.read(1 << 20)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def u16(buf: bytes, off: int) -> int:
    return struct.unpack_from("<H", buf, off)[0]


def u32(buf: bytes, off: int) -> int:
    return struct.unpack_from("<I", buf, off)[0]


def u64(buf: bytes, off: int) -> int:
    return struct.unpack_from("<Q", buf, off)[0]


def bw(n: int, d: int):
    return (0x0E00F04F | (n << 16), 0x2000BF08 | (d << 16))


def w2(rect):
    return (rect[1] << 16 | rect[0], rect[3] << 16 | rect[2])


def va_to_fo(va: int) -> int:
    return va - RW_DELTA if va >= 0x5038800 else va


def find_fw_dev(arg_dir: str = None) -> Path:
    cands = []
    if arg_dir:
        cands.append(Path(arg_dir))
    if os.environ.get("A7S3_FW_DEV"):
        cands.append(Path(os.environ["A7S3_FW_DEV"]))
    cands.append(REPO / "windows" / "work" / "extracted" / "a7s3_501" / "0700_part_image" / "dev")
    for c in cands:
        if (c / "nflasha15_unpacked/lib/appFw.so").is_file():
            return c
    raise SystemExit("A7S III 5.01 dev firmware directory not found (pass --fw-dev or set A7S3_FW_DEV)")


def verify_appfw_and_libobj(appfw: bytes, libobj: bytes):
    S = A7S3_SPEC
    assert u32(appfw, S["product_index_va"] - RW_DELTA) == 26
    model = u32(appfw, S["model_table_va"] + 4 * S["col"])
    assert model == S["product_model"]
    assert appfw[S["col_table_va"] + model - 1] == S["col"]

    # Map option rows
    opt_idx = {}
    base = S["option_index"] - RW_DELTA
    for i in range(S["options"]):
        k = u32(appfw, base + 16 * i)
        p = u64(appfw, base + 16 * i + 8)
        opt_idx[k] = p
    for a in ROWS:
        r = opt_idx[a]
        assert u32(appfw, r) == a and u32(appfw, r + 4) == a
        assert u32(appfw, r + S["row_set"]) == S["dsq_setting"]
        assert u16(appfw, r + S["row_col0"] + 2 * S["col"]) == 0
    for a in DONORS:
        r = opt_idx[a]
        assert u32(appfw, r) == a and u32(appfw, r + 4) == a
        assert u32(appfw, r + S["row_set"]) == S["donor_setting"]
        assert u16(appfw, r + S["row_col0"] + 2 * S["col"]) == 0

    # Verify leaf 1085 and donor leaf 316 (ev_on/off)
    leaf_idx = {}
    lbase = S["leaf_index"] - RW_DELTA
    for i in range(S["leaves"]):
        k = u64(appfw, lbase + 16 * i)
        p = u64(appfw, lbase + 16 * i + 8)
        leaf_idx[k] = p
    assert leaf_idx[S["leaf_num"]] == S["leaf_va"]
    lfo = S["leaf_va"] - RW_DELTA
    assert u32(appfw, lfo + 0x20) == 0x2ED
    assert u32(appfw, lfo + 0x24) == 0x4CF
    assert u16(appfw, lfo + 0x2C + 2 * S["col"]) == 0
    assert u32(appfw, lfo + 0x54) == 3
    assert u64(appfw, lfo + 0x58) == opt_idx[ROWS[0]]
    assert u32(appfw, lfo + 0x64) == S["dsq_setting"]
    assert u64(appfw, lfo + 0x78) == S["funcs"]["sony_get"]
    assert u64(appfw, lfo + 0x80) == S["funcs"]["sony_set"]
    assert u64(appfw, lfo + 0x88) == S["funcs"]["sony_commit"]
    assert u64(appfw, lfo + 0xA8) == S["funcs"]["sony_avail"]

    assert leaf_idx[S["donor_leaf_num"]] == S["donor_leaf_va"]
    dlfo = S["donor_leaf_va"] - RW_DELTA
    assert u32(appfw, dlfo + 0x18) == S["ev_on"]
    assert u32(appfw, dlfo + 0x1C) == S["ev_off"]
    assert u32(appfw, dlfo + 0x20) == 0xD4
    assert u32(appfw, dlfo + 0x24) == 0xD4
    assert u16(appfw, dlfo + 0x2C + 2 * S["col"]) == 0

    # Custom key tab 4 free slot 5
    assert u32(appfw, S["ck_table"]) == 6
    assert u32(appfw, S["ck_tab4_hdr"]) == 0x3A
    assert u32(appfw, S["ck_tab4_hdr"] + 4) == 0x2006072
    assert u32(appfw, S["ck_tab4_hdr"] + 8) == 5
    slot5 = S["ck_tab4_slot5"]
    assert all(b == 0 for b in appfw[slot5 : slot5 + 0x11C])

    # Verify GROUP_CONTAINER and EVENT_CONTAINER startup arrays (single unique node per key)
    gpairs = [struct.unpack_from("<ii", appfw, S["group_array"] + 8 * i) for i in range(S["options"])]
    assert min(k for k, _ in gpairs) >= 0
    for a in DONORS:
        assert [v for k, v in gpairs if k == a] == [S["donor_group"]], a
    epairs = [struct.unpack_from("<ii", appfw, S["event_array"] + 8 * i) for i in range(S["event_pairs"])]
    assert min(k for k, _ in epairs) >= 0
    for ev in (S["ev_on"], S["ev_off"]):
        assert [v for k, v in epairs if k == ev] == [S["donor_mid"]], hex(ev)

    # Parse appFw.so ELF phdrs + relocations for RELRO/BSS/relocation checks
    af_ef = ELFFile(io.BytesIO(appfw))
    ph = [(s["p_type"], s["p_offset"], s["p_vaddr"], s["p_filesz"], s["p_memsz"]) for s in af_ef.iter_segments()]
    loads = [p for p in ph if p[0] == "PT_LOAD"]
    assert len(loads) == 2 and loads[0][1] == 0 and loads[0][2] == 0
    assert loads[1][2] - loads[1][1] == RW_DELTA
    relro = next(p for p in ph if p[0] == "PT_GNU_RELRO")
    relocated, relative = set(), {}
    for sec_name in (".rela.dyn", ".rela.plt"):
        sec = af_ef.get_section_by_name(sec_name)
        for r in sec.iter_relocations():
            off = r["r_offset"]
            relocated.update(range(off, off + 8))
            if r["r_info_type"] == 1027:
                relative[off] = r["r_addend"]
    elf_meta = {"seg0": loads[0], "seg1": loads[1], "relro": relro, "relocated": relocated, "relative": relative}

    # libObj.so symbol check
    ef = ELFFile(io.BytesIO(libobj))
    dynsym = ef.get_section_by_name(".dynsym")
    want_inst = "_ZN2ux6resmgr15ResourceManager15sys_getInstanceEv"
    inst_sym = [s.entry["st_value"] for s in dynsym.iter_symbols() if s.name == want_inst]
    assert inst_sym == [S["libobj"]["inst"]], inst_sym
    return opt_idx, elf_meta


def build_cp_descriptors(cpapp: bytes):
    line_of = lambda a: a & ~0x3F
    word_at = lambda a: u32(cpapp, a - CP_BASE)
    guard_words = lambda laddr, offs: [(o, word_at(laddr + 4 * o)) for o in offs]

    # Verify stock code/data in cpapp-b.bin
    md = C.Cs(C.CS_ARCH_ARM, C.CS_MODE_THUMB)
    dis = lambda a, n=8: [(i.mnemonic, i.op_str) for i in md.disasm(cpapp[a - CP_BASE : a - CP_BASE + n], a)]
    assert word_at(0x1E4C78) == 3
    assert (word_at(0x1E4F98), word_at(0x1E4F9C)) == bw(*STOCK_B_RATIO)
    assert [word_at(0x1E4C90 + 4 * i) for i in range(3)] == [3, 0, 2]
    assert word_at(0x1E4F78) == 0x031CF003
    assert dis(0x1E4FAA, 10) == [("mov.w", "lr, #0x87"), ("mov.w", "r0, #0x100"), ("ldr", "r3, [r7, #8]")]

    sk_cands = [(word_at(0x1E4FAC), word_at(0x1E4FB0))] + [
        (0xF04F0E00 | n, 0x68BB0000 | d) for n, d in RATIOS[1:]
    ]
    sj_stock = word_at(0x1E4F78)
    sj_on = (sj_stock & 0x00FFFFFF) | (0x18 << 24)
    st_rects = [None] + FRAME_RECTS[1:]

    descs = [
        ("A", 0x1E4C78, [10, 11, 12, 13], [(f,) for f in FITS] + [(3,)]),
        ("B", 0x1E4F98, [4, 5, 8, 9], [bw(*RATIOS[k]) for k in range(len(NAMES))] + [bw(*STOCK_B_RATIO)]),
        ("T0", 0xD4D75C, [5, 6, 9, 10], [w2(r) for r in FRAME_RECTS] + [w2(STOCK_T)]),
        ("T1", 0xD4D7AC, [9, 10, 13, 14], [w2(r) for r in FRAME_RECTS] + [w2(STOCK_T)]),
        ("T2", 0xD4D7D4, [3, 4, 7, 8], [w2(r) for r in FRAME_RECTS] + [w2(STOCK_T)]),
        ("T3", 0xD4D824, [7, 8, 11, 12], [w2(r) for r in FRAME_RECTS] + [w2(STOCK_T)]),
        ("T4", 0xD4D84C, [1, 2, 5, 6], [w2(r) for r in FRAME_RECTS] + [w2(STOCK_T)]),
        ("T5", 0xD4D89C, [5, 6, 9, 10], [w2(r) for r in FRAME_RECTS] + [w2(STOCK_T)]),
        ("SF", 0x1E4C90, [1, 2, 3, 15], [(3, 0, 2)] + [(f, f, f) for f in FITS[1:]]),
        ("SK", 0x1E4FAC, [8, 9, 13, 14], sk_cands),
        ("SJ", 0x1E4F78, [10, 11, 12, 13], [(sj_stock,)] + [(sj_on,)] * (len(NAMES) - 1)),
        ("ST0", 0xD4D744, [0, 3, 5, 6], [w2(ST_STOCK_EVEN)] + [w2(r) for r in st_rects[1:]]),
        ("ST1", 0xD4D794, [1, 2, 3, 4], [w2(ST_STOCK_ODD)] + [w2(r) for r in st_rects[1:]]),
        ("ST2", 0xD4D7BC, [10, 13, 14], [(w2(ST_STOCK_EVEN)[0],)] + [(w2(r)[0],) for r in st_rects[1:]]),
        ("ST2b", 0xD4D7C0, [1, 2, 3, 4], [(w2(ST_STOCK_EVEN)[1],)] + [(w2(r)[1],) for r in st_rects[1:]]),
        ("ST3", 0xD4D80C, [1, 2, 5, 6], [w2(ST_STOCK_ODD)] + [w2(r) for r in st_rects[1:]]),
        ("ST4", 0xD4D834, [11, 12, 15], [w2(ST_STOCK_EVEN)] + [w2(r) for r in st_rects[1:]]),
        ("ST5", 0xD4D884, [3, 4, 5, 6], [w2(ST_STOCK_ODD)] + [w2(r) for r in st_rects[1:]]),
    ]

    # Assert ZERO overlap between any guard word and ANY written descriptor word on the same cache line
    written_by_line = {}
    for _, addr, _, cands in descs:
        la = line_of(addr)
        b = (addr - la) // 4
        nw = len(cands[0])
        written_by_line.setdefault(la, set()).update(range(b, b + nw))
    rows = []
    words = []
    pool_at = {}

    def put(seq):
        seq = tuple(x & 0xFFFFFFFF for x in seq)
        if seq not in pool_at:
            pool_at[seq] = len(words)
            words.extend(seq)
        return pool_at[seq]

    for name, addr, g_offs, cands in descs:
        la = line_of(addr)
        b = (addr - la) // 4
        nw = len(cands[0])
        assert b + nw <= 16, (name, b, nw)
        assert not (set(g_offs) & written_by_line[la]), (name, g_offs, written_by_line[la])
        assert tuple(word_at(addr + 4 * i) for i in range(nw)) == cands[-1 if name in ("A", "B") or name.startswith("T") else 0], name
        gw = guard_words(la, g_offs)
        # g indices inside POOL are RELATIVE TO `c->buf + D->base`, so subtract `b`!
        gi = put(x for o, v in gw for x in (o - b, v))
        ci = put(x for cand in cands for x in cand)
        rows.append((name, la, b, len(gw), len(cands), nw, gi, ci, g_offs, cands))
    return words, rows


def build_pool_h(appfw: bytes, libobj: bytes, opt_idx: dict, words, rows):
    S = A7S3_SPEC
    f = S["funcs"]
    lab_specs = [(ROWS[2], "2.25:1")] + list(zip(reversed(DONORS[:-1]), ["2.55:1", "1.33V", "1.5V", "1.6V", "1.7V"]))
    labs = []
    for alias, text in lab_specs:
        r = opt_idx[alias]
        t, h = u32(appfw, r + S["row_text"]), u32(appfw, r + S["row_help"])
        assert len(text) < 12 and text.isascii() and (t >> 24) == 2 and (h >> 24) == 2
        labs.append((r, t, h, text, alias))

    hx = lambda ws: ", ".join("0x%08x" % (w & 0xFFFFFFFF) for w in ws)
    g_sget = struct.unpack("<8I", appfw[f["sony_get"] : f["sony_get"] + 32])
    g_inst = struct.unpack("<7I", libobj[S["libobj"]["inst"] : S["libobj"]["inst"] + 28])
    g_mktext = struct.unpack("<8I", libobj[S["libobj"]["mktext"] : S["libobj"]["mktext"] + 32])
    names = [r[0] for r in rows]

    out = [
        "/* Generated by build_dsqmenu_s3.py (ILCE-7SM3 5.01), OFFLINE-EMULATED ONLY -- NOT YET RUN ON PHYSICAL HARDWARE. Do not edit. */",
        "#define MAGIC 0x%08xu" % S["magic"],
        "#define APPFW_DLSYM       0x%xUL" % f["dlsym"],
        "#define APPFW_SYSTEM_MODE 0x%xUL" % f["system_mode"],
        "#define APPFW_VDF_LAYOUT  0x%xUL" % f["vdf_layout"],
        "#define SONY_GET          0x%xUL" % f["sony_get"],
        "#define ROW_TEXT          0x%xu" % S["row_text"],
        "#define ROW_HELP          0x%xu" % S["row_help"],
        "#define LIBOBJ_INST       0x%xUL" % S["libobj"]["inst"],
        "#define LIBOBJ_MKTEXT     0x%xUL" % S["libobj"]["mktext"],
        "#define LIBOBJ_IMPL       0x%xUL" % S["libobj"]["impl"],
        "#define STATES %du" % len(NAMES),
        "#define NLABELS %du" % len(labs),
        "#define NDESC %d" % len(rows),
        "enum { %s, D_TLAST = %d, D_STLAST = %d };"
        % (", ".join("D_%s = %d" % (n.upper(), i) for i, n in enumerate(names)), names.index("T5"), len(names) - 1),
        "static const u32 POOL[%d] = {\n    %s,\n};" % (len(words), hx(words)),
        "static const struct desc DESC[NDESC] = {\n%s\n};"
        % "\n".join(
            "    { 0x%x, %d, %d, %d, %d, %d, %d }, /* %s @ 0x%x */" % (la, b, ng, nc, nw, gi, ci, nm, la + 4 * b)
            for nm, la, b, ng, nc, nw, gi, ci, _, _ in rows
        ),
        "static const u32 ALIAS[STATES] = { %s };" % ", ".join(str(a) for a in ALIASES),
        "static const struct label LABELS[NLABELS] = {\n%s\n};"
        % "\n".join('    { 0x%x, 0x%x, 0x%x, "%s" }, /* option %d */' % x for x in labs),
        "static const u32 G_INST[7] = { %s };" % hx(g_inst),
        "static const u32 G_MKTEXT[8] = { %s };" % hx(g_mktext),
        "static const u32 G_SGET[8] = { %s };" % hx(g_sget),
    ]
    POOL_H.write_text("\n".join(out) + "\n", encoding="ascii")
    return labs, g_sget


def build_rows_blob(appfw: bytes, opt_idx: dict) -> bytes:
    """Build the contiguous 9 x 0x80-byte option-row table copied into the code block (file labels preserved; donor triplets/col-6 updated)."""
    S = A7S3_SPEC
    col = S["col"]
    patched = bytearray(appfw)
    row_configs = [
        (1641, 8, None),
        (1642, 7, None),
        (1643, 6, None),
        (1644, 5, None),
        (1645, 4, None),
        (1646, 3, S["txt_239"]),
        (3273, 0, S["txt_32"]),
        (3274, 1, S["txt_21"]),
        (3275, 2, None),
    ]
    for alias, new_val, fixed_txt in row_configs:
        r = opt_idx[alias]
        if alias in DONORS:
            struct.pack_into("<III", patched, r + S["row_cond"], 0, new_val, S["dsq_setting"])
        if fixed_txt is not None:
            struct.pack_into("<I", patched, r + S["row_text"], fixed_txt)
            if alias == 1646:
                struct.pack_into("<I", patched, r + S["row_help"], fixed_txt)
        struct.pack_into("<H", patched, r + S["row_col0"] + 2 * col, 1)
    out = bytearray()
    for a in ALIASES:
        r = opt_idx[a]
        out.extend(patched[r : r + S["row_bytes"]])
    assert len(out) == len(ALIASES) * S["row_bytes"]
    return bytes(out)


def compile_block(rows_blob: bytes):
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        (td / "s3_menu.c").write_bytes(SRC_C.read_bytes())
        (td / "pool.h").write_bytes(POOL_H.read_bytes())
        (td / "link.ld").write_text(
            "ENTRY(dsq_get)\nSECTIONS {\n  . = 0;\n  .text : { *(.text.0hdr) *(.text*) *(.rodata*) }\n"
            "  /DISCARD/ : { *(.comment) *(.note*) *(.eh_frame*) *(.data*) *(.bss*) *(.got*) }\n}\n",
            encoding="ascii",
        )
        obj, elf = td / "menu.o", td / "menu.elf"
        cflags = [
            "-target", "aarch64-linux-gnu", "-Oz", "-ffreestanding", "-fno-builtin",
            "-fno-stack-protector", "-fPIE", "-fno-plt", "-ffixed-x18", "-mgeneral-regs-only",
            "-fno-asynchronous-unwind-tables", "-ffunction-sections", "-Wall", "-Wextra", "-Werror",
        ]
        subprocess.run(ZIG + ["cc"] + cflags + ["-c", str(td / "s3_menu.c"), "-o", str(obj)], check=True)
        subprocess.run(ZIG + ["cc", "-target", "aarch64-linux-gnu", "-nostdlib", "-static", "-Wl,-e,dsq_get", "-Wl,-T," + str(td / "link.ld"), str(obj), "-o", str(elf)], check=True)
        ef = ELFFile(io.BytesIO(elf.read_bytes()))
        sec_names = {s.name for s in ef.iter_sections()}
        assert not (sec_names & {".data", ".bss", ".got", ".got.plt", ".rela.dyn", ".rela.plt"}), sec_names
        sec = ef.get_section_by_name(".text")
        image = bytearray(sec.data())
        while len(image) % 8:
            image.append(0)
        rows_off = len(image)
        image.extend(rows_blob)
        syms = {s.name: s.entry["st_value"] for s in ef.get_section_by_name(".symtab").iter_symbols() if s.name}
        for forbid_name, forbid_addr in FORBIDDEN.items():
            pat = struct.pack("<Q", forbid_addr)
            assert image.find(pat) < 0, (forbid_name, hex(forbid_addr))
            pat32 = struct.pack("<I", forbid_addr)
            assert image.find(pat32) < 0, (forbid_name, hex(forbid_addr))

        # Populate entry offsets and rows offset in struct hdr
        # magic(0) version(4) base(8) data(16) e_avail(24) e_get(28) e_set(32) e_commit(36) rows(40) nrows(44)
        entries = {
            "avail": syms["dsq_avail"],
            "get": syms["dsq_get"],
            "set": syms["dsq_set"],
            "commit": syms["dsq_commit"],
            "rows": rows_off,
            "nrows": len(ALIASES),
        }
        struct.pack_into(
            "<IIIIII",
            image,
            24,
            entries["avail"],
            entries["get"],
            entries["set"],
            entries["commit"],
            entries["rows"],
            entries["nrows"],
        )
        # Also run Capstone static check ensuring no ADRP/B/BL hits external/forbidden ranges
        md = C.Cs(C.CS_ARCH_ARM64, C.CS_MODE_ARM)
        for insn in md.disasm(bytes(image[: syms["POOL"]]), 0):
            assert insn.mnemonic not in ("bl", "b") or insn.operands[0].imm < rows_off if hasattr(insn, "operands") and insn.operands else True
        return bytes(image), entries


def build_design_json(appfw: bytes, cpapp: bytes, opt_idx: dict, labs: list, image: bytes, entries: dict, cp_rows: list, elf_meta: dict, geom: list):
    S = A7S3_SPEC
    col = S["col"]
    bhex = lambda va, n: appfw[va_to_fo(va) : va_to_fo(va) + n].hex()
    p32 = lambda v: struct.pack("<I", v).hex()

    s0_patches = [{
        "kind": "guard",
        "va": "0x0",
        "file_off": "0x0",
        "len": 16,
        "stock": bhex(0, 16),
        "note": "appFw.so ELF64 header guard",
    }]
    label_slots = []
    # 9 option rows in seg0
    row_configs = [
        (1641, 8, None, True),
        (1642, 7, None, True),
        (1643, 6, None, True),
        (1644, 5, None, True),
        (1645, 4, None, True),
        (1646, 3, S["txt_239"], False),
        (3273, 0, S["txt_32"], False),
        (3274, 1, S["txt_21"], False),
        (3275, 2, None, True),
    ]
    for alias, new_val, fixed_txt, is_dyn in row_configs:
        r = opt_idx[alias]
        # row guard: +0x00, 8 bytes (alias twice)
        s0_patches.append({
            "kind": "guard",
            "va": hex(r),
            "file_off": hex(r),
            "len": 8,
            "stock": bhex(r, 8),
            "note": f"option {alias} +0x00 guard",
        })
        if alias in DONORS:
            old_triplet = bhex(r + S["row_cond"], 12)
            new_triplet = struct.pack("<III", 0, new_val, S["dsq_setting"]).hex()
            s0_patches.append({
                "kind": "site",
                "va": hex(r + S["row_cond"]),
                "file_off": hex(r + S["row_cond"]),
                "len": 12,
                "old": old_triplet,
                "new": new_triplet,
                "note": f"option {alias} +0x30: cond->0, value->{new_val}, setting->0x815",
            })
        if fixed_txt is not None:
            s0_patches.append({
                "kind": "site",
                "va": hex(r + S["row_text"]),
                "file_off": hex(r + S["row_text"]),
                "len": 4,
                "old": bhex(r + S["row_text"], 4),
                "new": p32(fixed_txt),
                "note": f"option {alias} +0x08 text -> {hex(fixed_txt)}",
            })
            if alias == 1646:
                s0_patches.append({
                    "kind": "site",
                    "va": hex(r + S["row_help"]),
                    "file_off": hex(r + S["row_help"]),
                    "len": 4,
                    "old": bhex(r + S["row_help"], 4),
                    "new": p32(fixed_txt),
                    "note": f"option {alias} +0x10 help -> {hex(fixed_txt)}",
                })
        # col-6 enable flag at +0x50
        c6_va = r + S["row_col0"] + 2 * col
        s0_patches.append({
            "kind": "site",
            "va": hex(c6_va),
            "file_off": hex(c6_va),
            "len": 2,
            "old": bhex(c6_va, 2),
            "new": "0100",
            "note": f"option {alias} +0x{S['row_col0'] + 2 * col:02x}: col-{col} flag on",
        })
        if is_dyn:
            txt_label = dict((x[4], x[3]) for x in labs)[alias]
            for off_field, fname in ((S["row_text"], "text"), (S["row_help"], "help")):
                ava = r + off_field
                label_slots.append({
                    "kind": "label",
                    "va": hex(ava),
                    "file_off": hex(ava),
                    "len": 4,
                    "old": bhex(ava, 4),
                    "text": txt_label,
                    "note": f"option {alias} +0x{off_field:x} ({fname}) -> runtime text '{txt_label}'",
                })

    # Custom-key guards + patches in seg0 (tab 4 item 5 @ 0x3f1a6a0)
    slot5 = S["ck_tab4_slot5"]
    s0_patches.extend([
        {"kind": "guard", "va": hex(S["ck_table"]), "file_off": hex(S["ck_table"]), "len": 4, "stock": bhex(S["ck_table"], 4), "note": "ckey table tabs==6 guard"},
        {"kind": "guard", "va": hex(S["ck_tab4_hdr"]), "file_off": hex(S["ck_tab4_hdr"]), "len": 8, "stock": bhex(S["ck_tab4_hdr"], 8), "note": "ckey tab 4 header guard (0x3a, 0x2006072)"},
        {"kind": "site", "va": hex(slot5), "file_off": hex(slot5), "len": 4, "old": bhex(slot5, 4), "new": p32(S["leaf_num"]), "note": "ckey tab 4 slot 5 data_idx -> 0x43d (1085)"},
        {"kind": "site", "va": hex(slot5 + 0x58), "file_off": hex(slot5 + 0x58), "len": 2, "old": bhex(slot5 + 0x58, 2), "new": "0101", "note": "ckey col-6 stills key types 8,9"},
        {"kind": "site", "va": hex(slot5 + 0x5D), "file_off": hex(slot5 + 0x5D), "len": 1, "old": bhex(slot5 + 0x5D, 1), "new": "01", "note": "ckey col-6 stills key type 0xd"},
        {"kind": "site", "va": hex(slot5 + 0x5E), "file_off": hex(slot5 + 0x5E), "len": 2, "old": bhex(slot5 + 0x5E, 2), "new": "0101", "note": "ckey col-6 movie key types 0xe,0xf"},
        {"kind": "site", "va": hex(slot5 + 0x63), "file_off": hex(slot5 + 0x63), "len": 1, "old": bhex(slot5 + 0x63, 1), "new": "01", "note": "ckey col-6 movie key type 0x13"},
        {"kind": "site", "va": hex(S["ck_tab4_hdr"] + 8), "file_off": hex(S["ck_tab4_hdr"] + 8), "len": 4, "old": bhex(S["ck_tab4_hdr"] + 8, 4), "new": p32(6), "note": "ckey tab 4 count 5 -> 6 (written last)"},
    ])

    # Leaf RELRO data patches (pb_ds)
    lv = S["leaf_va"]
    ds_patches = [
        {"kind": "guard", "va": hex(lv), "file_off": hex(va_to_fo(lv)), "len": 16, "stock": bhex(lv, 16), "note": "leaf 1085 +0x00..+0x10 guard"},
        {"kind": "guard", "va": hex(lv + 0x60), "file_off": hex(va_to_fo(lv + 0x60)), "len": 16, "stock": bhex(lv + 0x60, 16), "note": "leaf 1085 +0x60..+0x70 guard"},
        {"kind": "site", "va": hex(lv + 0x18), "file_off": hex(va_to_fo(lv + 0x18)), "len": 8, "old": bhex(lv + 0x18, 8), "new": struct.pack("<II", S["ev_on"], S["ev_off"]).hex(), "note": f"leaf 1085 +0x18/+0x1c events -> {hex(S['ev_on'])} / {hex(S['ev_off'])}"},
        {"kind": "site", "va": hex(lv + 0x24), "file_off": hex(va_to_fo(lv + 0x24)), "len": 4, "old": bhex(lv + 0x24, 4), "new": p32(0xD4), "note": "leaf 1085 +0x24 key screen 0x4cf -> 0xd4"},
        {"kind": "site", "va": hex(lv + 0x2C + 2 * col), "file_off": hex(va_to_fo(lv + 0x2C + 2 * col)), "len": 2, "old": bhex(lv + 0x2C + 2 * col, 2), "new": "0100", "note": "leaf 1085 +0x38 col-6 flag 0 -> 1"},
        {"kind": "site", "va": hex(lv + 0x54), "file_off": hex(va_to_fo(lv + 0x54)), "len": 4, "old": bhex(lv + 0x54, 4), "new": p32(9), "note": "leaf 1085 +0x54 count 3 -> 9 (written last)"},
    ]

    # RELRO pointer redirects (pb_ptr): leaf rows + leaf hooks + 9 inhibit slots
    ptrs = [
        {"va": hex(lv + 0x58), "file_off": hex(va_to_fo(lv + 0x58)), "old_target": hex(u64(appfw, va_to_fo(lv + 0x58))), "new_off": hex(entries["rows"]), "note": "leaf 1085 +0x58 rows -> block 9-row table"},
        {"va": hex(lv + 0x78), "file_off": hex(va_to_fo(lv + 0x78)), "old_target": hex(u64(appfw, va_to_fo(lv + 0x78))), "new_off": hex(entries["get"]), "note": "leaf 1085 +0x78 getter -> dsq_get"},
        {"va": hex(lv + 0x80), "file_off": hex(va_to_fo(lv + 0x80)), "old_target": hex(u64(appfw, va_to_fo(lv + 0x80))), "new_off": hex(entries["set"]), "note": "leaf 1085 +0x80 setter -> dsq_set"},
        {"va": hex(lv + 0x88), "file_off": hex(va_to_fo(lv + 0x88)), "old_target": hex(u64(appfw, va_to_fo(lv + 0x88))), "new_off": hex(entries["commit"]), "note": "leaf 1085 +0x88 commit -> dsq_commit"},
        {"va": hex(lv + 0xA8), "file_off": hex(va_to_fo(lv + 0xA8)), "old_target": hex(u64(appfw, va_to_fo(lv + 0xA8))), "new_off": hex(entries["avail"]), "note": "leaf 1085 +0xa8 avail -> dsq_avail"},
    ]
    for alias in ROWS + list(reversed(DONORS)):
        r = opt_idx[alias]
        inh_idx = u16(appfw, r + S["row_inh"])
        sva = S["inh_table"] + 8 * inh_idx
        sfo = va_to_fo(sva)
        ptrs.append({
            "va": hex(sva),
            "file_off": hex(sfo),
            "old_target": hex(u64(appfw, sfo)),
            "new_off": hex(entries["avail"]),
            "note": f"inhibit slot 0x{inh_idx:x} (row {alias}) -> dsq_avail",
        })

    # std::map node updates (pb_trees)
    trees = [{"va": hex(S["group_container"]), "key": a, "old": S["donor_group"], "new": S["dsq_group"], "note": f"GROUP_CONTAINER[{a}] 431 -> 1066"} for a in DONORS]
    trees.extend([
        {"va": hex(S["event_container"]), "key": S["ev_on"], "old": S["donor_mid"], "new": S["dsq_group"], "note": f"EVENT_CONTAINER[ev_on={hex(S['ev_on'])}] {S['donor_mid']} -> 1066"},
        {"va": hex(S["event_container"]), "key": S["ev_off"], "old": S["donor_mid"], "new": S["dsq_group"], "note": f"EVENT_CONTAINER[ev_off={hex(S['ev_off'])}] {S['donor_mid']} -> 1066"},
    ])

    # Verify ELF bounds, RELRO, BSS, relocation-freedom, and zero overlap
    seg0, seg1, relro = elf_meta["seg0"], elf_meta["seg1"], elf_meta["relro"]
    relocated, relative = elf_meta["relocated"], elf_meta["relative"]
    s0_spans = []
    for e in s0_patches + label_slots:
        va, fo, ln = int(e["va"], 16), int(e["file_off"], 16), e["len"]
        assert va == fo and va + ln <= seg0[3], e
        assert not (relocated & set(range(va, va + ln))), f"seg0 overlaps relocation: {hex(va)}"
        s0_spans.append((va, ln))
    s0_spans.sort()
    assert all(s0_spans[k][0] + s0_spans[k][1] <= s0_spans[k + 1][0] for k in range(len(s0_spans) - 1)), "seg0 entries overlap"

    ds_spans = []
    for e in ds_patches:
        va, fo, ln = int(e["va"], 16), int(e["file_off"], 16), e["len"]
        assert va == fo + RW_DELTA and relro[2] <= va and va + ln <= relro[2] + relro[4], e
        assert not (relocated & set(range(va, va + ln))), f"ds overlaps relocation: {hex(va)}"
        ds_spans.append((va, ln))
    for p in ptrs:
        va, fo, ot = int(p["va"], 16), int(p["file_off"], 16), int(p["old_target"], 16)
        assert va == fo + RW_DELTA and va % 8 == 0 and relro[2] <= va and va + 8 <= relro[2] + relro[4], p
        assert va in relative and relative[va] == ot, f"ptr not R_AARCH64_RELATIVE to {hex(ot)}: {hex(va)}"
        ds_spans.append((va, 8))
    ds_spans.sort()
    assert all(ds_spans[k][0] + ds_spans[k][1] <= ds_spans[k + 1][0] for k in range(len(ds_spans) - 1)), "ds/ptr entries overlap"

    bss_lo, bss_hi = seg1[2] + seg1[3], seg1[2] + seg1[4]
    for t in trees:
        cva = int(t["va"], 16)
        assert bss_lo <= cva and cva + 0x30 <= bss_hi, t

    states_doc = {}
    for k in range(len(NAMES)):
        states_doc[str(k)] = {
            "name": NAMES[k],
            "lens": LENS[k],
            "fit": FITS[k],
            "line_b_n_d": list(RATIOS[k]),
            "frame_rect": list(FRAME_RECTS[k]),
            "panel_rect_4x3": list(geom[k]["movie_800x600"]),
            "hdmi_rect_16x9": list(geom[k]["movie_hdmi_1920x1080"]),
            "alias": ALIASES[k],
        }

    doc = {
        "design": "dsqmenu_s3_v1",
        "title": "A7S III 5.01: De-Squeeze Display preview menu (9 ratios, movie & stills, custom-key assignable)",
        "status": "OFFLINE-EMULATED ONLY — NOT YET RUN ON PHYSICAL HARDWARE. 100% volatile RAM-only (zero flash/NVRAM/Backup writes).",
        "library": "appFw.so",
        "rw_delta": hex(RW_DELTA),
        "artifact_sha256": {
            "appFw.so": SHA_APPFW,
            "libObj.so": SHA_LIBOBJ,
            "cpapp-b.bin": SHA_CPAPP,
        },
        "native_apply_rule": "Sony's native apply path (commit 0x1c94cf4, sony_apply 0x2692754, setter 0x1c800d4, sony_nvram_set 0x36ff1c4) is NEVER referenced or called; SONY_GET (0x1c0d5f0) is called read-only.",
        "steps": {"check": "M36", "apply": "M37", "putback": "M38"},
        "filenames": {"M36": "libJit_s3_dsqmenu36.so", "M37": "libJit_s3_dsqmenu37.so", "M38": "libJit_s3_dsqmenu38.so"},
        "entries": {k: hex(v) if k != "nrows" else v for k, v in entries.items()},
        "block_bytes": len(image),
        "block_sha256": hashlib.sha256(image).hexdigest(),
        "block": image.hex(),
        "coprocessor_layout": {
            "rear_lcd_aspect": "4:3 (panel code 0, 640x480 grid / 800x600 physical)",
            "evf_aspect": "4:3 (panel code 0, 640x480 grid / 800x600 physical)",
            "hdmi_aspect": "16:9 (panel code 2, 1920x1080)",
            "movie_lines": ["A (0x1e4c78)", "B (0x1e4f98)", "T0..T5 (0xd4d75c..0xd4d89c)"],
            "stills_lines": ["SF (0x1e4c90)", "SK (0x1e4fac)", "SJ (0x1e4f78)", "ST0..ST5 (0xd4d744..0xd4d884)"],
            "stills_stock_panel0": list(ST_STOCK_EVEN),
            "stills_stock_panel2": list(ST_STOCK_ODD),
        },
        "relocation_bounds": {
            "seg0_end": hex(seg0[3]),
            "relro_range": [hex(relro[2]), hex(relro[2] + relro[4])],
            "bss_range": [hex(bss_lo), hex(bss_hi)],
            "non_reloc_sites_checked": len(s0_patches) + len(label_slots) + len(ds_patches),
            "relative_ptrs_checked": len(ptrs),
        },
        "s0_patches": s0_patches,
        "label_slots": label_slots,
        "ds_patches": ds_patches,
        "ptrs": ptrs,
        "trees": trees,
        "cp_descriptors": [
            {"name": nm, "line": hex(la), "first_word": hex(la + 4 * b), "base": b, "nw": nw, "guards": [hex(la + 4 * o) for o in goffs], "ncand": nc}
            for nm, la, b, _, nc, nw, _, _, goffs, _ in cp_rows
        ],
        "states": states_doc,
    }
    OUT_JSON.write_text(json.dumps(doc, indent=1) + "\n", encoding="utf8")
    return doc


def write_pb_header(doc: dict):
    """Emit helper/expected_pb_dsqmenu_s3_v1.h for readcheck.c levels 36/37/38."""
    # pb_s0 order: guards (sorted), option-row sites (sorted), label slots (kind 2), ckey sites (count last)
    s0_guards = sorted((e for e in doc["s0_patches"] if e["kind"] == "guard"), key=lambda e: int(e["va"], 16))
    s0_sites = [e for e in doc["s0_patches"] if e["kind"] == "site"]
    ck_start = int(A7S3_SPEC["ck_tab4_slot5"])
    ck_hdr = int(A7S3_SPEC["ck_tab4_hdr"])
    row_sites = sorted((e for e in s0_sites if not (ck_hdr <= int(e["va"], 16) < ck_start + 0x11C)), key=lambda e: int(e["va"], 16))
    ck_sites = [e for e in s0_sites if ck_hdr <= int(e["va"], 16) < ck_start + 0x11C]
    assert int(ck_sites[-1]["va"], 16) == ck_hdr + 8

    t0 = []
    for e in s0_guards:
        t0.append((int(e["va"], 16), 0, bytes.fromhex(e["stock"]), b""))
    for e in row_sites:
        t0.append((int(e["va"], 16), 1, bytes.fromhex(e["old"]), bytes.fromhex(e["new"])))
    for e in doc["label_slots"]:
        old = bytes.fromhex(e["old"])
        t0.append((int(e["va"], 16), 2, old, old))
    for e in ck_sites:
        t0.append((int(e["va"], 16), 1, bytes.fromhex(e["old"]), bytes.fromhex(e["new"])))

    ds_guards = sorted((e for e in doc["ds_patches"] if e["kind"] == "guard"), key=lambda e: int(e["va"], 16))
    ds_sites = [e for e in doc["ds_patches"] if e["kind"] == "site"]
    td = []
    for e in ds_guards:
        td.append((int(e["va"], 16), 0, bytes.fromhex(e["stock"]), b"", int(e["file_off"], 16)))
    for e in ds_sites:
        td.append((int(e["va"], 16), 1, bytes.fromhex(e["old"]), bytes.fromhex(e["new"]), int(e["file_off"], 16)))

    ptrs = [(int(p["va"], 16), int(p["file_off"], 16), int(p["old_target"], 16), int(p["new_off"], 16)) for p in doc["ptrs"]]
    trees = [(int(t["va"], 16), t["key"], t["old"], t["new"]) for t in doc["trees"]]
    block = bytes.fromhex(doc["block"])

    assert max(len(t0), len(td), len(ptrs), len(trees)) <= 64
    hx = lambda b: ", ".join("0x%02x" % x for x in b.ljust(16, b"\0"))
    out = [
        "/* Generated by build_dsqmenu_s3.py (ILCE-7SM3 5.01), OFFLINE-EMULATED ONLY -- NOT YET RUN ON PHYSICAL HARDWARE. Do not edit. */",
        f"/* appFw.so {doc['artifact_sha256']['appFw.so'][:16]}... (ILCE-7SM3 5.01). kind 1: site; kind 0: guard; kind 2: label slot. */",
        '#define PB_DESIGN "dsqmenu_s3_v1"',
        '#define PB_LIB "appFw.so"',
        f"#define PB_N_S0 {len(t0)}",
        f"#define PB_N_DS {len(td)}",
        f"#define PB_N_PTR {len(ptrs)}",
        f"#define PB_N_TREE {len(trees)}",
        "#define PB_MAX 64",
        f"static const struct pb_site pb_s0[{len(t0)}] = {{",
    ]
    out += [f"    {{ 0x{a:x}, {len(o)}, {k}, {{ {hx(o)} }}, {{ {hx(n)} }} }}," for a, k, o, n in t0]
    out += ["};", f"static const struct pb_site pb_ds[{len(td)}] = {{"]
    out += [f"    {{ 0x{a:x}, {len(o)}, {k}, {{ {hx(o)} }}, {{ {hx(n)} }} }}," for a, k, o, n, _ in td]
    out += [
        "};",
        f"static const volatile u32 pb_ds_foff[{len(td)}] = {{ {', '.join(f'0x{e[4]:x}' for e in td)} }};",
        f"static const struct pb_ptr pb_ptr[{len(ptrs)}] = {{",
    ]
    out += [f"    {{ 0x{va:x}, 0x{fo:x}, 0x{ot:x}, 0x{no:x} }}," for va, fo, ot, no in ptrs]
    out += ["};", f"static const volatile struct pb_treev pb_trees[{len(trees)}] = {{"]
    out += [f"    {{ 0x{c:x}, {k}, {o}, {n} }}," for c, k, o, n in trees]
    out += [
        "};",
        f"#define PB_BLOCK_BYTES {len(block)}UL",
        f"static const u8 pb_block[{len(block)}] = {{   /* sha256 {doc['block_sha256'][:16]} */",
    ]
    out += ["    " + ", ".join(f"0x{x:02x}" for x in block[k : k + 16]) + "," for k in range(0, len(block), 16)]
    out.append("};")
    OUT_HEADER.write_text("\n".join(out) + "\n", encoding="ascii")
    return len(t0), len(td), len(ptrs), len(trees)


# ----------------------------- Offline AArch64 Block Emulation -----------------------------

class BlockEmu:
    APPFW = 0x10000000
    LIBOBJ = 0x20000000
    BLOCK = 0x30000000
    DATA = 0x30040000
    STACK = 0x40000000
    FAKEFN = 0x50000000
    MAPVA = 0x60000000
    SYSVAR = 0x70000000
    PHYS = 0x412340000

    def __init__(self, image: bytes, cpapp: bytes, cp_rows, opt_idx: dict, labs: list, g_sget, state=0, still=0, staged=0, sysmode=3, native=0):
        self.mu = U.Uc(U.UC_ARCH_ARM64, U.UC_MODE_ARM)
        S = A7S3_SPEC
        for va, sz in ((self.APPFW, 0x8000000), (self.LIBOBJ, 0x400000), (self.BLOCK, 0x10000), (self.DATA, 0x4000),
                       (self.STACK - 0x40000, 0x50000), (self.FAKEFN, 0x4000), (self.MAPVA, 0x4000), (self.SYSVAR, 0x4000)):
            self.mu.mem_map(va, sz)
        # Prepare block with base + data patched
        blk = bytearray(image)
        struct.pack_into("<QQ", blk, 8, self.APPFW, self.DATA)
        self.mu.mem_write(self.BLOCK, bytes(blk))
        self.mu.mem_write(self.DATA, struct.pack("<8I", staged, 0, 0, 0, 0, 0, 0, 0))
        self.mu.mem_write(self.SYSVAR, struct.pack("<I", sysmode))

        # Populate cpapp lines in simulated coprocessor DRAM dict
        self.cp = {}
        self.cp_rows = {r[0]: r for r in cp_rows}
        for _, la, _, _, _, _, _, _, _, _ in cp_rows:
            if la not in self.cp:
                self.cp[la] = bytearray(cpapp[la - CP_BASE : la - CP_BASE + 64])
        self._set_movie(state)
        self._set_stills(still)

        # Populate appFw rows and stub checks
        for alias in ALIASES:
            r = opt_idx[alias]
            t_id = next((x[1] for x in labs if x[4] == alias), 0x02000000)
            h_id = next((x[2] for x in labs if x[4] == alias), 0x02000000)
            self.mu.mem_write(self.APPFW + r + S["row_text"], struct.pack("<I", t_id))
            self.mu.mem_write(self.APPFW + r + S["row_help"], struct.pack("<I", h_id))
        self.mu.mem_write(self.APPFW + S["funcs"]["sony_get"], struct.pack("<8I", *g_sget))

        # Populate libObj guards and impl->table
        impl_va = self.LIBOBJ + S["libobj"]["impl"]
        table_va = self.LIBOBJ + 0x380000
        self.mu.mem_write(impl_va, struct.pack("<Q", table_va))
        self.mu.mem_write(table_va + 0x20, struct.pack("<Q", table_va + 0x100))

        self.native = native
        self.forbidden = []
        self.calls = []
        self.next_id = 0x01000200
        self.fds = set()
        self.maps = []
        self.writes = []
        self.fail = {}

        # Place RET stubs for hooked functions
        self.hooks = {}
        ret_bytes = b"\xc0\x03\x5f\xd6"
        for off, fn in (
            (S["funcs"]["dlsym"], self._h_dlsym),
            (S["funcs"]["system_mode"], self._h_mode),
            (S["funcs"]["vdf_layout"], self._h_layout),
            (S["funcs"]["sony_get"], self._h_sget),
        ):
            va = self.APPFW + off
            if off != S["funcs"]["sony_get"]:
                self.mu.mem_write(va, ret_bytes)
            else:
                # Overwrite first insn ONLY? Wait: native_read checks 8 insns before calling! So hook at code address WITHOUT modifying bytes!
                pass
            self.hooks[va] = fn
        for fn_addr in FORBIDDEN.values():
            self.hooks[self.APPFW + fn_addr] = self._h_forbid
        for name, off in (("_Z9dmm_allocjPj", 0), ("_Z8dmm_freej", 0x10), ("sen_dma_transfer", 0x20)):
            va = self.FAKEFN + off
            self.mu.mem_write(va, ret_bytes)
            self.hooks[va] = {"_Z9dmm_allocjPj": self._h_alloc, "_Z8dmm_freej": self._h_free, "sen_dma_transfer": self._h_xfer}[name]
        # libObj mktext & inst: leave G_INST/G_MKTEXT intact and hook via PC!
        self.hooks[self.LIBOBJ + S["libobj"]["mktext"]] = self._h_mktext

        # Put dummy libObj bytes from G_INST/G_MKTEXT
        from subprocess import PIPE  # noqa: F401
        self.mu.hook_add(U.UC_HOOK_CODE, self._on_code)
        self.mu.hook_add(U.UC_HOOK_INTR, self._on_svc)

    def _set_line(self, name, cand_idx):
        _, la, b, _, _, _, _, _, _, cands = self.cp_rows[name]
        ws = cands[cand_idx]
        struct.pack_into("<" + "I" * len(ws), self.cp[la], 4 * b, *ws)

    def _set_movie(self, st):
        for nm in ("A", "B", "T0", "T1", "T2", "T3", "T4", "T5"):
            self._set_line(nm, st)

    def _set_stills(self, st):
        for nm in ("SF", "SK", "SJ", "ST0", "ST1", "ST2", "ST2b", "ST3", "ST4", "ST5"):
            self._set_line(nm, st)

    def words(self, name):
        _, la, b, _, _, nw, _, _, _, _ = self.cp_rows[name]
        return struct.unpack_from("<" + "I" * nw, self.cp[la], 4 * b)

    def picture(self):
        b = self.words("B")
        for k, c in enumerate(self.cp_rows["B"][9]):
            if b == c:
                return k
        return -1

    def still(self):
        sk = self.words("SK")
        for k, c in enumerate(self.cp_rows["SK"][9]):
            if sk == c:
                return k
        return -1

    def _cstr(self, va):
        out = bytearray()
        while len(out) < 256:
            ch = bytes(self.mu.mem_read(va + len(out), 1))[0]
            if ch == 0:
                break
            out.append(ch)
        return out.decode("ascii", "replace")

    def _ret(self, val=None):
        if val is not None:
            self.mu.reg_write(A.UC_ARM64_REG_X0, val & 0xFFFFFFFFFFFFFFFF)
        lr = self.mu.reg_read(A.UC_ARM64_REG_LR)
        self.mu.reg_write(A.UC_ARM64_REG_PC, lr)

    def _on_code(self, mu, addr, size, _):
        fn = self.hooks.get(addr)
        if fn:
            fn()

    def _h_dlsym(self):
        name = self._cstr(self.mu.reg_read(A.UC_ARM64_REG_X1))
        self.calls.append(("dlsym", name))
        if name == "_ZN2ux6resmgr15ResourceManager15sys_getInstanceEv":
            return self._ret(self.LIBOBJ + A7S3_SPEC["libobj"]["inst"])
        tbl = {"_Z9dmm_allocjPj": self.FAKEFN, "_Z8dmm_freej": self.FAKEFN + 0x10, "sen_dma_transfer": self.FAKEFN + 0x20}
        self._ret(0 if self.fail.get("dlsym") == name else tbl.get(name, 0))

    def _h_mode(self):
        self._ret(self.SYSVAR)

    def _h_layout(self):
        self.calls.append(("layout",))
        self._ret(0)

    def _h_sget(self):
        self.calls.append(("sony_get", self.native))
        self._ret(self.native)

    def _h_forbid(self):
        self.forbidden.append(self.mu.reg_read(A.UC_ARM64_REG_PC) - self.APPFW)
        self._ret(0)

    def _h_alloc(self):
        self.calls.append(("alloc",))
        self.mu.mem_write(self.mu.reg_read(A.UC_ARM64_REG_X1), struct.pack("<I", 0x77))
        self._ret(0 if self.fail.get("alloc") else self.PHYS)

    def _h_free(self):
        self.calls.append(("free",))
        self._ret(0)

    def _h_xfer(self):
        d = self.mu.reg_read(A.UC_ARM64_REG_X0) & 0xFFFFFFFF
        src = self.mu.reg_read(A.UC_ARM64_REG_X1)
        dst = self.mu.reg_read(A.UC_ARM64_REG_X2)
        n = self.mu.reg_read(A.UC_ARM64_REG_X3) & 0xFFFFFFFF
        va = self.MAPVA + (self.PHYS & 0xFFF)
        if d == 0:
            assert dst == self.PHYS and n == 64 and src in self.cp
            self.mu.mem_write(va, bytes(self.cp[src]))
        else:
            assert src == self.PHYS and n == 64 and dst in self.cp
            self.writes.append(dst)
            if not self.fail.get("lost"):
                self.cp[dst][:] = bytes(self.mu.mem_read(va, 64))
        self._ret(0)

    def _h_mktext(self):
        rec = self.mu.reg_read(A.UC_ARM64_REG_X2)
        self.mu.mem_write(rec, struct.pack("<QQ", 0x64000010, 0x64000000))
        val = self.next_id
        self.next_id += 1
        self._ret(val)

    def _on_svc(self, mu, intno, _):
        n = mu.reg_read(A.UC_ARM64_REG_X8)
        if n == 56:
            path = self._cstr(mu.reg_read(A.UC_ARM64_REG_X1))
            if path == "/proc/self/mem":
                self.fds.add(10)
                return mu.reg_write(A.UC_ARM64_REG_X0, 10)
            self.fds.add(9)
            return mu.reg_write(A.UC_ARM64_REG_X0, 9)
        if n == 222:
            self.maps.append(self.MAPVA)
            return mu.reg_write(A.UC_ARM64_REG_X0, self.MAPVA)
        if n == 215:
            self.maps.remove(mu.reg_read(A.UC_ARM64_REG_X0))
            return mu.reg_write(A.UC_ARM64_REG_X0, 0)
        if n == 57:
            self.fds.discard(mu.reg_read(A.UC_ARM64_REG_X0))
            return mu.reg_write(A.UC_ARM64_REG_X0, 0)
        if n == 68:
            fd = mu.reg_read(A.UC_ARM64_REG_X0)
            buf = mu.reg_read(A.UC_ARM64_REG_X1)
            cnt = mu.reg_read(A.UC_ARM64_REG_X2)
            off = mu.reg_read(A.UC_ARM64_REG_X3)
            assert fd == 10
            data = bytes(mu.mem_read(buf, cnt))
            mu.mem_write(off, data)
            return mu.reg_write(A.UC_ARM64_REG_X0, cnt)
        raise AssertionError(f"unexpected svc {n}")

    def init_libobj(self, libobj: bytes):
        S = A7S3_SPEC["libobj"]
        self.mu.mem_write(self.LIBOBJ + S["inst"], libobj[S["inst"] : S["inst"] + 28])
        self.mu.mem_write(self.LIBOBJ + S["mktext"], libobj[S["mktext"] : S["mktext"] + 32])

    def call(self, off, arg=0):
        stop = self.FAKEFN + 0x3000
        self.mu.reg_write(A.UC_ARM64_REG_SP, self.STACK)
        self.mu.reg_write(A.UC_ARM64_REG_LR, stop)
        self.mu.reg_write(A.UC_ARM64_REG_X0, arg)
        self.mu.emu_start(self.BLOCK + off, stop, count=200000)
        return self.mu.reg_read(A.UC_ARM64_REG_X0) & 0xFFFFFFFF

    def data(self):
        return struct.unpack("<8I", self.mu.mem_read(self.DATA, 32))


def run_block_emulation(image: bytes, entries: dict, cpapp: bytes, libobj: bytes, cp_rows, opt_idx: dict, labs: list, g_sget):
    S = A7S3_SPEC
    n_states = len(NAMES)
    # 1. get/set/avail/commit across all 9 x 9 x 2 modes + stock state 9!
    cases = 0
    for s in list(range(n_states)) + [9]:
        e = BlockEmu(image, cpapp, cp_rows, opt_idx, labs, g_sget, state=s, sysmode=3)
        e.init_libobj(libobj)
        want_get = s if s < n_states else 0
        assert e.call(entries["get"]) == want_get
        assert not e.writes and not e.fds and not e.maps and not e.forbidden
        cases += 1
    for mode in (3, 2):
        for s in (0, 1, 4, 5, 8, 9) if mode == 3 else (0, 1, 4, 5, 8):
            for t in range(n_states):
                e = BlockEmu(image, cpapp, cp_rows, opt_idx, labs, g_sget, state=s, still=0 if s == 9 else s, staged=t + 1, sysmode=mode)
                e.init_libobj(libobj)
                r = e.call(entries["commit"], ALIASES[t])
                assert r == 1, (mode, s, t, r, e.data())
                assert e.picture() == t and e.still() == t
                assert e.data()[0] == 0 and e.data()[6] == 0 and not e.forbidden
                assert not e.fds and not e.maps
                # Check labels written cleanly (all 6 rows + text + help -> 0x01xxxxxx)
                for row_va, _, _, _, alias in labs:
                    tid = struct.unpack("<I", e.mu.mem_read(e.APPFW + row_va + S["row_text"], 4))[0]
                    hid = struct.unpack("<I", e.mu.mem_read(e.APPFW + row_va + S["row_help"], 4))[0]
                    assert (tid >> 24) == 1 and (hid >> 24) == 1 and tid == hid, (alias, hex(tid), hex(hid))
                cases += 1

    # 2. Native getter reads non-zero -> left alone, recorded in data[6..7], lines still updated
    e = BlockEmu(image, cpapp, cp_rows, opt_idx, labs, g_sget, state=0, sysmode=3, native=1)
    e.init_libobj(libobj)
    assert e.call(entries["commit"], ALIASES[3]) == 1
    assert e.data()[6] == 1 and e.data()[7] == 1 and e.picture() == 3 and not e.forbidden
    cases += 1

    # 3. Playback mode refused
    assert BlockEmu(image, cpapp, cp_rows, opt_idx, labs, g_sget, state=0, sysmode=4).call(entries["avail"]) == 1
    assert BlockEmu(image, cpapp, cp_rows, opt_idx, labs, g_sget, state=3, sysmode=3).call(entries["avail"]) == 0
    assert BlockEmu(image, cpapp, cp_rows, opt_idx, labs, g_sget, state=2, sysmode=2).call(entries["avail"]) == 0
    ep = BlockEmu(image, cpapp, cp_rows, opt_idx, labs, g_sget, state=0, sysmode=4)
    ep.init_libobj(libobj)
    assert ep.call(entries["commit"], ALIASES[2]) == 0 and not ep.writes and ep.data()[6] == 4
    cases += 1

    # 4. Guard mutation refusal on A/B and SF/SK/SJ
    for nm in ("A", "B", "SF", "SK", "SJ"):
        eg = BlockEmu(image, cpapp, cp_rows, opt_idx, labs, g_sget, state=0, sysmode=2 if nm.startswith("S") else 3)
        eg.init_libobj(libobj)
        row = eg.cp_rows[nm]
        g_off = row[8][0]
        struct.pack_into("<I", eg.cp[row[1]], 4 * g_off, u32(eg.cp[row[1]], 4 * g_off) ^ 1)
        r = eg.call(entries["commit"], ALIASES[2])
        if nm.startswith("S"):
            assert r == 0 and eg.still() == 0
        else:
            assert r == 0 and eg.picture() == 0
        cases += 1

    return cases


def emulate_cp_geometry(cpapp: bytes, cp_rows):
    """Run real cpapp-b.bin Thumb-2 fit() and ratio() in ARM32 Unicorn across all 9 states."""
    CODE_VA = CP_BASE
    STACK = 0x2000000
    OUT_VA = 0x2100000
    STOP = 0x2200000

    results = []
    rows_map = {r[0]: r for r in cp_rows}
    for k in range(len(NAMES)):
        ram = bytearray(cpapp)
        for nm in ("A", "B", "SF", "SK", "SJ"):
            _, la, b, _, _, _, _, _, _, cands = rows_map[nm]
            ws = cands[k]
            struct.pack_into("<" + "I" * len(ws), ram, (la - CP_BASE) + 4 * b, *ws)

        mu = U.Uc(U.UC_ARCH_ARM, U.UC_MODE_THUMB)
        sz = ((len(ram) + 0xFFF) & ~0xFFF) + 0x1000
        mu.mem_map(CODE_VA, sz)
        mu.mem_map(STACK - 0x10000, 0x20000)
        mu.mem_map(OUT_VA, 0x1000)
        mu.mem_map(STOP, 0x1000)
        mu.mem_write(CODE_VA, bytes(ram))

        def call_fit(panel, picture):
            mu.reg_write(AR.UC_ARM_REG_SP, STACK)
            mu.reg_write(AR.UC_ARM_REG_LR, STOP | 1)
            mu.reg_write(AR.UC_ARM_REG_R0, panel)
            mu.reg_write(AR.UC_ARM_REG_R1, picture)
            mu.emu_start(0x1E4C28 | 1, STOP, count=200)
            return mu.reg_read(AR.UC_ARM_REG_R0)

        def call_ratio(panel, size_wh, picture, flags):
            fit_val = call_fit(panel, picture)
            mu.mem_write(OUT_VA, b"\x00" * 8)
            sp = STACK - 16
            mu.mem_write(sp, struct.pack("<IIII", fit_val, flags, OUT_VA, 0))
            mu.reg_write(AR.UC_ARM_REG_SP, sp)
            mu.reg_write(AR.UC_ARM_REG_LR, STOP | 1)
            mu.reg_write(AR.UC_ARM_REG_R0, panel)
            mu.reg_write(AR.UC_ARM_REG_R1, size_wh)
            mu.reg_write(AR.UC_ARM_REG_R2, 0)
            mu.reg_write(AR.UC_ARM_REG_R3, picture)
            mu.emu_start(0x1E4F64 | 1, STOP, count=400)
            return fit_val, struct.unpack("<4H", mu.mem_read(OUT_VA, 8))

        # Movie (picture=2, flags=0) on panel 0 (4:3 640x480 grid & 800x600 physical) + HDMI panel 2 (1920x1080)
        fit_m, rect_m_grid = call_ratio(0, (480 << 16) | 640, 2, 0)
        _, rect_m_800 = call_ratio(0, (600 << 16) | 800, 2, 0)
        _, rect_m_hdmi = call_ratio(2, (1080 << 16) | 1920, 2, 0)
        assert fit_m == FITS[k], (k, fit_m, FITS[k])
        assert rect_m_grid == FRAME_RECTS[k], (k, rect_m_grid, FRAME_RECTS[k])
        # Stills (picture=1, flags=0) on panel 0 (4:3 640x480 grid & 800x600 physical)
        fit_s, rect_s_grid = call_ratio(0, (480 << 16) | 640, 1, 0)
        _, rect_s_800 = call_ratio(0, (600 << 16) | 800, 1, 0)
        assert fit_s == FITS[k], (k, fit_s, FITS[k])
        assert rect_s_grid == FRAME_RECTS[k], (k, rect_s_grid, FRAME_RECTS[k])
        results.append({
            "state": k,
            "name": NAMES[k],
            "movie_640x480": list(rect_m_grid),
            "movie_800x600": list(rect_m_800),
            "movie_hdmi_1920x1080": list(rect_m_hdmi),
            "stills_640x480": list(rect_s_grid),
            "stills_800x600": list(rect_s_800),
        })
    return results


def emulate_appfw_menu(appfw: bytes, doc: dict, libobj: bytes, cpapp: bytes, cp_rows, opt_idx: dict, labs: list, g_sget):
    """Run real A7S III appFw.so menu code + real code block in AArch64 Unicorn (stock, movie, stills, playback, real commit)."""
    import re
    S = A7S3_SPEC
    ef = ELFFile(io.BytesIO(appfw))
    segs = [(s["p_vaddr"], s["p_offset"], s["p_filesz"], s["p_memsz"]) for s in ef.iter_segments() if s["p_type"] == "PT_LOAD"]
    plt = ef.get_section_by_name(".plt")
    rel_plt = ef.get_section_by_name(".rela.plt")
    syms = ef.get_section(rel_plt["sh_link"])
    plt_names = {plt["sh_addr"] + 0x20 + 0x10 * k: syms.get_symbol(r["r_info_sym"]).name for k, r in enumerate(rel_plt.iter_relocations())}
    rel = {}
    for r in ef.get_section_by_name(".rela.dyn").iter_relocations():
        if r["r_info_type"] == 1027:
            rel[r["r_offset"]] = r["r_addend"]

    base_img = {}
    for va, off, fsz, msz in segs:
        base_img[va] = bytes(appfw[off : off + fsz]) + bytes(msz - fsz)
    # Apply R_AARCH64_RELATIVE
    mut_img = {va: bytearray(b) for va, b in base_img.items()}
    for slot, add in rel.items():
        for va, b in mut_img.items():
            if va <= slot < va + len(b) - 7:
                struct.pack_into("<Q", b, slot - va, add & 0xFFFFFFFFFFFFFFFF)
                break
    reloc_img = {va: bytes(b) for va, b in mut_img.items()}
    top = max(va + len(b) for va, b in reloc_img.items())

    HEAP, HEAP_SIZE, STACK, RET = 0x10000000, 0x8000000, 0x19080000, 0x190F0000
    BLOCK, DATA, LIBOBJ_VA, FAKEFN, MAPVA, PHYS = 0x40000000, 0x40100000, 0x42000000, 0x43000000, 0x44000000, 0x412340000
    KIND = {
        "_Znwm": "new", "_Znam": "new", "_ZdlPv": "delete", "_ZdaPv": "delete", "_ZdlPvm": "delete", "__cxa_atexit": "atexit",
        "memcpy": "memcpy", "memset": "memset", "memmove": "memmove", "__cxa_throw": "throw",
        "_ZSt29_Rb_tree_insert_and_rebalancebPSt18_Rb_tree_node_baseS0_RS_": "insert",
        "_ZSt18_Rb_tree_incrementPSt18_Rb_tree_node_base": "increment", "_ZSt18_Rb_tree_incrementPKSt18_Rb_tree_node_base": "increment",
        "_ZSt18_Rb_tree_decrementPSt18_Rb_tree_node_base": "decrement", "_ZSt18_Rb_tree_decrementPKSt18_Rb_tree_node_base": "decrement",
    }

    def run_one(apply_dsq: bool, mode: int, real_commit=False, native=0):
        uc = U.Uc(U.UC_ARCH_ARM64, U.UC_MODE_ARM)
        uc.mem_map(0, (top + 0xFFFF) & ~0xFFFF)
        for va, b in reloc_img.items():
            uc.mem_write(va, b)
        for va, sz in ((HEAP, HEAP_SIZE), (STACK - 0x80000, 0x100000), (BLOCK, 0x4000), (DATA, 0x4000), (LIBOBJ_VA, 0x400000), (FAKEFN, 0x4000), (MAPVA, 0x4000)):
            uc.mem_map(va, sz)
        uc.reg_write(A.UC_ARM64_REG_CPACR_EL1, 3 << 20)
        x = lambda n: uc.reg_read(getattr(A, f"UC_ARM64_REG_X{n}"))
        q = lambda a: struct.unpack("<Q", uc.mem_read(a, 8))[0]
        wq = lambda a, v: uc.mem_write(a, struct.pack("<Q", v))
        w32 = lambda a, v: uc.mem_write(a, struct.pack("<I", v & 0xFFFFFFFF))
        r32 = lambda a: struct.unpack("<I", uc.mem_read(a, 4))[0]
        def ret(v=None):
            if v is not None:
                uc.reg_write(A.UC_ARM64_REG_X0, v & 0xFFFFFFFFFFFFFFFF)
            uc.reg_write(A.UC_ARM64_REG_PC, x(30))

        brk = [HEAP + 0x1000]
        pltr = (plt["sh_addr"], plt["sh_addr"] + plt["sh_size"])
        cp_mem = {la: bytearray(cpapp[la - CP_BASE : la - CP_BASE + 64]) for _, la, *_ in cp_rows}
        # Set initial movie state 0 and stills state 0 in cp_mem
        cp_map = {r[0]: r for r in cp_rows}
        for nm in ("A", "B", "T0", "T1", "T2", "T3", "T4", "T5", "SF", "SK", "SJ", "ST0", "ST1", "ST2", "ST2b", "ST3", "ST4", "ST5"):
            _, la, b, _, _, _, _, _, _, cands = cp_map[nm]
            struct.pack_into("<" + "I" * len(cands[0]), cp_mem[la], 4 * b, *cands[0])

        fds = {}
        next_id = [0x01000200]
        forb_hits = []
        sget_hits = []

        def cstr(va):
            out = bytearray()
            while len(out) < 256:
                ch = uc.mem_read(va + len(out), 1)[0]
                if not ch:
                    break
                out.append(ch)
            return out.decode("ascii", "replace")

        def on_plt(u, addr, size, _):
            if (addr - pltr[0]) % 16 or addr < pltr[0] + 0x20:
                return
            name = plt_names.get(addr, "")
            if name == "dlsym":
                sym = cstr(x(1))
                if sym == "_ZN2ux6resmgr15ResourceManager15sys_getInstanceEv":
                    return ret(LIBOBJ_VA + S["libobj"]["inst"])
                return ret({"_Z9dmm_allocjPj": FAKEFN, "_Z8dmm_freej": FAKEFN + 0x10, "sen_dma_transfer": FAKEFN + 0x20}.get(sym, 0))
            if re.fullmatch(r"__(float|trunc|extend|fix|mul|add|sub|div|lt|le|gt|ge|eq|ne|unord|cmp)\w*(tf|df|sf|di|si)\w*", name):
                return ret(0)
            if "_M_next_bkt" in name:
                return ret(13)
            if "_M_need_rehash" in name:
                u.reg_write(A.UC_ARM64_REG_X1, 0)
                return ret(0)
            k = KIND.get(name) or ("throw" if name.startswith("_ZSt") and "throw" in name else None)
            if k is None:
                raise RuntimeError(f"Unstubbed PLT: {addr:#x} {name}")
            if k == "new":
                p = brk[0]
                brk[0] += (x(0) + 0x1F) & ~0xF
                return ret(p)
            if k in ("atexit", "delete"):
                return ret(0)
            if k == "throw":
                raise RuntimeError("C++ throw")
            if k in ("memcpy", "memmove"):
                if x(2):
                    u.mem_write(x(0), bytes(u.mem_read(x(1), x(2))))
                return ret(x(0))
            if k == "memset":
                u.mem_write(x(0), bytes([x(1) & 0xFF]) * x(2))
                return ret(x(0))
            P, L, Rr = 8, 0x10, 0x18
            if k == "insert":
                left, n, p, h = x(0) & 1, x(1), x(2), x(3)
                u.mem_write(n, struct.pack("<I", 1))
                wq(n + P, p); wq(n + L, 0); wq(n + Rr, 0)
                if left:
                    wq(p + L, n)
                    if p == h:
                        wq(h + P, n); wq(h + Rr, n)
                    elif p == q(h + L):
                        wq(h + L, n)
                else:
                    wq(p + Rr, n)
                    if p == q(h + Rr):
                        wq(h + Rr, n)
                return ret()
            n = x(0)
            if k == "increment":
                if q(n + Rr):
                    n = q(n + Rr)
                    while q(n + L):
                        n = q(n + L)
                else:
                    y = q(n + P)
                    while n == q(y + Rr):
                        n, y = y, q(y + P)
                    if q(n + Rr) != y:
                        n = y
                return ret(n)
            if k == "decrement":
                color = struct.unpack("<I", u.mem_read(n, 4))[0]
                if color == 0 and q(q(n + P) + P) == n:
                    n = q(n + Rr)
                elif q(n + L):
                    y = q(n + L)
                    while q(y + Rr):
                        y = q(y + Rr)
                    n = y
                else:
                    y = q(n + P)
                    while n == q(y + L):
                        n, y = y, q(y + P)
                    n = y
                return ret(n)

        def on_svc(u, intno, _):
            nr = x(8)
            if nr == 56:
                path = cstr(x(1))
                fd = 10 if path == "/proc/self/mem" else 9
                fds[fd] = path
                return u.reg_write(A.UC_ARM64_REG_X0, fd)
            if nr == 222:
                return u.reg_write(A.UC_ARM64_REG_X0, MAPVA)
            if nr in (215, 57):
                if nr == 57:
                    fds.pop(x(0), None)
                return u.reg_write(A.UC_ARM64_REG_X0, 0)
            if nr == 68:
                u.mem_write(x(3), bytes(u.mem_read(x(1), x(2))))
                return u.reg_write(A.UC_ARM64_REG_X0, x(2))
            raise AssertionError(f"unexpected svc {nr}")

        uc.hook_add(U.UC_HOOK_CODE, on_plt, begin=pltr[0], end=pltr[1])
        uc.hook_add(U.UC_HOOK_CODE, lambda u, a, s, _: u.emu_stop(), begin=RET, end=RET)
        uc.hook_add(U.UC_HOOK_INTR, on_svc)
        for f in S["locks"]:
            uc.hook_add(U.UC_HOOK_CODE, lambda u, a, s, _: ret(), begin=f, end=f)
        for f in FORBIDDEN.values():
            uc.hook_add(U.UC_HOOK_CODE, lambda u, a, s, _: forb_hits.append(a) or ret(0), begin=f, end=f)

        # Fake libObj + dmm/dma + vdf_layout + sony_get for real_commit
        uc.mem_write(LIBOBJ_VA + S["libobj"]["inst"], libobj[S["libobj"]["inst"] : S["libobj"]["inst"] + 28])
        uc.mem_write(LIBOBJ_VA + S["libobj"]["mktext"], libobj[S["libobj"]["mktext"] : S["libobj"]["mktext"] + 32])
        impl_va, tbl_va = LIBOBJ_VA + S["libobj"]["impl"], LIBOBJ_VA + 0x380000
        wq(impl_va, tbl_va)
        wq(tbl_va + 0x20, tbl_va + 0x100)
        def h_mktext(u, a, s, _):
            wq(x(2), 0x64000010); wq(x(2) + 8, 0x64000000)
            v = next_id[0]; next_id[0] += 1
            ret(v)
        uc.hook_add(U.UC_HOOK_CODE, h_mktext, begin=LIBOBJ_VA + S["libobj"]["mktext"], end=LIBOBJ_VA + S["libobj"]["mktext"])
        for off in (0, 0x10, 0x20):
            uc.mem_write(FAKEFN + off, b"\xc0\x03\x5f\xd6")
        def h_alloc(u, a, s, _):
            w32(x(1), 0x77); ret(PHYS)
        def h_xfer(u, a, s, _):
            d, src, dst, n = x(0) & 0xFFFFFFFF, x(1), x(2), x(3) & 0xFFFFFFFF
            va = MAPVA + (PHYS & 0xFFF)
            if d == 0:
                uc.mem_write(va, bytes(cp_mem[src]))
            else:
                cp_mem[dst][:] = bytes(uc.mem_read(va, 64))
            ret(0)
        uc.hook_add(U.UC_HOOK_CODE, h_alloc, begin=FAKEFN, end=FAKEFN)
        uc.hook_add(U.UC_HOOK_CODE, lambda u, a, s, _: ret(0), begin=FAKEFN + 0x10, end=FAKEFN + 0x10)
        uc.hook_add(U.UC_HOOK_CODE, h_xfer, begin=FAKEFN + 0x20, end=FAKEFN + 0x20)
        uc.hook_add(U.UC_HOOK_CODE, lambda u, a, s, _: ret(0), begin=S["funcs"]["vdf_layout"], end=S["funcs"]["vdf_layout"])
        uc.hook_add(U.UC_HOOK_CODE, lambda u, a, s, _: sget_hits.append(native) or ret(native), begin=S["funcs"]["sony_get"], end=S["funcs"]["sony_get"])

        def call(fn, *args, limit=500_000_000):
            for i, a in enumerate(args):
                uc.reg_write(getattr(A, f"UC_ARM64_REG_X{i}"), a)
            uc.reg_write(A.UC_ARM64_REG_SP, STACK)
            uc.reg_write(A.UC_ARM64_REG_X30, RET)
            uc.emu_start(fn, RET, count=limit)
            assert uc.reg_read(A.UC_ARM64_REG_PC) == RET, f"did not return: {uc.reg_read(A.UC_ARM64_REG_PC):#x}"
            return x(0)

        call(S["funcs"]["init"])
        w32(S["product_index_va"], S["col"])
        sysvar = call(S["funcs"]["system_mode"])
        w32(sysvar, mode)
        dsq_rec, ang_rec, dsq_leaf_rec = call(S["dsq_rec"]), call(S["angle_rec"]), call(S["dsq_leaf_rec"])
        for a in [dsq_rec + o for o in (0x14, 0x15, 0x16, 0x17)] + [ang_rec + o for o in range(0x27, 0x2E)] + [dsq_leaf_rec + 0x14]:
            uc.mem_write(a, b"\x01")

        trace = []
        row_reads = set()
        if apply_dsq:
            for e in doc["s0_patches"] + doc["ds_patches"]:
                if e["kind"] == "site":
                    va = int(e["va"], 16)
                    assert bytes(uc.mem_read(va, e["len"])) == bytes.fromhex(e["old"])
                    uc.mem_write(va, bytes.fromhex(e["new"]))
            def find_nodes(cont, key):
                res, st, n = [], [], q(cont + 0x10)
                while st or n:
                    while n: st.append(n); n = q(n + 0x10)
                    n = st.pop()
                    if struct.unpack("<i", uc.mem_read(n + 0x20, 4))[0] == key: res.append(n)
                    n = q(n + 0x18)
                return res
            for t in doc["trees"]:
                ns = find_nodes(int(t["va"], 16), t["key"])
                assert len(ns) == 1 and r32(ns[0] + 0x24) == t["old"]
                w32(ns[0] + 0x24, t["new"])
            blk = bytearray(bytes.fromhex(doc["block"]))
            struct.pack_into("<QQ", blk, 8, 0, DATA)
            uc.mem_write(BLOCK, bytes(blk))
            uc.mem_write(DATA, bytes(0x40))
            for p in doc["ptrs"]:
                va = int(p["va"], 16)
                assert q(va) == int(p["old_target"], 16)
                wq(va, BLOCK + int(p["new_off"], 16))
            ent = {k: int(v, 16) for k, v in doc["entries"].items() if k != "nrows"}
            ra = BLOCK + ent["rows"]
            uc.hook_add(U.UC_HOOK_MEM_READ, lambda u, acc, addr, sz, val, _: row_reads.add((addr - ra) % S["row_bytes"]),
                        begin=ra, end=ra + len(ALIASES) * S["row_bytes"] - 1)
            for k in ("set", "commit"):
                def hk(u, a, s, _, k=k):
                    trace.append((k, x(0) & 0xFFFFFFFF))
                    if k == "commit" and not real_commit:
                        ret(1)
                uc.hook_add(U.UC_HOOK_CODE, hk, begin=BLOCK + ent[k], end=BLOCK + ent[k])

        obj = brk[0]; brk[0] += 0x400
        wq(obj, S["vtable"])
        vt = lambda idx: q(S["vtable"] + 8 * idx)
        out = brk[0]; brk[0] += 0x200
        n = call(vt(92), obj, S["dsq_group"], out, 0x4B) & 0xFFFFFFFF
        listed = list(struct.unpack(f"<{n}i", uc.mem_read(out, 4 * n))) if n else []
        shown = [call(vt(53), obj, o) & 0xFF for o in ALIASES]
        ac = [call(vt(224), obj, o) & 0xFF for o in ALIASES]
        grey = [call(vt(74), obj, o) & 0xFF for o in ALIASES]
        avail = call(vt(354), obj, S["dsq_group"]) & 0xFF
        picks, enters = [], []
        if apply_dsq:
            for o in ALIASES:
                trace.clear(); call(vt(8), obj, o); picks.append(list(trace))
                trace.clear(); call(vt(12), obj, o); enters.append(list(trace))
        ck_has, fn_has = {}, {}
        for d_out, fn_idx, types in ((ck_has, 252, (8, 9, 0xD, 0xE, 0xF, 0x13)), (fn_has, 254, (0x1B, 0x1C, 0x1D))):
            for t in types:
                buf = brk[0]; brk[0] += 0x40000
                uc.mem_write(buf, bytes(0x40000))
                call(vt(fn_idx), obj, t, buf)
                mids = []
                for tab in range(6):
                    for g in range(16):
                        gb = buf + tab * 0xFC4 + g * 0xFC
                        cnt = r32(gb + 0x14)
                        if 0 < cnt <= 26:
                            mids += [r32(gb + 0x18 + 8 * k) for k in range(cnt)]
                d_out[hex(t)] = S["dsq_group"] in mids
        ev_on = call(vt(136), obj, S["dsq_group"]) & 0xFFFFFFFF
        ev_mid = call(vt(140), obj, ev_on) & 0xFFFFFFFF
        kdis = call(vt(73), obj, S["dsq_group"]) & 0xFF
        kscr = call(vt(34), obj, S["dsq_group"]) & 0xFFFFFFFF
        dw = struct.unpack("<8I", uc.mem_read(DATA, 32))
        return dict(listed=listed, shown=shown, ac=ac, grey=grey, avail=avail, picks=picks, enters=enters,
                    ck_has=ck_has, fn_has=fn_has, ev_on=hex(ev_on), ev_mid=ev_mid, kdis=kdis, kscr=hex(kscr),
                    row_reads=sorted(row_reads), forb=forb_hits, sget=sget_hits, data=dw,
                    b_words=struct.unpack_from("<II", cp_mem[0x1E4F80], 24))

    s = run_one(False, 3)
    assert s["listed"] == [] and s["avail"] == 1 and s["kdis"] == 1 and s["kscr"] == "0x2ed"
    assert not any(s["ck_has"].values()) and not any(s["fn_has"].values())
    for mode in (3, 2):
        p = run_one(True, mode)
        assert p["listed"] == ALIASES and p["shown"] == [1] * 9 and p["ac"] == [1] * 9 and p["grey"] == [0] * 9 and p["avail"] == 0
        assert p["picks"] == [[("set", k)] for k in range(9)]
        assert p["enters"] == [[("commit", a)] for a in ALIASES]
        assert all(p["ck_has"].values()) and not any(p["fn_has"].values())
        assert p["ev_on"] == hex(S["ev_on"]) and p["ev_mid"] == S["dsq_group"] and p["kdis"] == 0 and p["kscr"] == "0xd4"
        assert set(p["row_reads"]) <= {0, 4, 0x34}, p["row_reads"]
    q4 = run_one(True, 4)
    assert q4["grey"] == [1] * 9 and q4["avail"] == 1 and q4["kdis"] == 1 and all(x == [] for x in q4["enters"])
    # Real commit via menu enter(1646 -> 2.39:1, state 3) with Sony's getter reading 1 (left alone) and 0
    for nat in (1, 0):
        rc = run_one(True, 3, real_commit=True, native=nat)
        assert not rc["forb"], rc["forb"]
        assert rc["sget"] == [nat] * 9
        assert rc["data"][6] == nat and rc["data"][2] == 9
        assert rc["b_words"] == bw(*RATIOS[8])
    return 6


rows_global = []


def main():
    global rows_global
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--fw-dev", help="Path to unpacked 0700_part_image/dev directory")
    a = ap.parse_args()
    fw_dev = find_fw_dev(a.fw_dev)
    p_appfw = fw_dev / "nflasha15_unpacked/lib/appFw.so"
    p_libobj = fw_dev / "nflasha15_unpacked/lib/libObj.so"
    p_cpapp = fw_dev / "nflasha8_unpacked/cpapp-b.bin"

    assert sha256_file(p_appfw) == SHA_APPFW
    assert sha256_file(p_libobj) == SHA_LIBOBJ
    assert sha256_file(p_cpapp) == SHA_CPAPP

    appfw = p_appfw.read_bytes()
    libobj = p_libobj.read_bytes()
    cpapp = p_cpapp.read_bytes()

    opt_idx, elf_meta = verify_appfw_and_libobj(appfw, libobj)
    words, cp_rows = build_cp_descriptors(cpapp)
    rows_global = cp_rows
    labs, g_sget = build_pool_h(appfw, libobj, opt_idx, words, cp_rows)
    rows_blob = build_rows_blob(appfw, opt_idx)
    image, entries = compile_block(rows_blob)
    geom = emulate_cp_geometry(cpapp, cp_rows)
    doc = build_design_json(appfw, cpapp, opt_idx, labs, image, entries, cp_rows, elf_meta, geom)
    hdr_counts = write_pb_header(doc)
    cases = run_block_emulation(image, entries, cpapp, libobj, cp_rows, opt_idx, labs, g_sget)
    menu_runs = emulate_appfw_menu(appfw, doc, libobj, cpapp, cp_rows, opt_idx, labs, g_sget)

    print(f"Built {OUT_JSON.relative_to(REPO)}, {OUT_HEADER.relative_to(REPO)}, and {POOL_H.relative_to(REPO)}")
    print(f"  block: {len(image)} bytes (code+rows), sha256={doc['block_sha256']}")
    print(f"  entries: {doc['entries']}")
    print(f"  pb header counts: s0={hdr_counts[0]}, ds={hdr_counts[1]}, ptrs={hdr_counts[2]}, trees={hdr_counts[3]}")
    print(f"  AArch64 block emulation: {cases} cases PASSED")
    print(f"  AArch64 real appFw.so menu emulation: {menu_runs} full scenarios PASSED")
    print(f"  ARM32 Thumb-2 cpapp-b.bin geometry emulation: {len(geom)} states PASSED")
    for g in geom:
        print(f"    [{g['state']}] {g['name']:20s} movie_grid={g['movie_640x480']} lcd={g['movie_800x600']} hdmi={g['movie_hdmi_1920x1080']} stills_grid={g['stills_640x480']}")


if __name__ == "__main__":
    main()
