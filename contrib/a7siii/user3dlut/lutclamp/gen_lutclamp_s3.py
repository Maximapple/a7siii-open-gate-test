# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
"""Build expected_pb_lutclamp_s3_v1.h, lutclamp_s3_v1.json, and helper_s3/libJit_s3_LC{36,37,38}.so.

100% volatile RAM-only Backup_write@PLT+8 safety clamp for Sony A7S III (ILCE-7SM3) 5.01.
OFFLINE-EMULATED ONLY — not yet tested on physical hardware.

Usage:
  python gen_lutclamp_s3.py --appfw <path/to/appFw.so> [--compile]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import struct
import subprocess
import sys
from pathlib import Path

from capstone import CS_ARCH_ARM64, CS_MODE_ARM, Cs
from elftools.elf.elffile import ELFFile

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[3]
CT6 = REPO / "windows" / "tools" / "camera_tests" / "CT6_memory_read_check"
HELPER_S3 = CT6 / "helper_s3"

NAME = "lutclamp_s3_v1"
S3_SHA = "eba89299273542e9de89d64f3bd380114b2b9df67a246a6927cd7a83f2043781"
RX_END = 0x0502835F

# Backup_write@PLT + 8 (chains cleanly after bkclamp3 / camid at STUB+0..+7)
STUB = 0x016D9100
HOOK_VA = STUB + 8
STUB_PAGE = 0x059A3000
STUB_GOT = 0x059A3E60
GOT_LO12 = 0xE60
THREAD_RET = 0x035B5D54
WRAPPER = 0x035B5D90
WRAPPER_RETS = (0x02FF5080, 0x0300B908, 0x0300C400, 0x0301EB08, 0x0301EE7C)

# Non-colliding dead .rela.dyn ABS64 cave + private .bss scratch page
CAVE_START = 0x016C0000
CAVE_SIZE = 0x180
SLOT_PAGE = 0x08EB0000
SLOT_PP_WRK = 0x10
SLOT_PP_THR = 0x18
SLOT_ZERO_WRK = 0x20
SLOT_ZERO_THR = 0x28


def adr(rd: int, pc: int, to: int) -> int:
    d = to - pc
    assert -(1 << 20) <= d < (1 << 20)
    return 0x10000000 | ((d & 3) << 29) | (((d >> 2) & 0x7FFFF) << 5) | rd


def adrp(rd: int, pc: int, to_page: int) -> int:
    assert (to_page & 0xFFF) == 0
    d = (to_page - (pc & ~0xFFF)) >> 12
    assert -(1 << 20) <= d < (1 << 20)
    return 0x90000000 | ((d & 3) << 29) | (((d >> 2) & 0x7FFFF) << 5) | rd


def b(pc: int, to: int) -> int:
    d = (to - pc) // 4
    assert (to - pc) % 4 == 0 and -(1 << 25) <= d < (1 << 25)
    return 0x14000000 | (d & 0x3FFFFFF)


def bcond(pc: int, to: int, cond: int) -> int:
    d = (to - pc) // 4
    assert (to - pc) % 4 == 0 and -(1 << 18) <= d < (1 << 18)
    return 0x54000000 | ((d & 0x7FFFF) << 5) | cond


def cbz(rt: int, pc: int, to: int) -> int:
    d = (to - pc) // 4
    assert (to - pc) % 4 == 0 and -(1 << 18) <= d < (1 << 18)
    return 0xB4000000 | ((d & 0x7FFFF) << 5) | rt


def cbz_w(rt: int, pc: int, to: int) -> int:
    d = (to - pc) // 4
    assert (to - pc) % 4 == 0 and -(1 << 18) <= d < (1 << 18)
    return 0x34000000 | ((d & 0x7FFFF) << 5) | rt


def movz_w(rd: int, imm: int) -> int:
    assert 0 <= imm < 0x10000
    return 0x52800000 | (imm << 5) | rd


def movk_w16(rd: int, imm: int) -> int:
    assert 0 <= imm < 0x10000
    return 0x72A00000 | (imm << 5) | rd


def add_x(rd: int, rn: int, imm: int, sh12: int = 0) -> int:
    assert 0 <= imm < 0x1000
    return 0x91000000 | (sh12 << 22) | (imm << 10) | (rn << 5) | rd


def sub_w_imm(rd: int, rn: int, imm: int, sh12: int = 0) -> int:
    assert 0 <= imm < 0x1000
    return 0x51000000 | (sh12 << 22) | (imm << 10) | (rn << 5) | rd


def cmp_w_imm(rn: int, imm: int) -> int:
    assert 0 <= imm < 0x1000
    return 0x7100001F | (imm << 10) | (rn << 5)


def ldr_x(rt: int, rn: int, off: int = 0) -> int:
    assert off % 8 == 0 and 0 <= off < 0x8000
    return 0xF9400000 | ((off // 8) << 10) | (rn << 5) | rt


def str_x(rt: int, rn: int, off: int = 0) -> int:
    assert off % 8 == 0 and 0 <= off < 0x8000
    return 0xF9000000 | ((off // 8) << 10) | (rn << 5) | rt


CC_EQ, CC_NE, CC_HI, CC_LS = 0, 1, 8, 9


def island_lutclamp(base: int) -> list[int]:
    """Assemble Backup_write@PLT + 8 clamp island using x14..x17 + NZCV only."""
    w: list[int] = []
    fix: dict[int, tuple[str, int | None, int | None, bool]] = {}
    lab: dict[str, int] = {}
    pc = lambda: base + 4 * len(w)

    def br(name: str, cond: int | None = None, rt: int | None = None, is_w: bool = False) -> None:
        fix[len(w)] = (name, cond, rt, is_w)
        w.append(0)

    # 1. NULL payload guard
    br("END", rt=2)

    # 2. Check upper 16 bits of BKID w1 == 0x02CF
    w.append(0x53107C00 | (1 << 5) | 14)       # lsr w14, w1, #16
    w.append(movz_w(15, 0x02CF))               # movz w15, #0x02cf
    w.append(0x6B0F01DF)                       # cmp w14, w15
    br("END", CC_NE)

    # w14 = w1 & 0xFFFF
    w.append(0x53003C00 | (1 << 5) | 14)       # uxth w14, w1

    # Picture Profile: 0x0053, 0x0054 (> 11 -> 0)
    w.append(sub_w_imm(15, 14, 0x053))         # sub w15, w14, #0x53
    w.append(cmp_w_imm(15, 1))                 # cmp w15, #1
    br("CHK_1000", CC_HI)
    w.append(0x3940004E)                       # ldrb w14, [x2]
    w.append(cmp_w_imm(14, 11))                # cmp w14, #11
    br("END", CC_LS)
    w.append(movz_w(16, SLOT_PP_WRK))
    br("CHK_CALLER")

    # Shift w14 by -0x1000 so all LUT/Log/PPLUT BKIDs fit sub/cmp imm12
    lab["CHK_1000"] = len(w)
    w.append(sub_w_imm(14, 14, 1, sh12=1))     # sub w14, w14, #1, lsl #12

    ranges = (
        (0x020, 0x005),  # 0x02CF1020..0x02CF1025 (LogShooting, ColorGamut, EmbedLut)
        (0x030, 0x001),  # 0x02CF1030..0x02CF1031 (SelectLUT)
        (0x090, 0x007),  # 0x02CF1090..0x02CF1097 (PPLUT1..4 links)
        (0x0FB, 0x001),  # 0x02CF10FB..0x02CF10FC (BaseSensitivity)
        (0x90F, 0x003),  # 0x02CF190F..0x02CF1912 (ApplyLut, ColorGamut2)
    )
    for off_lo, span in ranges:
        w.append(sub_w_imm(15, 14, off_lo))
        w.append(cmp_w_imm(15, span))
        br("MATCH_ZERO", CC_LS)

    # DisplayLUT (0x02CF1033 -> 0x033 after -0x1000)
    w.append(cmp_w_imm(14, 0x033))
    br("END", CC_NE)

    lab["MATCH_ZERO"] = len(w)
    w.append(0x3940004E)                       # ldrb w14, [x2]
    br("END", rt=14, is_w=True)                # cbz w14, END (0 passes through)
    w.append(movz_w(16, SLOT_ZERO_WRK))

    # 3. Verify return address (x30 - lib_base) matches THREAD_RET or one of 5 WRAPPER_RETS
    lab["CHK_CALLER"] = len(w)
    link = pc()
    w.append(adr(15, link, link))
    w.append(movz_w(14, link & 0xFFFF))
    w.append(movk_w16(14, link >> 16))
    w.append(0xCB0E01EF)                       # sub x15, x15, x14 -> appFw.so lo
    w.append(0xCB0F03CE)                       # sub x14, x30, x15 -> return offset

    for ret_va in WRAPPER_RETS:
        w.append(movz_w(15, ret_va & 0xFFFF))
        w.append(movk_w16(15, ret_va >> 16))
        w.append(0xEB0F01DF)                   # cmp x14, x15
        br("DO_CLAMP", CC_EQ)

    w.append(movz_w(15, THREAD_RET & 0xFFFF))
    w.append(movk_w16(15, THREAD_RET >> 16))
    w.append(0xEB0F01DF)
    br("END", CC_NE)
    w.append(add_x(16, 16, 8))                 # THREAD_RET slot = WRK + 8

    # 4. Copy *x2 preserving upper 7 bytes, zero low byte, redirect x2 -> private .bss slot
    lab["DO_CLAMP"] = len(w)
    w.append(adrp(15, pc(), SLOT_PAGE))
    w.append(0x8B1001F0)                       # add x16, x15, x16
    w.append(ldr_x(14, 2, 0))                  # ldr x14, [x2]
    w.append(0xD348FC00 | (14 << 5) | 14)      # lsr x14, x14, #8
    w.append(0xD378DC00 | (14 << 5) | 14)      # lsl x14, x14, #8
    w.append(str_x(14, 16, 0))                 # str x14, [x16]
    w.append(0xAA1003E2)                       # mov x2, x16

    # 5. Replay full Backup_write@PLT prologue (STUB+0..STUB+8) and jump to STUB+12 (br x17)
    lab["END"] = len(w)
    w.append(adrp(16, pc(), STUB_PAGE))
    w.append(ldr_x(17, 16, GOT_LO12))
    w.append(add_x(16, 16, GOT_LO12))
    w.append(b(pc(), STUB + 12))

    for k, (name, cond, rt, is_w) in fix.items():
        to = base + 4 * lab[name]
        if rt is not None:
            w[k] = cbz_w(rt, base + 4 * k, to) if is_w else cbz(rt, base + 4 * k, to)
        elif cond is None:
            w[k] = b(base + 4 * k, to)
        else:
            w[k] = bcond(base + 4 * k, to, cond)

    assert len(w) * 4 <= CAVE_SIZE, f"{len(w) * 4} > {CAVE_SIZE}"
    return w


def build_sites(raw: bytes) -> tuple[list[dict], bytes]:
    assert hashlib.sha256(raw).hexdigest() == S3_SHA
    elf = ELFFile(__import__("io").BytesIO(raw))
    rela = elf.get_section_by_name(".rela.dyn")
    assert rela["sh_addr"] == rela["sh_offset"]

    # Check dead .rela.dyn ABS64 entries in CAVE_START..CAVE_START+CAVE_SIZE
    for va in range(CAVE_START, CAVE_START + CAVE_SIZE, 24):
        r_type = struct.unpack_from("<Q", raw, va + 8)[0] & 0xFFFFFFFF
        assert r_type == 257, f"unexpected reloc type at {va:#x}: {r_type}"

    md = Cs(CS_ARCH_ARM64, CS_MODE_ARM)
    stub_dis = [(i.mnemonic, i.op_str) for i in md.disasm(raw[STUB:STUB + 16], STUB)]
    assert stub_dis == [
        ("adrp", f"x16, #{STUB_PAGE:#x}"),
        ("ldr", f"x17, [x16, #{GOT_LO12:#x}]"),
        ("add", f"x16, x16, #{GOT_LO12:#x}"),
        ("br", "x17"),
    ], stub_dis
    for ret_va in (THREAD_RET,) + WRAPPER_RETS:
        bl_ins = list(md.disasm(raw[ret_va - 4:ret_va], ret_va - 4))[0]
        exp = STUB if ret_va == THREAD_RET else WRAPPER
        assert bl_ins.mnemonic == "bl" and bl_ins.op_str == f"#{exp:#x}", (hex(ret_va), bl_ins)

    words = island_lutclamp(CAVE_START)
    island = struct.pack(f"<{len(words)}I", *words)
    n_bytes = len(island)

    sites: list[dict] = []
    sites.append({
        "seg": 0, "off": hex(STUB), "len": 8, "kind": "guard",
        "stock": raw[STUB:STUB + 8].hex(), "changed": raw[STUB:STUB + 8].hex(),
        "note": "Backup_write@PLT +0..+8 (adrp + ldr)",
    })
    sites.append({
        "seg": 0, "off": hex(STUB + 12), "len": 4, "kind": "guard",
        "stock": raw[STUB + 12:STUB + 16].hex(), "changed": raw[STUB + 12:STUB + 16].hex(),
        "note": "Backup_write@PLT +12 (br x17)",
    })
    sites.append({
        "seg": 0, "off": hex(CAVE_START - 16), "len": 16, "kind": "guard",
        "stock": raw[CAVE_START - 16:CAVE_START].hex(),
        "changed": raw[CAVE_START - 16:CAVE_START].hex(),
        "note": "guard before lutclamp cave",
    })
    sites.append({
        "seg": 0, "off": hex(CAVE_START + CAVE_SIZE), "len": 16, "kind": "guard",
        "stock": raw[CAVE_START + CAVE_SIZE:CAVE_START + CAVE_SIZE + 16].hex(),
        "changed": raw[CAVE_START + CAVE_SIZE:CAVE_START + CAVE_SIZE + 16].hex(),
        "note": "guard after lutclamp cave",
    })

    for off in range(0, n_bytes, 16):
        chunk = island[off:off + 16]
        va = CAVE_START + off
        old = raw[va:va + len(chunk)]
        sites.append({
            "seg": 0, "off": hex(va), "len": len(chunk), "kind": "site",
            "stock": old.hex(), "changed": chunk.hex(),
            "note": f"lutclamp island +{off:#x}",
        })

    hook_word = struct.pack("<I", b(HOOK_VA, CAVE_START))
    sites.append({
        "seg": 0, "off": hex(HOOK_VA), "len": 4, "kind": "site",
        "stock": raw[HOOK_VA:HOOK_VA + 4].hex(), "changed": hook_word.hex(),
        "note": "hook Backup_write@PLT + 8 (add x16) -> lutclamp cave",
    })
    return sites, island


def write_outputs(sites: list[dict]) -> None:
    def c_bytes(hx: str) -> str:
        bs = bytes.fromhex(hx) + bytes(16 - len(hx) // 2)
        return ", ".join(f"0x{b:02x}" for b in bs)

    lines = [
        f"/* Auto-generated by gen_lutclamp_s3.py for {NAME} (A7S III 5.01). */",
        f'#define PB_DESIGN "{NAME}"',
        '#define PB_LIB    "appFw.so"',
        f"#define PB_RX_END {RX_END:#010x}u",
        f"#define PB_N_S0   {len(sites)}u",
        "static const struct pb_site pb_s0[PB_N_S0] = {",
    ]
    for s in sites:
        k = 1 if s["kind"] == "site" else 0
        lines.append(
            f"    {{ {s['off']}u, {s['len']}u, {k}u, "
            f"{{ {c_bytes(s['stock'])} }}, {{ {c_bytes(s['changed'])} }} }}, /* {s['note']} */"
        )
    lines.append("};")
    (HERE / f"expected_pb_{NAME}.h").write_text("\n".join(lines) + "\n", encoding="ascii")

    design = {
        "name": NAME,
        "camera": "ILCE-7SM3",
        "firmware": "5.01",
        "status": "OFFLINE-EMULATED ONLY — not yet tested on physical hardware",
        "library": "appFw.so",
        "library_sha256": S3_SHA,
        "cave": {"start": hex(CAVE_START), "size": CAVE_SIZE},
        "bss_slots": [hex(SLOT_PAGE + o) for o in (SLOT_PP_WRK, SLOT_PP_THR, SLOT_ZERO_WRK, SLOT_ZERO_THR)],
        "hook_va": hex(HOOK_VA),
        "sites": sites,
    }
    (HERE / f"{NAME}.json").write_text(json.dumps(design, indent=1) + "\n", encoding="utf8")


def compile_libs() -> None:
    base_flags = [
        sys.executable, "-m", "ziglang", "cc", "-target", "aarch64-linux-gnu",
        "-std=gnu11", "-Oz", "-Wall", "-Wextra", "-Werror", "-fPIC", "-shared",
        "-nostdlib", "-ffreestanding", "-fno-stack-protector", "-fno-builtin",
        "-fno-asynchronous-unwind-tables", "-fno-unwind-tables",
        "-Wl,-soname,libJit.so", "-Wl,--no-undefined", "-Wl,-z,now",
        "-g0", "-s", "-Wl,-z,max-page-size=4096",
    ]
    for lvl, step in ((36, "LC36"), (37, "LC37"), (38, "LC38")):
        out_so = HELPER_S3 / f"libJit_s3_{step}.so"
        subprocess.run(
            base_flags + [
                f"-DLEVEL={lvl}",
                f'-DPB_H="expected_pb_{NAME}.h"',
                "-I", str(HERE),
                str(HERE / "a7siii_lutclamp.c"),
                "-o", str(out_so),
            ],
            check=True,
        )
        sz = out_so.stat().st_size
        assert sz <= 65520, f"{out_so.name} too large: {sz}"
        sha = hashlib.sha256(out_so.read_bytes()).hexdigest()
        print(f"{step} {sha} {sz:6d} {out_so.name}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--appfw", type=Path, default=None)
    ap.add_argument("--compile", action="store_true")
    args = ap.parse_args()
    appfw = args.appfw or (Path(os.environ["S3_APPFW_SO"]) if os.environ.get("S3_APPFW_SO") else None)
    if not appfw or not appfw.is_file():
        raise SystemExit("Pass --appfw <path/to/appFw.so> or set S3_APPFW_SO")
    raw = appfw.read_bytes()
    sites, island = build_sites(raw)
    write_outputs(sites)
    print(f"lutclamp_s3: {len(island)} B island, {len(sites)} seg0 entries")
    if args.compile:
        compile_libs()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
