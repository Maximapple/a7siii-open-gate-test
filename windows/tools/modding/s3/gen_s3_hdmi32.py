"""Generate verified 4-byte-aligned A7S III (5.01) HDMI 3:2 & Cinema OSD designs (offline-emulated only).

Outputs:
  - windows/tools/modding/designs/hdmi32_s3_v1.json (m43 check, m44 apply, m45 putback)
  - windows/tools/modding/designs/hdmi32_pro_s3_v1.json (m46 check, m47 apply, m48 putback)
  - windows/tools/camera_tests/CT6_memory_read_check/helper/expected_words_hdmi32_s3_v1.h
  - windows/tools/camera_tests/CT6_memory_read_check/helper/expected_words_hdmi32_pro_s3_v1.h

Status: OFFLINE-EMULATED ONLY -- NOT YET RUN ON PHYSICAL HARDWARE.
Disjoint from lcdratio32_s3_v1 (S16) and lcdcycle_s3_v3 (C19).
A7S III cpapp-b.bin stock includes 4 ratio slots (1=1.3x, 2=1.5x, 3=1.8x, 4=2.0x), all
updated for 3:2 active area in hdmi32_s3_v1.
"""
import argparse
import hashlib
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

from capstone import Cs, CS_ARCH_ARM, CS_MODE_THUMB

CP_BASE = 0x108000
CP_SHA256 = "63122fceaeed8934258dba414bb215e4fc48631860eb6537e1b0c84cbe5d6843"
DRV_GLOBAL = 0x012A4BA8  # sensor control (0x12a4678) + 0x530: current drive mode ID (0x8c0/0x28c0 NTSC, 0x820/0x2820 PAL)
PRO_PRE_GUARD = 0x00AE2F70
PRO_CAVE_WINDOW = (0x00AE2F80, 0x00AE3180)  # strictly inside executable .text dead-zero tail (< 0xae4000 .rodata)

REPO = Path(__file__).resolve().parents[4]
DESIGNS_DIR = REPO / "windows/tools/modding/designs"
HELPER_DIR = REPO / "windows/tools/camera_tests/CT6_memory_read_check/helper"
MD = Cs(CS_ARCH_ARM, CS_MODE_THUMB)


def default_cpapp() -> Path:
    env = os.environ.get("S3_CPAPP") or os.environ.get("A7S3_CPAPP_B")
    if env:
        return Path(env)
    return REPO / "windows/work/extracted/a7s3_501/0700_part_image/dev/nflasha8_unpacked/cpapp-b.bin"


def find_zig_cc():
    r = subprocess.run([sys.executable, "-c", "import ziglang"], capture_output=True)
    if r.returncode == 0:
        return [sys.executable, "-m", "ziglang", "cc"]
    pz = Path(sys.executable).resolve().parent / "python-zig"
    if pz.is_file():
        return [str(pz), "cc"]
    for name in ("python-zig", "zig"):
        exe = shutil.which(name)
        if exe:
            return [exe, "cc"]
    raise RuntimeError("No zig / python-zig compiler found")


def hx(b: bytes) -> str:
    return ", ".join(f"0x{x:02x}" for x in b)


def disasm_list(code: bytes, addr: int):
    return [(i.address, i.bytes, i.mnemonic, i.op_str) for i in MD.disasm(code, addr)]


def assert_disasm_full(code: bytes, addr: int, expected_mnemonics=None):
    insns = disasm_list(code, addr)
    covered = sum(len(b) for _, b, _, _ in insns)
    assert covered == len(code), f"disassembly incomplete at {addr:#x}: {covered}/{len(code)}"
    if expected_mnemonics is not None:
        got = [f"{m} {o}".strip() for _, _, m, o in insns]
        assert got == expected_mnemonics, f"at {addr:#x}: got {got}, expected {expected_mnemonics}"
    return insns


def encode_thumb_b(pc_addr: int, target: int) -> bytes:
    diff = target - (pc_addr + 4)
    assert diff % 2 == 0 and -2048 <= diff <= 2046, f"b out of range: {pc_addr:#x} -> {target:#x}"
    return struct.pack("<H", 0xE000 | ((diff >> 1) & 0x7FF))


def encode_thumb_bcc(pc_addr: int, cond: int, target: int) -> bytes:
    diff = target - (pc_addr + 4)
    assert diff % 2 == 0 and -256 <= diff <= 254, f"bcc out of range: {pc_addr:#x} -> {target:#x}"
    return struct.pack("<H", 0xD000 | (cond << 8) | ((diff >> 1) & 0xFF))


def encode_thumb2_branch(pc_addr: int, target: int, link: bool) -> bytes:
    diff = target - (pc_addr + 4)
    assert diff % 2 == 0 and -(1 << 24) <= diff < (1 << 24)
    s = (diff >> 24) & 1
    i1 = (diff >> 23) & 1
    i2 = (diff >> 22) & 1
    j1 = (~(i1 ^ s)) & 1
    j2 = (~(i2 ^ s)) & 1
    imm10 = (diff >> 12) & 0x3FF
    imm11 = (diff >> 1) & 0x7FF
    return struct.pack("<HH", 0xF000 | (s << 10) | imm10, (0xD000 if link else 0x9000) | (j1 << 13) | (j2 << 11) | imm11)


def encode_thumb2_b_w(pc_addr: int, target: int) -> bytes:
    return encode_thumb2_branch(pc_addr, target, link=False)


def encode_thumb2_bl(pc_addr: int, target: int) -> bytes:
    return encode_thumb2_branch(pc_addr, target, link=True)


def check_no_straddling_32bit(code: bytes, base_addr: int):
    for addr, b, mnem, op in disasm_list(code, base_addr):
        if len(b) == 4:
            assert addr % 4 == 0, f"32-bit Thumb-2 '{mnem} {op}' at {addr:#x} crosses 4-byte boundary"


def assemble_thumb2(zig_cc, asm_src: str, base_addr: int, syms: dict) -> tuple:
    with tempfile.TemporaryDirectory() as td:
        td_p = Path(td)
        s_path = td_p / "cave.S"
        ld_path = td_p / "cave.ld"
        elf_path = td_p / "cave.elf"
        s_path.write_text(asm_src, encoding="ascii")
        ld_lines = [f"{k} = {v:#x};" for k, v in syms.items()]
        ld_lines.append(f"SECTIONS {{ . = {base_addr:#x}; .text : {{ *(.text*) }} }}")
        ld_path.write_text("\n".join(ld_lines) + "\n", encoding="ascii")
        subprocess.run(
            zig_cc
            + [
                "-target",
                "arm-linux-gnueabihf",
                "-mthumb",
                "-mcpu=cortex_a9",
                "-mfpu=vfpv3-d16",
                "-nostdlib",
                f"-Wl,-T,{ld_path}",
                "-Wl,-e,0",
                str(s_path),
                "-o",
                str(elf_path),
            ],
            check=True,
        )
        elf = elf_path.read_bytes()

    e_shoff = struct.unpack_from("<I", elf, 32)[0]
    e_shentsize, e_shnum, e_shstrndx = struct.unpack_from("<HHH", elf, 46)
    shdrs = [struct.unpack_from("<10I", elf, e_shoff + i * e_shentsize) for i in range(e_shnum)]
    shstr_off = shdrs[e_shstrndx][4]
    get_name = lambda toff, idx: elf[toff + idx : elf.find(b"\x00", toff + idx)].decode("ascii", "ignore")

    text_bytes = symtab = strtab_off = None
    for sh in shdrs:
        name = get_name(shstr_off, sh[0])
        if name == ".text":
            assert sh[3] == base_addr
            text_bytes = elf[sh[4] : sh[4] + sh[5]]
        elif sh[1] == 2:
            symtab = sh
        elif name == ".strtab":
            strtab_off = sh[4]
    assert text_bytes is not None and symtab is not None and strtab_off is not None
    sym_map = {}
    for off in range(0, symtab[5], symtab[9]):
        st_name, st_value = struct.unpack_from("<II", elf, symtab[4] + off)
        if st_name:
            sym_map[get_name(strtab_off, st_name)] = st_value
    return text_bytes, sym_map


def build_hdmi32_s3_v1(img: bytes):
    """Build 4B-aligned sites and 16B guards for hdmi32_s3_v1 (zero overlap with lcdratio32_s3_v1)."""
    rd = lambda a, n: img[a - CP_BASE : a - CP_BASE + n]

    # 1. picture_ratio (0x1e4f64): 0x1e4fd8..0x1e4ff0 (24 bytes = 6 aligned words; disjoint from S16 @ 0x1e4f98..0x1e4f9c)
    stock_pict = rd(0x1E4FD8, 24)
    assert_disasm_full(
        stock_pict,
        0x1E4FD8,
        [
            "bhs #0x1e5036",
            "movs r0, #0",
            "strh.w r1, [ip, #4]",
            "b #0x1e503e",
            "movs r0, #0",
            "strh.w r0, [ip]",
            "strh.w r0, [ip, #2]",
            "lsrs r0, r1, #0x10",
            "b #0x1e502c",
        ],
    )
    assert_disasm_full(rd(0x1E4F6C, 4), 0x1E4F6C, ["cmp r3, #5", "bhi #0x1e4fe2"])
    assert_disasm_full(rd(0x1E4FB8, 4), 0x1E4FB8, ["cmp r3, #2", "bne #0x1e4fe2"])
    assert_disasm_full(
        rd(0x1E5022, 20),
        0x1E5022,
        ["movs r2, #0", "strh.w r2, [ip]", "strh.w r2, [ip, #2]", "strh.w r1, [ip, #4]", "strh.w r0, [ip, #6]", "pop {r7, pc}"],
    )

    new_pict = (
        stock_pict[:2]
        + bytes.fromhex("080c")
        + encode_thumb_b(0x1E4FDC, 0x1E5022)
        + bytes.fromhex("0320")
        + encode_thumb_b(0x1E4FE0, 0x1E4FBC)
        + bytes.fromhex("022a")
        + encode_thumb_bcc(0x1E4FE4, 1, 0x1E4FDA)
        + bytes.fromhex("002b")
        + bytes.fromhex("4ff0020e")
        + encode_thumb_bcc(0x1E4FEC, 0, 0x1E4FDE)
        + encode_thumb_b(0x1E4FEE, 0x1E4FDA)
    )
    assert len(new_pict) == 24
    assert_disasm_full(
        new_pict,
        0x1E4FD8,
        [
            "bhs #0x1e5036",
            "lsrs r0, r1, #0x10",
            "b #0x1e5022",
            "movs r0, #3",
            "b #0x1e4fbc",
            "cmp r2, #2",
            "bne #0x1e4fda",
            "cmp r3, #0",
            "mov.w lr, #2",
            "beq #0x1e4fde",
            "b #0x1e4fda",
        ],
    )
    check_no_straddling_32bit(new_pict, 0x1E4FD8)
    phase1_fe4 = bytes.fromhex("080c") + encode_thumb_b(0x1E4FE6, 0x1E5022)
    assert len(phase1_fe4) == 4
    assert_disasm_full(phase1_fe4, 0x1E4FE4, ["lsrs r0, r1, #0x10", "b #0x1e5022"])

    # 2. hdmi_desqueeze_ratio (0x1e5364) — stock S3 codes 1=1.3x, 2=1.5x, 3=1.8x, 4=2.0x:
    #    1.5x (code 2): 0x1e53b4..0x1e53c0 (3 aligned words; keep 0x1e53be `tbb`) + 0x1e5418
    stock_hd15 = rd(0x1E53B4, 12)
    assert_disasm_full(stock_hd15[:-2], 0x1E53B4, ["blx r1", "cmp r0, #7", "bhi #0x1e5408", "movs r5, #3", "movs r4, #8"])
    assert_disasm_full(rd(0x1E53BE, 4), 0x1E53BE, ["tbb [pc, r0]"])
    new_hd15 = (
        stock_hd15[:2]
        + bytes.fromhex("042509240728")
        + encode_thumb_bcc(0x1E53BC, 8, 0x1E5408)
        + stock_hd15[10:]
    )
    assert_disasm_full(new_hd15[:-2], 0x1E53B4, ["blx r1", "movs r5, #4", "movs r4, #9", "cmp r0, #7", "bhi #0x1e5408"])
    check_no_straddling_32bit(new_hd15[:-2], 0x1E53B4)

    stock_hd15b = rd(0x1E5418, 4)
    assert_disasm_full(stock_hd15b, 0x1E5418, ["beq #0x1e5424", "cmp r0, #5"])
    new_hd15b = encode_thumb_bcc(0x1E5418, 0, 0x1E5446) + stock_hd15b[2:]
    assert_disasm_full(new_hd15b, 0x1E5418, ["beq #0x1e5446", "cmp r0, #5"])

    #    2.0x (code 4): 0x1e5424 (3/8 -> 1/3)
    stock_hd20 = rd(0x1E5424, 4)
    assert_disasm_full(stock_hd20, 0x1E5424, ["movs r5, #3", "movs r4, #8"])
    new_hd20 = bytes.fromhex("01250324")
    assert_disasm_full(new_hd20, 0x1E5424, ["movs r5, #1", "movs r4, #3"])

    #    1.3x (code 1): 0x1e54ac (45/104 -> 20/39) & 1.8x (code 3): 0x1e54b0..0x1e54b8 (5/16 -> 10/27)
    stock_hd13_18 = rd(0x1E54AC, 12)
    assert_disasm_full(
        stock_hd13_18,
        0x1E54AC,
        ["movs r5, #0x2d", "movs r4, #0x68", "b #0x1e5446", "movs r5, #5", "movs r4, #0x10", "b #0x1e5446"],
    )
    new_hd13_18 = (
        bytes.fromhex("14252724")
        + stock_hd13_18[4:6]
        + bytes.fromhex("0a251b24")
        + stock_hd13_18[10:12]
    )
    assert_disasm_full(
        new_hd13_18,
        0x1E54AC,
        ["movs r5, #0x14", "movs r4, #0x27", "b #0x1e5446", "movs r5, #0xa", "movs r4, #0x1b", "b #0x1e5446"],
    )

    # 3. desqueeze_ratio (0x1e4e50): 2.0x (0x1e4e78), 1.3x/1.5x/1.8x (0x1e4ed0..0x1e4ee8)
    stock_dsq20 = rd(0x1E4E78, 8)
    assert_disasm_full(stock_dsq20[:-2], 0x1E4E78, ["mov.w sl, #3", "movs r5, #8"])
    assert_disasm_full(rd(0x1E4E7E, 4), 0x1E4E7E, ["tbb [pc, r0]"])
    new_dsq20 = bytes.fromhex("4ff0010a0325") + stock_dsq20[6:]
    assert_disasm_full(new_dsq20[:-2], 0x1E4E78, ["mov.w sl, #1", "movs r5, #3"])

    stock_dsq16 = rd(0x1E4ED0, 24)
    assert_disasm_full(
        stock_dsq16,
        0x1E4ED0,
        [
            "mov.w sl, #0x2d", "movs r5, #0x68", "b #0x1e4ee6",
            "mov.w sl, #3", "movs r5, #8", "b #0x1e4ee6",
            "mov.w sl, #5", "movs r5, #0x10", "ldr r0, [r7, #0x18]",
        ],
    )
    new_dsq16 = (
        bytes.fromhex("4ff0140a2725") + stock_dsq16[6:8]
        + bytes.fromhex("4ff0040a0925") + stock_dsq16[14:16]
        + bytes.fromhex("4ff00a0a1b25") + stock_dsq16[22:24]
    )
    assert_disasm_full(
        new_dsq16,
        0x1E4ED0,
        [
            "mov.w sl, #0x14", "movs r5, #0x27", "b #0x1e4ee6",
            "mov.w sl, #4", "movs r5, #9", "b #0x1e4ee6",
            "mov.w sl, #0xa", "movs r5, #0x1b", "ldr r0, [r7, #0x18]",
        ],
    )

    # 4. desqueeze 2.0x 4:3 centre crop (0x6122b8): 0x6122ec & 0x612320 (cmp r0, #4 -> #5)
    stock_c1 = rd(0x6122EC, 4)
    assert_disasm_full(stock_c1, 0x6122EC, ["bne #0x612322", "cmp r0, #4"])
    new_c1 = stock_c1[:2] + bytes.fromhex("0528")
    assert_disasm_full(new_c1, 0x6122EC, ["bne #0x612322", "cmp r0, #5"])

    stock_c2 = rd(0x612320, 4)
    assert_disasm_full(stock_c2, 0x612320, ["b #0x6123ea", "cmp r0, #4"])
    new_c2 = stock_c2[:2] + bytes.fromhex("0528")
    assert_disasm_full(new_c2, 0x612320, ["b #0x6123ea", "cmp r0, #5"])

    sites = []
    fe4_off = 0x1E4FE4 - 0x1E4FD8
    stock_fe4 = stock_pict[fe4_off : fe4_off + 4]
    final_fe4 = new_pict[fe4_off : fe4_off + 4]
    sites.append({
        "ram_address": "0x1e4fe4",
        "old": stock_fe4.hex(),
        "new": phase1_fe4.hex(),
        "note": "picture_ratio phase 1 @ 0x1e4fe4: lsrs r0, r1, #16; b 0x1e5022 (safe bypass before dead-window edits)",
    })
    for a in (0x1E4FD8, 0x1E4FDC, 0x1E4FE8, 0x1E4FEC, 0x1E4FE0):
        off = a - 0x1E4FD8
        sites.append({
            "ram_address": hex(a),
            "old": stock_pict[off : off + 4].hex(),
            "new": new_pict[off : off + 4].hex(),
            "note": f"picture_ratio 3:2 HDMI pillarbox word @ {a:#x} (4B aligned, dead-window / guarded by phase 1)",
        })
    sites.append({
        "ram_address": "0x1e4fe4",
        "old": phase1_fe4.hex(),
        "new": final_fe4.hex(),
        "note": "picture_ratio phase 2 @ 0x1e4fe4: bne 0x1e4fda; cmp r3, #0 (activates 3:2 HDMI pillarbox)",
    })
    # Emit 0x1e53bc -> 0x1e53b8 -> 0x1e53b4 so bhi moves to 0x1e53bc before cmp leaves 0x1e53b6 (safe in apply & putback).
    for off in (8, 4, 0):
        a = 0x1E53B4 + off
        sites.append({
            "ram_address": hex(a),
            "old": stock_hd15[off : off + 4].hex(),
            "new": new_hd15[off : off + 4].hex(),
            "note": f"hdmi_desqueeze_ratio 1.5x (code 2): set 4/9 before TBB (bhi-first order) @ {a:#x}",
        })
    for base, stock_b, new_b, label, offs in (
        (0x1E5418, stock_hd15b, new_hd15b, "hdmi_desqueeze_ratio 1.5x 16:9 keep 4/9", (0,)),
        (0x1E5424, stock_hd20, new_hd20, "hdmi_desqueeze_ratio 2.0x (code 4) 3/8 -> 1/3", (0,)),
        (0x1E54AC, stock_hd13_18, new_hd13_18, "hdmi_desqueeze_ratio 1.3x 20/39 & stock 1.8x 10/27", (0, 8, 4)),
        (0x1E4E78, stock_dsq20, new_dsq20, "desqueeze_ratio 2.0x 3/8 -> 1/3", (0, 4)),
        (0x1E4ED0, stock_dsq16, new_dsq16, "desqueeze_ratio 1.3x 20/39, 1.5x 4/9, stock 1.8x 10/27", (0, 4, 8, 12, 20, 16)),
        (0x6122EC, stock_c1, new_c1, "desqueeze 2.0x 4:3 centre crop path 1 disabled (cmp r0,#4->#5)", (0,)),
        (0x612320, stock_c2, new_c2, "desqueeze 2.0x 4:3 centre crop path 2 disabled (cmp r0,#4->#5)", (0,)),
    ):
        for off in offs:
            a = base + off
            sites.append({
                "ram_address": hex(a),
                "old": stock_b[off : off + 4].hex(),
                "new": new_b[off : off + 4].hex(),
                "note": f"{label} @ {a:#x}",
            })

    guard_specs = [
        (0x1E4FC8, "picture_ratio rounding before 0x1e4fd8"),
        (0x1E4FF0, "picture_ratio letterbox setup after 0x1e4ff0"),
        (0x1E53A4, "hdmi_desqueeze_ratio 1.3x TBB before 0x1e53b4"),
        (0x1E5408, "hdmi_desqueeze_ratio 1.5x 17:9 path before 0x1e5418"),
        (0x1E5428, "hdmi_desqueeze_ratio 1.8x handler after 0x1e5424"),
        (0x1E5498, "hdmi_desqueeze_ratio centering epilogue before 0x1e54ac"),
        (0x1E54B8, "function prologue after hdmi_desqueeze_ratio"),
        (0x1E4E68, "desqueeze_ratio vtable dispatch before 0x1e4e78"),
        (0x1E4EC0, "desqueeze_ratio fill fallback before 0x1e4ed0"),
        (0x1E4EE8, "desqueeze_ratio scaling path after 0x1e4ee8"),
        (0x6122DC, "desqueeze 2.0x crop dispatch before 0x6122ec"),
        (0x612324, "desqueeze 2.0x crop path 2 after 0x612320"),
    ]
    guards = [{"ram_address": hex(a), "bytes": rd(a, 16).hex(), "note": note} for a, note in guard_specs]

    n_unique = assert_site_chain(sites, img)

    return {
        "schema_version": 1,
        "design": "hdmi32_s3_v1",
        "build": "a7s3_501",
        "kind": "ram_words",
        "camera": "A7S III, firmware 5.01",
        "title": "Clean 3:2 pillarboxed HDMI (1620x1080 / 3240x2160) & uncropped 3:2 anamorphic de-squeeze (volatile cpapp RAM)",
        "status": "OFFLINE-EMULATED ONLY — NOT YET RUN ON PHYSICAL HARDWARE",
        "target_binary": "cpapp-b.bin",
        "artifact_sha256": CP_SHA256,
        "generated_by": "windows/tools/modding/s3/gen_s3_hdmi32.py",
        "persistent_writes": False,
        "ordered": True,
        "compatible_with": [
            "ogsq_s3_v5",
            "outsz2560_s3_v1",
            "ogfile2560_hs_s_s3_v2",
            "ogh2816_s3_v1",
            "dmm7slot_s3_v2",
            "outsz4224_s3_v1",
            "ogfile4224_s3_v1",
            "lcdratio32_s3_v1",
            "lcdcycle_s3_v3",
            "hdmi32_pro_s3_v1",
        ],
        "summary": {
            "sites": len(sites),
            "unique_sites": n_unique,
            "bytes": n_unique * 4,
            "guards": len(guards),
        },
        "sites": sites,
        "guards": guards,
    }


def assert_site_chain(sites: list, img: bytes = None) -> int:
    """Verify every ordered site entry is 4B-aligned, non-noop, and repeated addresses form a strict S_0 -> S_1 -> ... chain."""
    cur = {}
    for idx, s in enumerate(sites):
        a = int(s["ram_address"], 16)
        old_b, new_b = bytes.fromhex(s["old"]), bytes.fromhex(s["new"])
        assert a % 4 == 0 and len(old_b) == 4 and len(new_b) == 4, f"site[{idx}] {a:#x}: invalid alignment/length"
        assert old_b != new_b, f"site[{idx}] {a:#x}: old == new ({old_b.hex()})"
        if a not in cur:
            if img is not None:
                stock = img[a - CP_BASE : a - CP_BASE + 4]
                assert old_b == stock, f"site[{idx}] {a:#x}: old {old_b.hex()} != cpapp stock {stock.hex()}"
        else:
            assert old_b == cur[a], (
                f"site[{idx}] {a:#x}: broken two-phase chain: old {old_b.hex()} != prior new {cur[a].hex()}"
            )
        cur[a] = new_b
    return len(cur)


def build_hdmi32_pro_s3_v1(img: bytes, zig_cc):
    rd = lambda a, n: img[a - CP_BASE : a - CP_BASE + n]
    cave_addr = PRO_CAVE_WINDOW[0]
    drv_lo = DRV_GLOBAL & 0xFFFF
    drv_hi = (DRV_GLOBAL >> 16) & 0xFFFF

    syms_in = {
        "fn_is_dsq": 0x625856 + 1,
        "ret_vdf_dsq": 0x1E521E + 1,
        "ret_vdf_end": 0x1E5244 + 1,
        "ret_vdf_stock": 0x1E5180 + 1,
    }
    asm = f"""
.syntax unified
.thumb
.fpu vfpv3-d16
.text

.global pillarbox_rect_3x2
.thumb_func
pillarbox_rect_3x2:
    ldrh r1, [r0, #4]
    ldrh r2, [r0, #6]
    cbz r1, 9f
    cbz r2, 9f
    lsls r3, r1, #1
    add.w ip, r2, r2, lsl #1
    cmp r3, ip
    beq 9f
    bhi 1f
    movw ip, #0xaaab
    movt ip, #0xaaaa
    umull ip, r3, r3, ip
    lsrs r3, r3, #1
    bic r3, r3, #1
    subs.w ip, r2, r3
    ldrh r2, [r0, #2]
    add.w r2, r2, ip, lsr #1
    bic r2, r2, #1
    strh r2, [r0, #2]
    strh r3, [r0, #6]
9:
    bx lr
1:
    lsrs.w r3, ip, #1
    bic r3, r3, #3
    subs.w ip, r1, r3
    ldrh r1, [r0]
    add.w r1, r1, ip, lsr #1
    bic r1, r1, #1
    strh r1, [r0]
    strh r3, [r0, #4]
    bx lr

/* should_apply_3x2() -> r0 in {{0, 1}}: checks *(u8*)0x1e4fe2 != 0 (hdmi32_s3_v1), else drive mode 0x8c0/0x820 */
.global should_apply_3x2
.thumb_func
should_apply_3x2:
    push {{lr}}
    movw r0, #0x4fe2
    movt r0, #0x001e
    ldrb r0, [r0]
    cbnz r0, 2f
    bl is_open_gate_drive_mode
    pop {{pc}}
2:
    movs r0, #1
    pop {{pc}}

/* Hook 1 @ 0x1e517c (ldrh.w r0, [sp, #0x40]): Cinema OSD / VDF HDMI 3:2 rect */
.global h1_vdf_osd
.thumb_func
h1_vdf_osd:
    push {{r0, r1, r2, r3, lr}}
    bl should_apply_3x2
    cbz r0, 3f
    mov r0, fp
    bl fn_is_dsq
    cmp r0, #1
    beq 1f
    add r0, sp, #0x5c
    bl pillarbox_rect_3x2
    pop.w {{r0, r1, r2, r3, lr}}
    b.w ret_vdf_end
1:
    pop.w {{r0, r1, r2, r3, lr}}
    b.w ret_vdf_dsq
3:
    pop.w {{r0, r1, r2, r3, lr}}
    ldrh.w r0, [sp, #0x40]
    b.w ret_vdf_stock

/* Hook 2 @ 0x61033c (ldrh.w r0, [sp, #0x44]): chunk 0x17 HDMI OSD 3:2 rect */
.global h2_chunk17_osd
.thumb_func
h2_chunk17_osd:
    push {{r1, r2, r3, lr}}
    ldr r1, [sp, #0x30]
    cmp r1, #2
    bne 1f
    mov r0, r4
    bl fn_is_dsq
    cmp r0, #1
    beq 1f
    bl should_apply_3x2
    cbz r0, 1f
    add r0, sp, #0x50
    bl pillarbox_rect_3x2
1:
    ldrh.w r0, [sp, #0x54]
    pop {{r1, r2, r3, pc}}

.global is_open_gate_drive_mode
.thumb_func
is_open_gate_drive_mode:
    movw r0, #{drv_lo:#x}
    movt r0, #{drv_hi:#x}
    ldrh r0, [r0]
    ubfx r0, r0, #0, #13
    cmp.w r0, #0x8c0
    it ne
    cmpne.w r0, #0x820
    ite eq
    moveq r0, #1
    movne r0, #0
    bx lr
.balign 4
"""
    cave, syms = assemble_thumb2(zig_cc, asm, cave_addr, syms_in)
    assert len(cave) % 4 == 0
    assert cave_addr + len(cave) <= PRO_CAVE_WINDOW[1]
    assert rd(PRO_PRE_GUARD, 16 + len(cave) + 16) == b"\x00" * (16 + len(cave) + 16), "cave region not dead zeros"
    assert_disasm_full(cave, cave_addr)

    old_h1 = rd(0x1E517C, 4)
    assert_disasm_full(old_h1, 0x1E517C, ["ldrh.w r0, [sp, #0x40]"])
    new_h1 = encode_thumb2_b_w(0x1E517C, syms["h1_vdf_osd"] & ~1)
    assert_disasm_full(new_h1, 0x1E517C, [f"b.w #{syms['h1_vdf_osd'] & ~1:#x}"])

    old_h2 = rd(0x61033C, 4)
    assert_disasm_full(old_h2, 0x61033C, ["ldrh.w r0, [sp, #0x44]"])
    new_h2 = encode_thumb2_bl(0x61033C, syms["h2_chunk17_osd"] & ~1)
    assert_disasm_full(new_h2, 0x61033C, [f"bl #{syms['h2_chunk17_osd'] & ~1:#x}"])

    assert_disasm_full(rd(0x625856, 10), 0x625856, ["push {r4, r5, r7, lr}", "add r7, sp, #8", "sub sp, #8", "mov r5, r0", "ldr r0, [r5]"])
    assert_disasm_full(rd(0x1E5180, 4), 0x1E5180, ["cmp r0, #0", "bne #0x1e5244"])
    assert_disasm_full(rd(0x1E521E, 6), 0x1E521E, ["mov r0, fp", "bl #0x625856"])
    assert_disasm_full(rd(0x1E5244, 6), 0x1E5244, ["ldr.w r0, [fp]", "movs r1, #1"])

    sites = [
        {
            "ram_address": hex(cave_addr + off),
            "old": "00000000",
            "new": cave[off : off + 4].hex(),
            "note": f"hdmi32_pro_s3_v1 cave word +{off:#x}",
        }
        for off in range(0, len(cave), 4)
    ]
    sites.append({"ram_address": "0x1e517c", "old": old_h1.hex(), "new": new_h1.hex(), "note": "Hook 1 VDF HDMI Cinema OSD: 3:2 rect"})
    sites.append({"ram_address": "0x61033c", "old": old_h2.hex(), "new": new_h2.hex(), "note": "Hook 2 chunk 0x17 HDMI OSD: 3:2 rect"})

    guard_specs = [
        (PRO_PRE_GUARD, "zero guard immediately before pro cave"),
        (cave_addr + len(cave), "zero guard immediately after pro cave"),
        (0x1E516C, "VDF HDMI OSD compare before 0x1e517c hook"),
        (0x1E5180, "VDF HDMI OSD branch + Cinema OSD call after 0x1e517c hook"),
        (0x61032C, "chunk 0x17 OSD y adjust before 0x61033c hook"),
        (0x610340, "chunk 0x17 OSD even-align after 0x61033c hook"),
        (0x625856, "is_desqueeze_enabled entry called by pro cave"),
    ]
    guards = [{"ram_address": hex(a), "bytes": rd(a, 16).hex(), "note": note} for a, note in guard_specs]

    n_unique = assert_site_chain(sites, img)

    return {
        "schema_version": 1,
        "design": "hdmi32_pro_s3_v1",
        "build": "a7s3_501",
        "kind": "ram_words",
        "camera": "A7S III, firmware 5.01",
        "title": "HDMI Cinema OSD / VDF & chunk 0x17 3:2 OSD rect preservation (volatile cpapp RAM)",
        "status": "OFFLINE-EMULATED ONLY — NOT YET RUN ON PHYSICAL HARDWARE",
        "target_binary": "cpapp-b.bin",
        "artifact_sha256": CP_SHA256,
        "generated_by": "windows/tools/modding/s3/gen_s3_hdmi32.py",
        "persistent_writes": False,
        "ordered": True,
        "compatible_with": [
            "ogsq_s3_v5",
            "outsz2560_s3_v1",
            "ogfile2560_hs_s_s3_v2",
            "ogh2816_s3_v1",
            "dmm7slot_s3_v2",
            "outsz4224_s3_v1",
            "ogfile4224_s3_v1",
            "lcdratio32_s3_v1",
            "lcdcycle_s3_v3",
            "hdmi32_s3_v1",
        ],
        "summary": {
            "sites": len(sites),
            "unique_sites": n_unique,
            "bytes": n_unique * 4,
            "guards": len(guards),
            "cave_range": [hex(cave_addr), hex(cave_addr + len(cave))],
            "cave_bytes": len(cave),
            "hook_1_vdf": "0x1e517c",
            "hook_2_chunk17": "0x61033c",
        },
        "sites": sites,
        "guards": guards,
    }


def write_expected_header(design: dict, out_path: Path):
    assert_site_chain(design["sites"])
    name = design["design"]
    lines = [
        f"/* Auto-generated by {design['generated_by']} for {name}. DO NOT EDIT. */",
        f"/* Status: {design['status']} */",
        "",
        f'#define WORDS_DESIGN "{name}"',
        *(["#define WORDS_ORDERED 1"] if design.get("ordered") else []),
        "",
        "struct ram_word { u32 address; u8 stock[4]; u8 changed[4]; };",
        "struct ram_guard { u32 address; u32 len; u8 bytes[16]; };",
        "",
        "static const struct ram_word ram_words[] = {",
    ]
    for s in design["sites"]:
        a = int(s["ram_address"], 16)
        old_b, new_b = bytes.fromhex(s["old"]), bytes.fromhex(s["new"])
        assert a % 4 == 0 and len(old_b) == 4 and len(new_b) == 4
        lines.append(f"    {{ 0x{a:08x}U, {{ {hx(old_b)} }}, {{ {hx(new_b)} }} }}, /* {s['note']} */")
    lines += ["};", "", "static const struct ram_guard ram_guards[] = {"]
    for g in design["guards"]:
        a = int(g["ram_address"], 16)
        gb = bytes.fromhex(g["bytes"])
        assert len(gb) <= 16
        pad = gb + b"\x00" * (16 - len(gb))
        lines.append(f"    {{ 0x{a:08x}U, {len(gb)}U, {{ {hx(pad)} }} }}, /* {g['note']} */")
    lines += ["};", ""]
    out_path.write_text("\n".join(lines), encoding="utf8")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--cpapp", type=Path, default=default_cpapp())
    a = ap.parse_args()
    img = a.cpapp.read_bytes()
    assert hashlib.sha256(img).hexdigest() == CP_SHA256
    zig_cc = find_zig_cc()

    DESIGNS_DIR.mkdir(parents=True, exist_ok=True)
    for design in (build_hdmi32_s3_v1(img), build_hdmi32_pro_s3_v1(img, zig_cc)):
        out_json = DESIGNS_DIR / f"{design['design']}.json"
        out_h = HELPER_DIR / f"expected_words_{design['design']}.h"
        out_json.write_text(json.dumps(design, indent=1) + "\n", encoding="utf8")
        write_expected_header(design, out_h)
        print(f"Wrote {out_json} ({design['summary']['sites']} sites, {design['summary']['guards']} guards) and {out_h}")


if __name__ == "__main__":
    main()
