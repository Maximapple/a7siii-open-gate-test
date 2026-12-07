#!/usr/bin/env python3
"""Build nrmenu_s3_v1: freestanding PB_BLOCK, design JSON, and PB_H header for A7S III 5.01.

Requires ziglang (compile freestanding AArch64 code block) and pyelftools.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile

from elftools.elf.elffile import ELFFile

ROOT = Path(__file__).resolve().parents[4]
SRC = Path(__file__).resolve().with_name("nr_menu_s3.c")
DESIGNS_DIR = ROOT / "windows/tools/modding/designs"
DESIGN_OUT = DESIGNS_DIR / "nrmenu_s3_v1.json"
HEADER_OUT = ROOT / "windows/tools/camera_tests/CT6_memory_read_check/helper/expected_pb_nrmenu_s3_v1.h"

APPFW_SHA256 = "eba89299273542e9de89d64f3bd380114b2b9df67a246a6927cd7a83f2043781"
RW_DELTA = 0x10000

# Forbidden Sony setter/commit targets & strings that must never appear inside PB_BLOCK:
FORBIDDEN_U32 = (0x01c802bc, 0x01c94d74)
FORBIDDEN_STRINGS = (b"/dev/pcidma", b"/setting/mode", b"ld.so.preload")

# seg0 (PT_LOAD[0], file_off == VA) guards:
S0_GUARDS = [
    (0x0000000, 16, bytes.fromhex("7f454c46020101030000000000000000"), "ELF64 header magic"),
    (0x3e99b90, 4, bytes.fromhex("06000000"), "custom-key table tab count (6)"),
    (0x3e9f8f4, 8, bytes.fromhex("0300000074600002"), "custom-key table group 0x03 header"),
    (0x3f93f6c, 8, bytes.fromhex("0000000017080000"), "row 0 (0xcce) value 0 & setting 0x817 guard"),
    (0x3f93fec, 8, bytes.fromhex("0100000017080000"), "row 1 (0xccf) value 1 & setting 0x817 guard"),
    (0x3f9406c, 8, bytes.fromhex("0200000017080000"), "row 2 (0xcd0) value 2 & setting 0x817 guard"),
    (0x3f940ec, 8, bytes.fromhex("0300000017080000"), "row 3 (0xcd1) value 3 & setting 0x817 guard"),
    (0x3f9416c, 8, bytes.fromhex("0400000017080000"), "row 4 (0xcd2) value 4 & setting 0x817 guard"),
    (0x2491af0, 16, bytes.fromhex("00e001511fdc1f71e0879f1ac0035fd6"), "2560p fn1 pre-guard (is_fhd)"),
    (0x2491b10, 16, bytes.fromhex("e10982521f00016be0879f1ac0035fd6"), "2560p fn1 post-guard (is_6k)"),
    (0x2dbae6c, 16, bytes.fromhex("e3df81522080437a2000805209010054"), "2560p fn2 pre-guard"),
    (0x2dbae80, 4, bytes.fromhex("00e08152"), "2560p fn2 middle-guard (mov w0, #0xf00)"),
    (0x2dbae88, 16, bytes.fromhex("e0079f1a00080011c0035fd660008052"), "2560p fn2 post-guard"),
]

# seg0 patches: Custom Key group 0x03 slot 6 (data index 0x43f -> group 1068) + rows 0xcce..0xcd2 col-6 + 2560p classifier
S0_PATCHES = [
    (0x3e9ffa8, "00000000", "3f040000", "custom-key group 0x03 slot 6: data index 0x43f (Video NR)"),
    (0x3ea0000, "0000000000000000000000000000", "0101000000010101000000010000", "custom-key group 0x03 slot 6 column-6 key types"),
    (0x3e9f8fc, "06000000", "07000000", "custom-key group 0x03 item count 6 -> 7"),
    (0x3f93f88, "0000", "0100", "row 0 (0xcce) +0x50 col-6 flag 0 -> 1"),
    (0x3f94008, "0000", "0100", "row 1 (0xccf) +0x50 col-6 flag 0 -> 1"),
    (0x3f94088, "0000", "0100", "row 2 (0xcd0) +0x50 col-6 flag 0 -> 1"),
    (0x3f94108, "0000", "0100", "row 3 (0xcd1) +0x50 col-6 flag 0 -> 1"),
    (0x3f94188, "0000", "0100", "row 4 (0xcd2) +0x50 col-6 flag 0 -> 1"),
    (0x2491b00, "1fc02171", "00c02151", "2560p fn1: cmp w0, #0x870 -> sub w0, w0, #0x870"),
    (0x2491b04, "e0179f1a", "1f400671", "2560p fn1: cset w0, eq -> cmp w0, #0x190"),
    (0x2491b08, "c0035fd6", "fcffff17", "2560p fn1: ret -> b 0x2491af8 (cset w0, ls; ret)"),
    (0x2491b0c, "00c42151", "00042851", "2560p fn1: sub w0, w0, #0x871 -> sub w0, w0, #0xa01"),
    (0x2dbae7c, "5fc02171", "5f002871", "2560p fn2: cmp w2, #0x870 -> cmp w2, #0xa00"),
    (0x2dbae84, "2000407a", "2090407a", "2560p fn2: ccmp w1, w0, #0, eq -> ccmp w1, w0, #0, ls"),
]

# M-label slots in seg0 (kind = 2; written in RAM by label_make() on first menu open, restored to file bytes on putback)
S0_LABELS = [
    (0x3f93f40, "d0631c02", "row 0 (0xcce) +0x8 (text) -> Stock NR"),
    (0x3f93f48, "ce631c02", "row 0 (0xcce) +0x10 (help) -> Stock NR"),
    (0x3f93fc0, "d2631c02", "row 1 (0xccf) +0x8 (text) -> NR Off"),
    (0x3f93fc8, "ce631c02", "row 1 (0xccf) +0x10 (help) -> NR Off"),
    (0x3f94040, "d4631c02", "row 2 (0xcd0) +0x8 (text) -> NR+LIM Off"),
    (0x3f94048, "ce631c02", "row 2 (0xcd0) +0x10 (help) -> NR+LIM Off"),
    (0x3f940c0, "d6631c02", "row 3 (0xcd1) +0x8 (text) -> 3DNR Off"),
    (0x3f940c8, "ce631c02", "row 3 (0xcd1) +0x10 (help) -> 3DNR Off"),
    (0x3f94140, "d8631c02", "row 4 (0xcd2) +0x8 (text) -> Spatial Off"),
    (0x3f94148, "ce631c02", "row 4 (0xcd2) +0x10 (help) -> Spatial Off"),
]

# seg1 (PT_LOAD[1], file_off = VA - 0x10000): leaf 0x43f (0x5874450)
DS_GUARDS = [
    (0x5874474, 4, bytes.fromhex("cf040000"), "leaf 0x43f +0x24 key selector screen 0x4cf guard"),
    (0x58744b0, 8, bytes.fromhex("ffffffff17080000"), "leaf 0x43f +0x60 setting 0x817 guard"),
]

DS_PATCHES = [
    (0x5874468, "0100002001000020", "d9001602da001602", "leaf 0x43f press/release events 0x21600d9/0x21600da"),
    (0x5874488, "0000", "0100", "leaf 0x43f +0x38 col-6 flag 0 -> 1"),
    (0x58744a4, "07000000", "05000000", "leaf 0x43f row count 7 -> 5"),
]

# Callback pointers in seg1: (va, old_target_in_appfw, sym_name, note)
PTR_SPECS = [
    (0x58744c8, 0x01c0d3f8, "nr_get", "leaf 0x43f +0x78 getter"),
    (0x58744d0, 0x01c802bc, "nr_set", "leaf 0x43f +0x80 setter"),
    (0x58744d8, 0x01c94d74, "nr_commit", "leaf 0x43f +0x88 commit"),
    (0x58744f8, 0x01c0d238, "nr_avail", "leaf 0x43f +0xa8 availability"),
]

# event_container (0x75ab078): remap unused donor 0x5852e70 (group 119) events 0x21600d9 / 0x21600da -> group 1068
TREES = [
    (0x75ab078, 0x21600d9, 119, 1068, "event->group: press 0x21600d9 -> Video NR group 1068"),
    (0x75ab078, 0x21600da, 119, 1068, "event->group: release 0x21600da -> Video NR group 1068"),
]


def compile_block() -> tuple[bytes, dict[str, int]]:
    zig = [sys.executable, "-m", "ziglang"]
    lds = (
        "ENTRY(nr_get)\nSECTIONS {\n  . = 0;\n  .text : { *(.text.0hdr) *(.text*) *(.rodata*) }\n"
        "  /DISCARD/ : { *(.comment) *(.note*) *(.eh_frame*) *(.data*) *(.bss*) *(.got*) }\n}\n"
    )
    cflags = [
        "-target", "aarch64-linux-gnu", "-Oz", "-ffreestanding", "-fno-builtin", "-fno-stack-protector",
        "-fPIE", "-fno-plt", "-ffixed-x18", "-mgeneral-regs-only", "-fno-asynchronous-unwind-tables",
        "-ffunction-sections", "-Wall", "-Wextra", "-Werror",
    ]

    def build_once(offs: dict[str, int]) -> tuple[bytes, dict[str, int]]:
        with tempfile.TemporaryDirectory() as td:
            tdp = Path(td)
            src = tdp / "nr_menu_s3.c"
            src.write_bytes(SRC.read_bytes())
            (tdp / "link.ld").write_text(lds, encoding="ascii")
            obj, elf = tdp / "m.o", tdp / "m.elf"
            defs = [
                f"-DNR_E_AVAIL={offs['nr_avail']}u",
                f"-DNR_E_GET={offs['nr_get']}u",
                f"-DNR_E_SET={offs['nr_set']}u",
                f"-DNR_E_COMMIT={offs['nr_commit']}u",
                f"-DNR_E_COND={offs['nr_cond']}u",
            ]
            subprocess.run(zig + ["cc"] + cflags + defs + ["-c", str(src), "-o", str(obj)], check=True)
            subprocess.run(
                zig + ["cc", "-target", "aarch64-linux-gnu", "-nostdlib", "-static", "-Wl,-T," + str(tdp / "link.ld"), str(obj), "-o", str(elf)],
                check=True,
            )
            ef = ELFFile(io.BytesIO(elf.read_bytes()))
            text = ef.get_section_by_name(".text")
            assert text["sh_addr"] == 0
            bad = [s.name for s in ef.iter_sections() if s.name.startswith(".rela") or s.name in (".got", ".data", ".bss", ".dynamic")]
            assert not bad, f"Unexpected sections in block: {bad}"
            sym = {s.name: s["st_value"] for s in ef.get_section_by_name(".symtab").iter_symbols() if s.name}
            return text.data(), sym

    _, s1 = build_once({k: 0 for k in ("nr_avail", "nr_get", "nr_set", "nr_commit", "nr_cond")})
    blob, sym = build_once(s1)
    assert all(sym[k] == s1[k] for k in ("nr_avail", "nr_get", "nr_set", "nr_commit", "nr_cond"))
    for fu in FORBIDDEN_U32:
        if struct.pack("<I", fu) in blob:
            raise SystemExit(f"Forbidden Sony callback 0x{fu:x} found inside compiled block")
    for fs in FORBIDDEN_STRINGS:
        if fs in blob:
            raise SystemExit(f"Forbidden string {fs!r} found inside compiled block")
    return blob, sym


def verify_disjoint_from_existing_designs() -> None:
    ours = (
        [(va, va + len(bytes.fromhex(o)), hex(va)) for va, o, _, _ in S0_PATCHES]
        + [(va, va + 4, hex(va)) for va, _, _ in S0_LABELS]
        + [(va - RW_DELTA, va - RW_DELTA + len(bytes.fromhex(o)), hex(va)) for va, o, _, _ in DS_PATCHES]
        + [(va - RW_DELTA, va - RW_DELTA + 8, hex(va)) for va, *_ in PTR_SPECS]
    )
    for jp in sorted(DESIGNS_DIR.glob("*.json")):
        if jp.name == DESIGN_OUT.name:
            continue
        doc = json.loads(jp.read_text(encoding="utf8"))
        lib = doc.get("library") or doc.get("target_library")
        if lib != "appFw.so":
            continue
        other = []
        for key in ("patches", "s0_patches", "ds_patches", "label_slots"):
            for item in doc.get(key, []):
                if item.get("binary", "appFw.so") != "appFw.so":
                    continue
                off = int(item["file_off"], 16)
                ln = len(bytes.fromhex(item["old"])) if isinstance(item.get("old"), str) else int(item.get("length", 4))
                other.append((off, off + ln, item.get("va", item.get("file_off"))))
        for ptr in doc.get("pointers", []):
            off = int(ptr["file_off"], 16)
            other.append((off, off + 8, ptr.get("va")))
        for os_, oe, ova in ours:
            for xs, xe, xva in other:
                if os_ < xe and xs < oe:
                    raise SystemExit(f"Range overlap between nrmenu {ova} and {jp.name} {xva}")


def verify_against_appfw(appfw_path: Path | None) -> None:
    s0_patch_ranges = (
        [(va, va + len(bytes.fromhex(o)), n) for va, o, _, n in S0_PATCHES]
        + [(va, va + 4, n) for va, _, n in S0_LABELS]
    )
    for go, gl, _, gn in S0_GUARDS:
        for po, pe, pn in s0_patch_ranges:
            if go < pe and po < go + gl:
                raise SystemExit(f"seg0 guard {go:#x} ({gn}) overlaps {pn}")
    ds_patch_ranges = (
        [(va, va + len(bytes.fromhex(o)), n) for va, o, _, n in DS_PATCHES]
        + [(va, va + 8, n) for va, *_, n in PTR_SPECS]
    )
    for go, gl, _, gn in DS_GUARDS:
        for po, pe, pn in ds_patch_ranges:
            if go < pe and po < go + gl:
                raise SystemExit(f"seg1 guard {go:#x} ({gn}) overlaps {pn}")
    if appfw_path is None:
        return
    raw = appfw_path.read_bytes()
    sha = hashlib.sha256(raw).hexdigest()
    if sha != APPFW_SHA256:
        raise SystemExit(f"appFw.so SHA-256 mismatch: got {sha}, expected {APPFW_SHA256}")
    ef = ELFFile(io.BytesIO(raw))
    rels = {}
    for rel in ef.get_section_by_name(".rela.dyn").iter_relocations():
        if rel["r_info_type"] == 1027:
            rels[rel["r_offset"]] = rel["r_addend"]
    for off, length, expected, note in S0_GUARDS:
        if raw[off:off + length] != expected:
            raise SystemExit(f"seg0 guard mismatch at {off:#x} ({note})")
    for va, old_h, _, note in S0_PATCHES:
        ob = bytes.fromhex(old_h)
        if raw[va:va + len(ob)] != ob:
            raise SystemExit(f"seg0 site mismatch at {va:#x} ({note})")
    for va, old_h, note in S0_LABELS:
        ob = bytes.fromhex(old_h)
        if raw[va:va + len(ob)] != ob:
            raise SystemExit(f"seg0 label mismatch at {va:#x} ({note})")
    for va, length, expected, note in DS_GUARDS:
        fo = va - RW_DELTA
        if raw[fo:fo + length] != expected:
            raise SystemExit(f"seg1 guard mismatch at {va:#x} ({note})")
    for va, old_h, _, note in DS_PATCHES:
        fo, ob = va - RW_DELTA, bytes.fromhex(old_h)
        if raw[fo:fo + len(ob)] != ob:
            raise SystemExit(f"seg1 site mismatch at {va:#x} ({note})")
    for va, old_t, _, note in PTR_SPECS:
        got = rels.get(va)
        if got != old_t:
            raise SystemExit(f"ptr reloc mismatch at {va:#x} ({note}): got {got}, expected {old_t:#x}")


def fmt16(b: bytes) -> str:
    arr = list(b) + [0] * (16 - len(b))
    return "{ " + ", ".join(f"0x{x:02x}" for x in arr) + " }"


def write_outputs(blob: bytes, sym: dict[str, int]) -> None:
    design = {
        "schema_version": 1,
        "design": "nrmenu_s3_v1",
        "build": "a7s3_501",
        "camera": "ILCE-7SM3, firmware 5.01",
        "title": "RAM-only Video NR native menu + Custom Key + 2560p playback classifier (volatile RAM)",
        "status": "offline-emulated only, not yet run on physical hardware",
        "target_library": "appFw.so",
        "persistent_writes": False,
        "rw_delta": f"0x{RW_DELTA:x}",
        "artifact_sha256": {"appFw.so": APPFW_SHA256},
        "block": {
            "bytes": len(blob),
            "sha256": hashlib.sha256(blob).hexdigest(),
            "entries": {k: f"0x{sym[k]:x}" for k in ("nr_avail", "nr_get", "nr_set", "nr_commit", "nr_cond")},
            "image": blob.hex(),
        },
        "s0_guards": [{"va": f"0x{o:x}", "file_off": f"0x{o:x}", "len": l, "bytes": b.hex(), "note": n} for o, l, b, n in S0_GUARDS],
        "s0_patches": [{"va": f"0x{va:x}", "file_off": f"0x{va:x}", "old": o, "new": nw, "note": nt} for va, o, nw, nt in S0_PATCHES],
        "label_slots": [{"va": f"0x{va:x}", "file_off": f"0x{va:x}", "old": o, "note": nt} for va, o, nt in S0_LABELS],
        "ds_guards": [{"va": f"0x{va:x}", "file_off": f"0x{va - RW_DELTA:x}", "len": l, "bytes": b.hex(), "note": n} for va, l, b, n in DS_GUARDS],
        "ds_patches": [{"va": f"0x{va:x}", "file_off": f"0x{va - RW_DELTA:x}", "old": o, "new": nw, "note": nt} for va, o, nw, nt in DS_PATCHES],
        "pointers": [
            {"va": f"0x{va:x}", "file_off": f"0x{va - RW_DELTA:x}", "old_target": f"0x{ot:x}", "sym": sn, "new_off": f"0x{sym[sn]:x}", "note": nt}
            for va, ot, sn, nt in PTR_SPECS
        ],
        "trees": [{"container": f"0x{cva:x}", "key": key, "old": ov, "new": nv, "note": nt} for cva, key, ov, nv, nt in TREES],
    }
    DESIGN_OUT.parent.mkdir(parents=True, exist_ok=True)
    DESIGN_OUT.write_text(json.dumps(design, indent=1) + "\n", encoding="utf8")

    s0_rows = [
        f"    {{ 0x{o:x}, {l}, 0, {fmt16(b)}, {fmt16(b'')} }}, /* {n} */"
        for o, l, b, n in S0_GUARDS
    ] + [
        f"    {{ 0x{va:x}, {len(bytes.fromhex(o))}, 1, {fmt16(bytes.fromhex(o))}, {fmt16(bytes.fromhex(nw))} }}, /* {nt} */"
        for va, o, nw, nt in S0_PATCHES
    ] + [
        f"    {{ 0x{va:x}, {len(bytes.fromhex(o))}, 2, {fmt16(bytes.fromhex(o))}, {fmt16(bytes.fromhex(o))} }}, /* {nt} */"
        for va, o, nt in S0_LABELS
    ]

    ds_rows = []
    ds_foff = []
    for va, l, b, n in DS_GUARDS:
        ds_rows.append(f"    {{ 0x{va:x}, {l}, 0, {fmt16(b)}, {fmt16(b'')} }}, /* {n} */")
        ds_foff.append(f"0x{va - RW_DELTA:x}")
    for va, o, nw, nt in DS_PATCHES:
        ob, nb = bytes.fromhex(o), bytes.fromhex(nw)
        ds_rows.append(f"    {{ 0x{va:x}, {len(ob)}, 1, {fmt16(ob)}, {fmt16(nb)} }}, /* {nt} */")
        ds_foff.append(f"0x{va - RW_DELTA:x}")

    ptr_rows = [
        f"    {{ 0x{va:x}, 0x{va - RW_DELTA:x}, 0x{ot:x}, 0x{sym[sn]:x} }}, /* {nt} */"
        for va, ot, sn, nt in PTR_SPECS
    ]
    tree_rows = [
        f"    {{ 0x{cva:x}, {key}, {ov}, {nv} }}, /* {nt} */"
        for cva, key, ov, nv, nt in TREES
    ]

    blk_lines = [
        "    " + ", ".join(f"0x{x:02x}" for x in blob[i:i + 16]) + ","
        for i in range(0, len(blob), 16)
    ]

    header = "\n".join([
        "/* Generated by windows/tools/modding/s3/build_nrmenu_s3.py. Do not edit. */",
        f"/* appFw.so {APPFW_SHA256[:16]}... (ILCE-7SM3, firmware 5.01). */",
        '#define PB_DESIGN "nrmenu_s3_v1"',
        '#define PB_LIB "appFw.so"',
        f"#define PB_N_S0 {len(s0_rows)}",
        f"#define PB_N_DS {len(ds_rows)}",
        f"#define PB_N_PTR {len(ptr_rows)}",
        f"#define PB_N_TREE {len(tree_rows)}",
        f"#define PB_BLOCK_BYTES {len(blob)}",
        "#define PB_MAX 64",
        "static const struct pb_site pb_s0[PB_N_S0] = {",
        *s0_rows,
        "};",
        "static const struct pb_site pb_ds[PB_N_DS] = {",
        *ds_rows,
        "};",
        f"static const volatile u32 pb_ds_foff[PB_N_DS] = {{ {', '.join(ds_foff)} }};",
        "static const struct pb_ptr pb_ptr[PB_N_PTR] = {",
        *ptr_rows,
        "};",
        "static const struct pb_treev pb_trees[PB_N_TREE] = {",
        *tree_rows,
        "};",
        "static const u8 pb_block[PB_BLOCK_BYTES] = {",
        *blk_lines,
        "};",
        "",
    ])
    HEADER_OUT.write_text(header, encoding="utf8")


def main() -> int:
    ap = argparse.ArgumentParser(description="Build nrmenu_s3_v1 design JSON and PB_H header.")
    ap.add_argument("--appfw", type=Path, default=None, help="Optional unpacked A7S III 5.01 appFw.so path for byte verification")
    args = ap.parse_args()
    appfw_path = args.appfw or (Path(os.environ["A7S3_APPFW"]) if os.environ.get("A7S3_APPFW") else None)
    blob, sym = compile_block()
    verify_disjoint_from_existing_designs()
    verify_against_appfw(appfw_path)
    write_outputs(blob, sym)
    print(f"Wrote {DESIGN_OUT.relative_to(ROOT)} and {HEADER_OUT.relative_to(ROOT)} (block={len(blob)}B)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
