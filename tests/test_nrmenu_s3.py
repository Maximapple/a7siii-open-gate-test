"""Offline tests & Unicorn emulation for nrmenu_s3_v1 (A7S III 5.01 Video NR menu + Custom Key + 2560p playback).

OFFLINE-EMULATED ONLY — NOT YET RUN ON PHYSICAL HARDWARE.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
from pathlib import Path
import re
import struct
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
CT6 = ROOT / "windows/tools/camera_tests/CT6_memory_read_check"
DES = ROOT / "windows/tools/modding/designs"
DESIGN = DES / "nrmenu_s3_v1.json"
HEADER = CT6 / "helper/expected_pb_nrmenu_s3_v1.h"

sys.path.insert(0, str(CT6))
import s3_apply  # noqa: E402
import ct1_common as c  # noqa: E402
import s3_run  # noqa: E402

from elftools.elf.elffile import ELFFile  # noqa: E402
from unicorn import Uc, UC_ARCH_ARM64, UC_HOOK_CODE, UC_HOOK_INTR, UC_MODE_ARM  # noqa: E402
from unicorn.arm64_const import (  # noqa: E402
    UC_ARM64_REG_CPACR_EL1,
    UC_ARM64_REG_LR,
    UC_ARM64_REG_PC,
    UC_ARM64_REG_SP,
    UC_ARM64_REG_W0,
    UC_ARM64_REG_W1,
    UC_ARM64_REG_W2,
    UC_ARM64_REG_W3,
    UC_ARM64_REG_X0,
    UC_ARM64_REG_X1,
    UC_ARM64_REG_X2,
    UC_ARM64_REG_X3,
    UC_ARM64_REG_X4,
    UC_ARM64_REG_X5,
    UC_ARM64_REG_X8,
)

EXPECTED_APPFW_SHA256 = "eba89299273542e9de89d64f3bd380114b2b9df67a246a6927cd7a83f2043781"
EXPECTED_LIBOBJ_SHA256 = "5e1151d24be37ecc6281b207391e60a00de62941b3938979ddc70e8dd5638db9"
EXPECTED_HASHES = {
    "n36": ("libJit_s3_nrmenu36.so", "d9ef0c8e6548426694baaf5530017c9b5b76a8328237674c98c0ba8cd12597c2"),
    "n37": ("libJit_s3_nrmenu37.so", "d0247a82dcdb4eee8d6f5133576d7fd4f11896615e0237cf86f3770745f9a077"),
    "n38": ("libJit_s3_nrmenu38.so", "f58720303389f59a0af8f4fd61b61333f98ce5c82536e506a358426670225683"),
}

LINE_NRV = 0x0145F400
LINE_NRS = 0x01A47D00

# Verbatim stock 2560p classifier code slices from A7S III 5.01 appFw.so:
# - fn1_s1..fn1_s2: 0x2491af0..0x2491b20 (is_fhd, is_4k, is_mid_hi)
# - fn2: 0x2dbae50..0x2dbae9c (playback resolution classifier: 0,1,2=4k,3=hi)
STOCK_FN1 = (0x2491AF0, bytes.fromhex(
    "00e001511fdc1f71e0879f1ac0035fd6"
    "1fc02171e0179f1ac0035fd6"
    "00c42151e10982521f00016be0879f1ac0035fd6"
))
STOCK_FN2 = (0x2DBAE50, bytes.fromhex(
    "420200343ffc1d71e38680524080437a00008052a9010054"
    "5fbc2171e3df81522080437a2000805209010054"
    "5fc0217100e081522000407ae0079f1a00080011c0035fd6"
    "60008052c0035fd6"
))


def _align_up(v: int, a: int = 0x1000) -> int:
    return (v + a - 1) & ~(a - 1)


def _find_fw_file(env_name: str, rel_suffix: str) -> Path | None:
    if os.environ.get(env_name):
        p = Path(os.environ[env_name])
        return p if p.is_file() else None
    fw_root = os.environ.get("A7S3_FW_ROOT")
    if fw_root:
        p = Path(fw_root) / rel_suffix
        return p if p.is_file() else None
    return None


def _build_sparse_mem(design: dict) -> tuple[dict[int, bytearray], dict[int, int]]:
    """Build page-backed seg0/seg1 sparse maps from design + real appFw.so if available."""
    pages: dict[int, bytearray] = {}

    def put_bytes(va: int, data: bytes) -> None:
        for i, b in enumerate(data):
            pg = (va + i) & ~0xFFF
            if pg not in pages:
                pages[pg] = bytearray(0x1000)
            pages[pg][(va + i) & 0xFFF] = b

    for g in design["s0_guards"]:
        put_bytes(int(g["va"], 16), bytes.fromhex(g["bytes"]))
    for s in design["s0_patches"]:
        put_bytes(int(s["va"], 16), bytes.fromhex(s["old"]))
    for lb in design["label_slots"]:
        put_bytes(int(lb["va"], 16), bytes.fromhex(lb["old"]))
    for g in design["ds_guards"]:
        put_bytes(int(g["va"], 16), bytes.fromhex(g["bytes"]))
    for s in design["ds_patches"]:
        put_bytes(int(s["va"], 16), bytes.fromhex(s["old"]))

    ptr_targets: dict[int, int] = {}
    for ptr in design["pointers"]:
        va = int(ptr["va"], 16)
        ot = int(ptr["old_target"], 16)
        ptr_targets[va] = ot
        put_bytes(va, struct.pack("<Q", ot))

    # Populate leaf 0x43f +0x58 (rows pointer relocation target) to confirm it stays intact
    put_bytes(0x58744A8, struct.pack("<Q", 0x3F93F38))
    put_bytes(0x75AB078, b"\x00" * 0x40)
    return pages, ptr_targets


def _run_pb_elf(
    so_path: Path,
    pages: dict[int, bytearray],
    ptr_targets: dict[int, int],
    tree_vals: dict[int, int],
    extra_maps: dict[int, bytes] | None = None,
    *,
    fail_on_pwrite_idx: int | None = None,
) -> tuple[str, int]:
    """Run libJit_s3_nrmenu*.so in Unicorn AArch64 over sparse appFw.so pages."""
    raw = so_path.read_bytes()
    ef = ELFFile(io.BytesIO(raw))

    uc = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    uc.reg_write(UC_ARM64_REG_CPACR_EL1, 3 << 20)

    app_base = 0x10000000
    lib_base = 0x20000000
    tree_base = 0x30000000
    stack_base = 0x40000000
    halt_addr = 0x41000000
    mmap_next = [0x50000000]

    seg_lo = min(s["p_vaddr"] for s in ef.iter_segments() if s["p_type"] == "PT_LOAD")
    seg_hi = max(s["p_vaddr"] + s["p_memsz"] for s in ef.iter_segments() if s["p_type"] == "PT_LOAD")
    lib_map_lo = _align_up(lib_base + seg_lo) - (0x1000 if (lib_base + seg_lo) & 0xFFF else 0)
    lib_map_sz = _align_up(lib_base + seg_hi) - lib_map_lo
    uc.mem_map(lib_map_lo, lib_map_sz)
    for seg in ef.iter_segments():
        if seg["p_type"] == "PT_LOAD" and seg["p_filesz"]:
            uc.mem_write(lib_base + seg["p_vaddr"], seg.data())

    # Apply R_AARCH64_RELATIVE relocations inside the ELF under test
    relsec = ef.get_section_by_name(".rela.dyn")
    if relsec is not None:
        for rel in relsec.iter_relocations():
            if rel["r_info_type"] == 1027:
                uc.mem_write(lib_base + rel["r_offset"], struct.pack("<Q", lib_base + rel["r_addend"]))

    # Map every sparse page of simulated appFw.so, relocating in-image pointer slots by +app_base
    mapped_regions: list[tuple[int, int]] = []
    for pg in sorted(pages):
        addr = app_base + pg
        uc.mem_map(addr, 0x1000)
        uc.mem_write(addr, bytes(pages[pg]))
        mapped_regions.append((addr, addr + 0x1000))
    for va in ptr_targets:
        v = ptr_targets[va]
        uc.mem_write(app_base + va, struct.pack("<Q", app_base + v if v < app_base else v))
    if 0x5874000 in pages:
        (rows_v,) = struct.unpack("<Q", uc.mem_read(app_base + 0x58744A8, 8))
        if rows_v < app_base:
            uc.mem_write(app_base + 0x58744A8, struct.pack("<Q", app_base + rows_v))

    # Map red-black tree container nodes (tree 0x75ab078: +0x10 root -> 2 nodes)
    orig_tree_root = bytes(uc.mem_read(app_base + 0x75AB078 + 0x10, 8))
    uc.mem_map(tree_base, 0x2000)
    n0 = tree_base + 0x100
    n1 = tree_base + 0x200
    node_addrs = {0x21600D9: n0, 0x21600DA: n1}
    uc.mem_write(app_base + 0x75AB078 + 0x10, struct.pack("<Q", n0))
    uc.mem_write(n0, struct.pack("<QQQQII", 0, 0, 0, n1, 0x21600D9, tree_vals[0x21600D9]))
    uc.mem_write(n1, struct.pack("<QQQQII", 0, 0, 0, 0, 0x21600DA, tree_vals[0x21600DA]))
    mapped_regions.append((tree_base, tree_base + 0x2000))

    # Re-map any already-live PB_BLOCK pages passed from an earlier run
    if extra_maps:
        for m_addr, m_bytes in extra_maps.items():
            sz = _align_up(len(m_bytes))
            uc.mem_map(m_addr, sz)
            uc.mem_write(m_addr, m_bytes)
            mapped_regions.append((m_addr, m_addr + sz))
            if m_addr + sz >= mmap_next[0]:
                mmap_next[0] = m_addr + sz + 0x2000

    uc.mem_map(stack_base, 0x20000)
    uc.mem_map(halt_addr, 0x1000)
    uc.reg_write(UC_ARM64_REG_SP, stack_base + 0x18000)

    # Report both seg0 (foff=0) and seg1 (foff=0x5028000 -> RW_DELTA=0x10000) in /proc/self/maps
    maps_text = (
        f"{app_base:08x}-{app_base + 0x5030000:08x} r-xp 00000000 00:00 0 /vendor/lib/appFw.so\n"
        f"{app_base + 0x5038000:08x}-{app_base + 0x7600000:08x} rw-p 05028000 00:00 0 /vendor/lib/appFw.so\n"
        f"{lib_map_lo:08x}-{lib_map_lo + lib_map_sz:08x} r-xp 00000000 00:00 0 /tmp/jiritsu/libJit.so\n"
    ).encode("ascii")

    fds: dict[int, dict] = {}
    next_fd = [20]
    out_chunks: list[bytes] = []
    new_mmaps: list[tuple[int, int]] = []
    pwrite_count = [0]

    def _is_mapped(addr: int, n: int) -> bool:
        return any(lo <= addr and addr + n <= hi for lo, hi in mapped_regions)

    def _hook_intr(uc_, intno, _):
        if intno != 2:
            return
        nr = uc_.reg_read(UC_ARM64_REG_X8)
        x0, x1, x2, x3 = (uc_.reg_read(r) for r in (UC_ARM64_REG_X0, UC_ARM64_REG_X1, UC_ARM64_REG_X2, UC_ARM64_REG_X3))
        if nr == 56:
            raw_p = bytearray()
            while len(raw_p) < 256:
                b = bytes(uc_.mem_read(x1 + len(raw_p), 1))
                if b == b"\x00":
                    break
                raw_p.extend(b)
            path = raw_p.decode("latin1")
            if path in ("/proc/self/maps", "/proc/self/mem") or path.endswith("readcheck_result.txt"):
                fd = next_fd[0]
                next_fd[0] += 1
                fds[fd] = {"path": path, "pos": 0, "flags": x2}
                uc_.reg_write(UC_ARM64_REG_X0, fd)
            else:
                uc_.reg_write(UC_ARM64_REG_X0, (-2) & 0xFFFFFFFFFFFFFFFF)
        elif nr == 57:
            fds.pop(x0, None)
            uc_.reg_write(UC_ARM64_REG_X0, 0)
        elif nr == 63:
            info = fds.get(x0)
            if info and info["path"] == "/proc/self/maps":
                pos = info["pos"]
                chunk = maps_text[pos:pos + x2]
                uc_.mem_write(x1, chunk)
                info["pos"] += len(chunk)
                uc_.reg_write(UC_ARM64_REG_X0, len(chunk))
            else:
                uc_.reg_write(UC_ARM64_REG_X0, 0)
        elif nr == 64:
            data = bytes(uc_.mem_read(x1, x2))
            if x0 in (1, 2) or (x0 in fds and fds[x0]["path"].endswith("readcheck_result.txt")):
                out_chunks.append(data)
            uc_.reg_write(UC_ARM64_REG_X0, x2)
        elif nr == 67:  # pread64
            if x0 in fds and fds[x0]["path"] == "/proc/self/mem" and _is_mapped(x3, x2):
                uc_.mem_write(x1, bytes(uc_.mem_read(x3, x2)))
                uc_.reg_write(UC_ARM64_REG_X0, x2)
            else:
                uc_.reg_write(UC_ARM64_REG_X0, (-14) & 0xFFFFFFFFFFFFFFFF)
        elif nr == 68:  # pwrite64
            if x0 in fds and fds[x0]["path"] == "/proc/self/mem" and (fds[x0]["flags"] & 3) != 0 and _is_mapped(x3, x2):
                pwrite_count[0] += 1
                if fail_on_pwrite_idx is not None and pwrite_count[0] == fail_on_pwrite_idx:
                    uc_.reg_write(UC_ARM64_REG_X0, (-14) & 0xFFFFFFFFFFFFFFFF)
                else:
                    uc_.mem_write(x3, bytes(uc_.mem_read(x1, x2)))
                    uc_.reg_write(UC_ARM64_REG_X0, x2)
            else:
                uc_.reg_write(UC_ARM64_REG_X0, (-1) & 0xFFFFFFFFFFFFFFFF)
        elif nr == 222:  # mmap
            sz = _align_up(x1 or 0x1000)
            addr = mmap_next[0]
            mmap_next[0] += sz + 0x1000
            uc_.mem_map(addr, sz)
            mapped_regions.append((addr, addr + sz))
            new_mmaps.append((addr, sz))
            uc_.reg_write(UC_ARM64_REG_X0, addr)
        elif nr == 215:
            uc_.reg_write(UC_ARM64_REG_X0, 0)
        elif nr in (48, 83, 175, 178):
            uc_.reg_write(UC_ARM64_REG_X0, 0 if nr == 175 else 1000 if nr == 178 else (-2 & 0xFFFFFFFFFFFFFFFF))
        elif nr in (93, 94):
            uc_.emu_stop()
        else:
            uc_.reg_write(UC_ARM64_REG_X0, (-38) & 0xFFFFFFFFFFFFFFFF)

    uc.hook_add(UC_HOOK_INTR, _hook_intr)

    init_arr = ef.get_section_by_name(".init_array")
    assert init_arr is not None
    (init_fn,) = struct.unpack("<Q", uc.mem_read(lib_base + init_arr["sh_addr"], 8))
    uc.reg_write(UC_ARM64_REG_LR, halt_addr)
    uc.emu_start(init_fn, halt_addr, count=10_000_000)

    for pg in pages:
        pages[pg][:] = bytes(uc.mem_read(app_base + pg, 0x1000))
    for va in ptr_targets:
        pg = va & ~0xFFF
        if pg in pages:
            (v,) = struct.unpack_from("<Q", pages[pg], va & 0xFFF)
            if app_base <= v < app_base + 0x10000000:
                struct.pack_into("<Q", pages[pg], va & 0xFFF, v - app_base)
    if 0x5874000 in pages:
        (rows_v,) = struct.unpack_from("<Q", pages[0x5874000], 0x4A8)
        if app_base <= rows_v < app_base + 0x10000000:
            struct.pack_into("<Q", pages[0x5874000], 0x4A8, rows_v - app_base)
    if 0x75AB000 in pages:
        pages[0x75AB000][0x88:0x90] = orig_tree_root
    for va in list(ptr_targets):
        (val,) = struct.unpack("<Q", uc.mem_read(app_base + va, 8))
        ptr_targets[va] = (val - app_base) if app_base <= val < app_base + 0x10000000 else val
    for k in (0x21600D9, 0x21600DA):
        (tree_vals[k],) = struct.unpack("<I", uc.mem_read(node_addrs[k] + 0x24, 4))
    if extra_maps is not None:
        for addr, sz in new_mmaps:
            extra_maps[addr] = bytes(uc.mem_read(addr, sz))

    return b"".join(out_chunks).decode("utf8", "replace"), 0


class NrMenuS3DesignAndWiringTest(unittest.TestCase):
    def test_libraries_are_pinned_standalone_and_under_size_limit(self):
        self.assertEqual(len(set(s3_run.LEVELS.values())), len(s3_run.LEVELS))
        self.assertEqual(s3_run.LEVELS["n36"], 8436)
        self.assertEqual(s3_run.LEVELS["n37"], 8437)
        self.assertEqual(s3_run.LEVELS["n38"], 8438)
        for step, (name, want_sha) in EXPECTED_HASHES.items():
            pin_name, pin_sha, _ = s3_run.WRITE_STEPS[step]
            self.assertEqual(pin_name, name)
            self.assertEqual(pin_sha, want_sha)
            raw = (s3_run.S3 / name).read_bytes()
            self.assertLessEqual(len(raw), 65520, name)
            self.assertEqual(c.sha256(raw), want_sha, name)
            ef = ELFFile(io.BytesIO(raw))
            dyn = ef.get_section_by_name(".dynamic")
            needed = [t.needed for t in dyn.iter_tags() if t.entry.d_tag == "DT_NEEDED"] if dyn else []
            self.assertEqual(needed, [], name)

    def test_design_header_sync_and_no_forbidden_refs(self):
        design = json.loads(DESIGN.read_text(encoding="utf8"))
        text = HEADER.read_text(encoding="utf8")
        self.assertIn('#define PB_DESIGN "nrmenu_s3_v1"', text)
        self.assertFalse(design["persistent_writes"])
        block = bytes.fromhex(design["block"]["image"])
        self.assertEqual(hashlib.sha256(block).hexdigest(), design["block"]["sha256"])
        body = re.search(r"pb_block\[PB_BLOCK_BYTES\] = \{(.*?)\n\};", text, re.S).group(1)
        self.assertEqual(bytes(int(x, 16) for x in re.findall(r"0x([0-9a-f]{2})", body)), block)
        for addr in (0x01C802BC, 0x01C94D74):
            self.assertNotIn(addr.to_bytes(4, "little"), block, hex(addr))
        for bad_s in (b"/dev/pcidma", b"/setting/mode", b"ld.so.preload"):
            self.assertNotIn(bad_s, block, bad_s)

    def test_disjoint_from_all_appfw_designs(self):
        nr = json.loads(DESIGN.read_text(encoding="utf8"))
        ours = []
        for k in ("s0_patches", "ds_patches"):
            for it in nr[k]:
                off = int(it["file_off"], 16)
                ours.append((off, off + len(bytes.fromhex(it["old"])), it["va"]))
        for it in nr["label_slots"]:
            off = int(it["file_off"], 16)
            ours.append((off, off + 4, it["va"]))
        for ptr in nr["pointers"]:
            off = int(ptr["file_off"], 16)
            ours.append((off, off + 8, ptr["va"]))
        for jp in sorted(DES.glob("*.json")):
            if jp.name == DESIGN.name:
                continue
            doc = json.loads(jp.read_text(encoding="utf8"))
            if (doc.get("library") or doc.get("target_library")) != "appFw.so":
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
                    self.assertFalse(os_ < xe and xs < oe, f"{ova} overlaps {jp.name} {xva}")

    def test_s3_apply_plans_launchers_and_ui(self):
        self.assertEqual(s3_apply.STEPS["nrmenu-check"], ("n36",))
        self.assertEqual(s3_apply.STEPS["nrmenu"], ("n36", "n37"))
        self.assertEqual(s3_apply.STEPS["nrmenu-putback"], ("n38",))
        self.assertEqual(s3_apply.plan_for(s3_apply.STEPS["nrmenu"], True), ("n36", "n37"))
        self.assertEqual(s3_apply.plan_for(s3_apply.STEPS["apply"] + ("n36", "n37"), True)[0], "check")
        for name in ("nrmenu_check", "nrmenu_apply", "nrmenu_putback"):
            cmd_p = ROOT / "macos" / f"{name}.command"
            self.assertTrue(cmd_p.is_file(), name)
            self.assertTrue(os.access(cmd_p, os.X_OK), name)
            self.assertTrue((ROOT / "windows" / f"{name}.cmd").is_file(), name)
        ui = json.loads((ROOT / "desktop/kit_options.json").read_text(encoding="utf8"))
        self.assertIn(("nrmenu-check",), [tuple(a["args"]) for a in ui["actions"]])
        self.assertIn(("nrmenu",), [tuple(a["args"]) for a in ui["actions"]])
        self.assertIn(("nrmenu-putback",), [tuple(a["args"]) for a in ui["actions"]])
        self.assertIn(("--nr-menu",), [tuple(b["args"]) for b in ui["boxes"]])
        self.assertIn("--nr-menu", ui["extra"])
        r = subprocess.run([sys.executable, "-I", "-B", str(CT6 / "s3_apply.py"), "nrmenu", "--selftest"],
                           capture_output=True, text=True, check=False)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("every check passed", r.stdout)
        for cli in (["nrmenu-check", "--dry-run"], ["nrmenu-putback", "--dry-run"], ["apply", "--nr-menu", "--dry-run"], ["putback", "--nr-menu", "--dry-run"]):
            dr = subprocess.run([sys.executable, "-I", "-B", str(CT6 / "s3_apply.py"), *cli],
                                capture_output=True, text=True, check=False)
            self.assertEqual(dr.returncode, 0, dr.stdout + dr.stderr)


class NrMenuS3BlockAndHelperEmulationTest(unittest.TestCase):
    def test_pb_block_async_get_dma_commit_and_labels(self):
        design = json.loads(DESIGN.read_text(encoding="utf8"))
        blob = bytes.fromhex(design["block"]["image"])
        entries = {k: int(v, 16) for k, v in design["block"]["entries"].items()}

        uc = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
        uc.reg_write(UC_ARM64_REG_CPACR_EL1, 3 << 20)

        code_base = 0x20000000
        data_base = 0x20020000
        app_base = 0x10000000
        libobj_base = 0x30000000
        stubs_base = 0x21000000
        stack_base = 0x22000000
        halt_addr = 0x23000000
        dmm_phys = 0x410000000

        for addr, sz in (
            (code_base, 0x10000), (data_base, 0x2000), (stubs_base, 0x4000),
            (stack_base, 0x10000), (halt_addr, 0x1000), (libobj_base, 0x300000),
        ):
            uc.mem_map(addr, sz)
        uc.mem_map(app_base + 0x16D8000, 0x2000)
        uc.mem_map(app_base + 0x28B0000, 0x2000)
        uc.mem_map(app_base + 0x3F93000, 0x2000)
        uc.mem_map(app_base + 0x5874000, 0x1000)
        uc.mem_map(dmm_phys, 0x2000)

        uc.mem_write(code_base, blob)
        uc.mem_write(code_base + 8, struct.pack("<QQ", app_base, data_base))

        # Populate stock row label slots + verify leaf 0x43f (0x5874450) text/help remain untouched
        for lb in design["label_slots"]:
            uc.mem_write(app_base + int(lb["va"], 16), bytes.fromhex(lb["old"]))
        leaf_text_va = app_base + 0x5874450
        leaf_help_va = app_base + 0x587445C
        uc.mem_write(leaf_text_va, struct.pack("<I", 0x021C63DB))
        uc.mem_write(leaf_help_va, struct.pack("<I", 0x021C63CC))

        # Verify against real libObj.so if available, and populate guard instructions
        g_inst = [0xD0000B00, 0xF940B000, 0xF100001F, 0xD0000B00, 0x9105A000, 0x9A9F1000, 0xD65F03C0]
        g_mktext = [0xA9BB7BFD, 0x910003FD, 0xA90153F3, 0xAA0003F4, 0xAA0103E0, 0xA9025BF5, 0xAA0103F5, 0xAA0203F6]
        libobj_p = _find_fw_file("A7S3_LIBOBJ", "nflasha15_unpacked/lib/libObj.so")
        if libobj_p is not None:
            libobj_raw = libobj_p.read_bytes()
            self.assertEqual(c.sha256(libobj_raw), EXPECTED_LIBOBJ_SHA256)
            self.assertEqual(libobj_raw[0x170B60:0x170B60 + 28], struct.pack("<7I", *g_inst))
            self.assertEqual(libobj_raw[0x1200F0:0x1200F0 + 32], struct.pack("<8I", *g_mktext))

        uc.mem_write(libobj_base + 0x170B60, struct.pack("<7I", *g_inst))
        uc.mem_write(libobj_base + 0x1200F0, struct.pack("<8I", *g_mktext))
        impl_addr, table_addr = stubs_base + 0x2000, stubs_base + 0x2400
        uc.mem_write(libobj_base + 0x2D2160, struct.pack("<Q", impl_addr))
        uc.mem_write(impl_addr + 0x20, struct.pack("<Q", table_addr))

        stub_alloc = stubs_base + 0x300
        stub_free = stubs_base + 0x400
        stub_xfer = stubs_base + 0x500
        stub_mktext = libobj_base + 0x1200F0
        RET = b"\xc0\x03\x5f\xd6"
        for sa in (stub_alloc, stub_free, stub_xfer, app_base + 0x16D8D60, app_base + 0x28B0D78):
            uc.mem_write(sa, RET)

        sysmode_slot = stubs_base + 0x1000
        sysmode_val = [2]
        sysmode_null = [False]
        cp_lines = {LINE_NRV: bytearray(64), LINE_NRS: bytearray(64)}
        calls = {"alloc": 0, "free": 0, "xfer": 0, "mktext": 0}
        mktext_ids = iter(range(0x01000100, 0x01000200))

        def _hook_code(uc_, addr, _size, _):
            if addr == app_base + 0x16D8D60:  # dlsym
                np = uc_.reg_read(UC_ARM64_REG_X1)
                raw_n = bytes(uc_.mem_read(np, 64)).split(b"\x00", 1)[0].decode("ascii")
                sym_map = {
                    "_ZN2ux6resmgr15ResourceManager15sys_getInstanceEv": libobj_base + 0x170B60,
                    "_Z9dmm_allocjPj": stub_alloc,
                    "_Z8dmm_freej": stub_free,
                    "sen_dma_transfer": stub_xfer,
                }
                uc_.reg_write(UC_ARM64_REG_X0, sym_map.get(raw_n, 0))
            elif addr == app_base + 0x28B0D78:  # system_mode() -> u32*
                if sysmode_null[0]:
                    uc_.reg_write(UC_ARM64_REG_X0, 0)
                else:
                    uc_.mem_write(sysmode_slot, struct.pack("<I", sysmode_val[0]))
                    uc_.reg_write(UC_ARM64_REG_X0, sysmode_slot)
            elif addr == stub_mktext:
                calls["mktext"] += 1
                uc_.reg_write(UC_ARM64_REG_X0, next(mktext_ids))
                uc_.reg_write(UC_ARM64_REG_PC, uc_.reg_read(UC_ARM64_REG_LR))
            elif addr == stub_alloc:
                calls["alloc"] += 1
                hp = uc_.reg_read(UC_ARM64_REG_X1)
                uc_.mem_write(hp, struct.pack("<I", 0xCAFE))
                uc_.reg_write(UC_ARM64_REG_X0, dmm_phys)
            elif addr == stub_free:
                calls["free"] += 1
                uc_.reg_write(UC_ARM64_REG_X0, 0)
            elif addr == stub_xfer:
                calls["xfer"] += 1
                d = uc_.reg_read(UC_ARM64_REG_W0)
                src = uc_.reg_read(UC_ARM64_REG_X1)
                dst = uc_.reg_read(UC_ARM64_REG_X2)
                ln = uc_.reg_read(UC_ARM64_REG_W3)
                if d == 0 and src in cp_lines:
                    uc_.mem_write(dst, bytes(cp_lines[src][:ln]))
                    uc_.reg_write(UC_ARM64_REG_X0, 0)
                elif d == 1 and dst in cp_lines:
                    cp_lines[dst][:ln] = bytes(uc_.mem_read(src, ln))
                    uc_.reg_write(UC_ARM64_REG_X0, 0)
                else:
                    uc_.reg_write(UC_ARM64_REG_X0, 1)

        fds: dict[int, tuple[str, int]] = {}
        nfd = [30]

        def _hook_intr(uc_, intno, _):
            if intno != 2:
                return
            nr = uc_.reg_read(UC_ARM64_REG_X8)
            x0, x1, x2, x3 = (uc_.reg_read(r) for r in (UC_ARM64_REG_X0, UC_ARM64_REG_X1, UC_ARM64_REG_X2, UC_ARM64_REG_X3))
            if nr == 56:
                raw_p = bytes(uc_.mem_read(x1, 32)).split(b"\x00", 1)[0].decode("ascii")
                fd = nfd[0]
                nfd[0] += 1
                fds[fd] = (raw_p, x2)
                uc_.reg_write(UC_ARM64_REG_X0, fd)
            elif nr == 57:
                fds.pop(x0, None)
                uc_.reg_write(UC_ARM64_REG_X0, 0)
            elif nr == 68:
                data = bytes(uc_.mem_read(x1, x2))
                uc_.mem_write(x3, data)
                uc_.reg_write(UC_ARM64_REG_X0, len(data))
            elif nr == 222:
                uc_.reg_write(UC_ARM64_REG_X0, uc_.reg_read(UC_ARM64_REG_X5))
            elif nr == 215:
                uc_.reg_write(UC_ARM64_REG_X0, 0)

        uc.hook_add(UC_HOOK_CODE, _hook_code)
        uc.hook_add(UC_HOOK_INTR, _hook_intr)

        def call(name: str, arg0: int = 0) -> int:
            uc.reg_write(UC_ARM64_REG_SP, stack_base + 0xF000)
            uc.reg_write(UC_ARM64_REG_X0, arg0)
            uc.reg_write(UC_ARM64_REG_LR, halt_addr)
            uc.emu_start(code_base + entries[name], halt_addr, count=200_000)
            return uc.reg_read(UC_ARM64_REG_W0)

        # 1. Null sysmode() safe; nr_avail & nr_get do ZERO DMA / DMM calls
        sysmode_null[0] = True
        self.assertEqual(call("nr_avail"), 1)
        self.assertEqual(calls["mktext"], 5)
        self.assertEqual((calls["alloc"], calls["xfer"]), (0, 0))
        sysmode_null[0] = False

        sysmode_val[0] = 2
        self.assertEqual(call("nr_avail"), 0)
        self.assertEqual(call("nr_cond"), 1)
        self.assertEqual(call("nr_get"), 0)
        self.assertEqual((calls["alloc"], calls["xfer"]), (0, 0))

        sysmode_val[0] = 5  # playback -> disabled (1)
        self.assertEqual(call("nr_avail"), 1)
        self.assertEqual(calls["mktext"], 5)
        for lb in design["label_slots"]:
            (v,) = struct.unpack("<I", uc.mem_read(app_base + int(lb["va"], 16), 4))
            self.assertEqual(v >> 24, 1, lb["note"])
        self.assertEqual(struct.unpack("<I", uc.mem_read(leaf_text_va, 4))[0], 0x021C63DB)
        self.assertEqual(struct.unpack("<I", uc.mem_read(leaf_help_va, 4))[0], 0x021C63CC)

        # 2. Cycle all 5 states: set preview -> commit DMA -> cached async nr_get() with 0 DMA
        sysmode_val[0] = 2
        expected = [
            (0xCCE, 0, 0x00000000, 0x00000000),
            (0xCCF, 1, 0x00000100, 0x00000100),
            (0xCD0, 2, 0x00000100, 0x01000100),
            (0xCD1, 3, 0x00000100, 0x00000000),
            (0xCD2, 4, 0x00000000, 0x00000100),
        ]
        for alias, state, want_nrv, want_nrs in expected:
            call("nr_set", state)
            self.assertEqual(call("nr_get"), state)
            self.assertEqual(call("nr_commit", alias), 1)
            self.assertEqual(struct.unpack_from("<I", cp_lines[LINE_NRV], 7 * 4)[0], want_nrv)
            self.assertEqual(struct.unpack_from("<I", cp_lines[LINE_NRS], 14 * 4)[0], want_nrs)
            a0, x0 = calls["alloc"], calls["xfer"]
            self.assertEqual(call("nr_get"), state)
            self.assertEqual((calls["alloc"], calls["xfer"]), (a0, x0))

        self.assertEqual(calls["alloc"], calls["free"])

        # 3. Adjacent-word guard refusal: buf[8] non-zero on LINE_NRV rejects write safely
        struct.pack_into("<I", cp_lines[LINE_NRV], 8 * 4, 0xDEADBEEF)
        prev_nrs = struct.unpack_from("<I", cp_lines[LINE_NRS], 14 * 4)[0]
        self.assertEqual(call("nr_commit", 0xCCE), 0)
        self.assertEqual(struct.unpack_from("<I", cp_lines[LINE_NRS], 14 * 4)[0], prev_nrs)
        self.assertEqual(call("nr_get"), 4)

    def test_2560p_playback_classifier_stock_vs_patched(self):
        design = json.loads(DESIGN.read_text(encoding="utf8"))
        appfw_p = _find_fw_file("A7S3_APPFW", "nflasha15_unpacked/lib/appFw.so")
        raw_fw = appfw_p.read_bytes() if appfw_p is not None else None
        if raw_fw is not None:
            self.assertEqual(c.sha256(raw_fw), EXPECTED_APPFW_SHA256)
            for off, blob in (STOCK_FN1, STOCK_FN2):
                self.assertEqual(raw_fw[off:off + len(blob)], blob)

        def eval_classifier(patched: bool) -> dict[tuple[int, int], tuple[int, int, int]]:
            uc = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
            base = 0x10000000
            halt = 0x18000000
            uc.mem_map(base + 0x2491000, 0x1000)
            uc.mem_map(base + 0x2DBA000, 0x1000)
            uc.mem_map(halt, 0x1000)
            for off, blob in (STOCK_FN1, STOCK_FN2):
                uc.mem_write(base + off, blob)
            if patched:
                for p in design["s0_patches"]:
                    va = int(p["va"], 16)
                    if (0x2491AF0 <= va < 0x2491B20) or (0x2DBAE50 <= va < 0x2DBAE9C):
                        uc.mem_write(base + va, bytes.fromhex(p["new"]))

            res = {}
            for w, h in ((3840, 2160), (3840, 2560), (4224, 2816), (7680, 4320), (1920, 1080), (4096, 2160)):
                uc.reg_write(UC_ARM64_REG_W0, h)
                uc.reg_write(UC_ARM64_REG_LR, halt)
                uc.emu_start(base + 0x2491B00, halt, count=1000)
                is_4k = uc.reg_read(UC_ARM64_REG_W0)

                uc.reg_write(UC_ARM64_REG_W0, h)
                uc.reg_write(UC_ARM64_REG_LR, halt)
                uc.emu_start(base + 0x2491B0C, halt, count=1000)
                is_above_4k = uc.reg_read(UC_ARM64_REG_W0)

                uc.reg_write(UC_ARM64_REG_X0, 0)
                uc.reg_write(UC_ARM64_REG_W1, w)
                uc.reg_write(UC_ARM64_REG_W2, h)
                uc.reg_write(UC_ARM64_REG_LR, halt)
                uc.emu_start(base + 0x2DBAE50, halt, count=1000)
                cls = uc.reg_read(UC_ARM64_REG_W0)
                res[(w, h)] = (is_4k, is_above_4k, cls)
            return res

        stock = eval_classifier(False)
        self.assertEqual(stock[(3840, 2160)], (1, 0, 2))
        self.assertEqual(stock[(3840, 2560)], (0, 1, 3))
        self.assertEqual(stock[(4224, 2816)], (0, 1, 3))
        self.assertEqual(stock[(7680, 4320)], (0, 1, 3))
        self.assertEqual(stock[(1920, 1080)], (0, 0, 1))

        patched = eval_classifier(True)
        self.assertEqual(patched[(3840, 2160)], (1, 0, 2))
        self.assertEqual(patched[(3840, 2560)], (1, 0, 2))
        self.assertEqual(patched[(4224, 2816)], (0, 1, 3))
        self.assertEqual(patched[(7680, 4320)], (0, 1, 3))
        self.assertEqual(patched[(1920, 1080)], (0, 0, 1))
        self.assertEqual(patched[(4096, 2160)], (1, 0, 3))

    def test_pb_helper_lifecycle_refusals_and_rollback(self):
        design = json.loads(DESIGN.read_text(encoding="utf8"))
        pages, ptr_targets = _build_sparse_mem(design)

        # If real appFw.so is present, verify every sparse page byte-for-byte against the firmware image!
        appfw_p = _find_fw_file("A7S3_APPFW", "nflasha15_unpacked/lib/appFw.so")
        if appfw_p is not None:
            raw_fw = appfw_p.read_bytes()
            self.assertEqual(c.sha256(raw_fw), EXPECTED_APPFW_SHA256)
            for pg in sorted(pages):
                foff = pg - 0x10000 if pg >= 0x5038000 else pg
                if foff < len(raw_fw):
                    chunk = raw_fw[foff:foff + 0x1000]
                    pages[pg][:len(chunk)] = chunk
            pages[0x75AB000][0x78:0xB8] = b"\x00" * 0x40

        tree_vals = {0x21600D9: 119, 0x21600DA: 119}
        n36 = s3_run.S3 / s3_run.WRITE_STEPS["n36"][0]
        n37 = s3_run.S3 / s3_run.WRITE_STEPS["n37"][0]
        n38 = s3_run.S3 / s3_run.WRITE_STEPS["n38"][0]

        def clone_pages(src: dict[int, bytearray]) -> dict[int, bytearray]:
            return {k: bytearray(v) for k, v in src.items()}

        orig_pages = clone_pages(pages)

        # 1. Stock check -> READY
        out, _ = _run_pb_elf(n36, clone_pages(pages), dict(ptr_targets), dict(tree_vals))
        self.assertIn("verdict: READY", out, out)

        # 2. Corrupted seg0 guard -> n37 refuses without touching sites or trees
        bad_pages = clone_pages(pages)
        bad_pages[0x3E9F000][0x8F4] ^= 0xFF
        ref_ptrs, ref_tree = dict(ptr_targets), dict(tree_vals)
        out, _ = _run_pb_elf(n37, bad_pages, ref_ptrs, ref_tree)
        self.assertIn("refused", out, out)
        self.assertEqual(ref_ptrs, ptr_targets)
        self.assertEqual(ref_tree, tree_vals)

        # 3. Corrupted tree node value -> OTHER -> n37 refuses
        ref_ptrs, bad_tree = dict(ptr_targets), {0x21600D9: 999, 0x21600DA: 119}
        out, _ = _run_pb_elf(n37, clone_pages(pages), ref_ptrs, bad_tree)
        self.assertIn("refused", out, out)
        self.assertEqual(ref_ptrs, ptr_targets)

        # 4. Simulated write fault mid-n37 -> atomic rollback restores all mutated sites
        rb_pages = clone_pages(pages)
        rb_ptrs, rb_tree = dict(ptr_targets), dict(tree_vals)
        out, _ = _run_pb_elf(n37, rb_pages, rb_ptrs, rb_tree, fail_on_pwrite_idx=18)
        self.assertIn("NOT DONE", out, out)
        self.assertEqual(rb_pages, orig_pages)
        self.assertEqual(rb_ptrs, ptr_targets)
        self.assertEqual(rb_tree, {0x21600D9: 119, 0x21600DA: 119})

        # 5. Clean apply -> DONE; block mapped + all seg0/ds/ptr/tree patched
        live_maps: dict[int, bytes] = {}
        out, _ = _run_pb_elf(n37, pages, ptr_targets, tree_vals, live_maps)
        self.assertIn("DONE: every site holds the target bytes", out, out)
        self.assertEqual(tree_vals, {0x21600D9: 1068, 0x21600DA: 1068})
        self.assertGreater(len(live_maps), 0)

        # 6. Idempotent re-apply -> NOTHING TO DO; check -> APPLIED (with runtime M-labels)
        for idx, lb in enumerate(design["label_slots"]):
            va = int(lb["va"], 16)
            pages[va & ~0xFFF][va & 0xFFF : (va & 0xFFF) + 4] = struct.pack("<I", 0x01000100 + idx)
        out, _ = _run_pb_elf(n36, clone_pages(pages), dict(ptr_targets), dict(tree_vals), dict(live_maps))
        self.assertIn("verdict: APPLIED", out, out)
        out, _ = _run_pb_elf(n37, clone_pages(pages), dict(ptr_targets), dict(tree_vals), dict(live_maps))
        self.assertIn("NOTHING TO DO", out, out)

        # 7. Putback -> DONE; restores all sites AND runtime M-labels back to exact stock bytes
        out, _ = _run_pb_elf(n38, pages, ptr_targets, tree_vals, live_maps)
        self.assertIn("DONE: every site holds the target bytes (put back)", out, out)
        self.assertEqual(pages, orig_pages)
        self.assertEqual(tree_vals, {0x21600D9: 119, 0x21600DA: 119})

        # 8. Post-putback check -> READY, post-putback n38 -> NOTHING TO DO
        out, _ = _run_pb_elf(n36, clone_pages(pages), dict(ptr_targets), dict(tree_vals), dict(live_maps))
        self.assertIn("verdict: READY", out, out)
        out, _ = _run_pb_elf(n38, clone_pages(pages), dict(ptr_targets), dict(tree_vals), dict(live_maps))
        self.assertIn("NOTHING TO DO", out, out)
