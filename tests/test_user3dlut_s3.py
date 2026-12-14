# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
"""Gate tests for A7S III 5.01 Native 17^3 User 3D-LUT (OFFLINE-EMULATED ONLY — not yet tested on physical hardware)."""
from __future__ import annotations

import hashlib
import io
import json
import os
import struct
import subprocess
import sys
import unittest
from pathlib import Path

from elftools.elf.elffile import ELFFile
from unicorn import UC_ARCH_ARM64, UC_HOOK_INTR, UC_MODE_ARM, Uc
from unicorn.arm64_const import *

ROOT = Path(__file__).resolve().parents[1]
CT6 = ROOT / "windows" / "tools" / "camera_tests" / "CT6_memory_read_check"
HELPER = CT6 / "helper_s3"
CONTRIB = ROOT / "contrib" / "a7siii" / "user3dlut"

sys.path.insert(0, str(CT6))
import s3_run  # noqa: E402

APPFW_BASE = 0x7F00000000
RX_END = 0x0502835F
RW_OFF = 0x05028800
RW_START = 0x05038800
BSS_END = 0x08ECD320
STUB = 0x016D9100
HOOK_VA = 0x016D9108
STUB_GOT = 0x059A3E60
THREAD_RET = 0x035B5D54
PAGESIZE = 4096


class SyntheticAppFw:
    def __init__(self, designs: list[dict]):
        self.pages: dict[int, bytearray] = {}
        self.maps_text = (
            f"{APPFW_BASE:010x}-{APPFW_BASE + RX_END:010x} r-xp 00000000 fd:00 1 /usr/lib/appFw.so\n"
            f"{APPFW_BASE + RW_START:010x}-{APPFW_BASE + BSS_END:010x} rw-p 05028800 fd:00 1 /usr/lib/appFw.so\n"
        )
        for d in designs:
            for s in d["sites"]:
                va = int(s["off"], 16)
                raw_b = bytes.fromhex(s["stock"])
                if s.get("reloc"):
                    val = struct.unpack("<Q", raw_b)[0] + APPFW_BASE
                    raw_b = struct.pack("<Q", val)
                assert self.write(APPFW_BASE + va, raw_b), f"unmapped {va:#x}"

    def _page(self, pa: int) -> bytearray | None:
        if pa in self.pages:
            return self.pages[pa]
        va = pa - APPFW_BASE
        if not ((0 <= va < RX_END) or (RW_START <= va < BSS_END)):
            return None
        self.pages[pa] = bytearray(PAGESIZE)
        return self.pages[pa]

    def read(self, addr: int, n: int) -> bytes | None:
        out = bytearray()
        while n > 0:
            pa, po = addr & ~(PAGESIZE - 1), addr & (PAGESIZE - 1)
            pg = self._page(pa)
            if pg is None:
                return None
            k = min(n, PAGESIZE - po)
            out.extend(pg[po:po + k])
            addr += k
            n -= k
        return bytes(out)

    def write(self, addr: int, data: bytes) -> bool:
        i = 0
        while i < len(data):
            pa, po = (addr + i) & ~(PAGESIZE - 1), (addr + i) & (PAGESIZE - 1)
            pg = self._page(pa)
            if pg is None:
                return False
            k = min(len(data) - i, PAGESIZE - po)
            pg[po:po + k] = data[i:i + k]
            i += k
        return True


def _run_pb(so_path: Path, proc: SyntheticAppFw) -> tuple[str, list[tuple[int, int]]]:
    raw_so = so_path.read_bytes()
    elf = ELFFile(io.BytesIO(raw_so))
    uc = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    SO_BASE, STACK_TOP, SENTINEL = 0x10000000, 0x20000000, 0x100FFFF0
    uc.mem_map(SO_BASE, 0x100000)
    uc.mem_map(STACK_TOP - 0x40000, 0x40000)
    for seg in elf.iter_segments():
        if seg["p_type"] == "PT_LOAD":
            uc.mem_write(SO_BASE + seg["p_vaddr"], raw_so[seg["p_offset"]:seg["p_offset"] + seg["p_filesz"]])
    rela = elf.get_section_by_name(".rela.dyn")
    if rela is not None:
        for rel in rela.iter_relocations():
            if rel["r_info_type"] == 1027:
                uc.mem_write(SO_BASE + rel["r_offset"], struct.pack("<Q", SO_BASE + rel["r_addend"]))
    init_arr = elf.get_section_by_name(".init_array")
    ctors = [
        struct.unpack("<Q", uc.mem_read(SO_BASE + off, 8))[0]
        for off in range(init_arr["sh_addr"], init_arr["sh_addr"] + init_arr.data_size, 8)
    ]

    fds, next_fd, out, pw = {}, 10, bytearray(), []

    def rd_cstr(ptr: int) -> str:
        buf = bytearray()
        while True:
            b = uc.mem_read(ptr + len(buf), 1)[0]
            if b == 0:
                return buf.decode("utf8", "replace")
            buf.append(b)

    def on_intr(u, intno, _):
        nonlocal next_fd
        if intno != 2:
            return
        nr = u.reg_read(UC_ARM64_REG_X8)
        a0, a1, a2, a3 = (
            u.reg_read(UC_ARM64_REG_X0), u.reg_read(UC_ARM64_REG_X1),
            u.reg_read(UC_ARM64_REG_X2), u.reg_read(UC_ARM64_REG_X3),
        )
        ret = 0
        if nr == 56:
            p = rd_cstr(a1)
            fd = next_fd
            next_fd += 1
            if p == "/proc/self/maps":
                fds[fd] = (proc.maps_text.encode("utf8"), 0)
            else:
                fds[fd] = (b"", 0)
            ret = fd
        elif nr == 57:
            fds.pop(a0, None)
        elif nr == 63:
            src, pos = fds.get(a0, (b"", 0))
            ch = src[pos:pos + a2]
            u.mem_write(a1, ch)
            fds[a0] = (src, pos + len(ch))
            ret = len(ch)
        elif nr == 64:
            out.extend(uc.mem_read(a1, a2))
            ret = a2
        elif nr == 67:
            d = proc.read(a3, a2)
            if d is None:
                ret = -14
            else:
                u.mem_write(a1, d)
                ret = len(d)
        elif nr == 68:
            b = bytes(uc.mem_read(a1, a2))
            ok = proc.write(a3, b)
            pw.append((a3 - APPFW_BASE, len(b)))
            ret = len(b) if ok else -14
        u.reg_write(UC_ARM64_REG_X0, ret & 0xFFFFFFFFFFFFFFFF)

    uc.hook_add(UC_HOOK_INTR, on_intr)
    for fn in ctors:
        uc.reg_write(UC_ARM64_REG_SP, STACK_TOP - 64)
        uc.reg_write(UC_ARM64_REG_X30, SENTINEL)
        uc.emu_start(fn, SENTINEL, count=2_000_000)
    return out.decode("latin1"), pw


class TestUser3DLutS3(unittest.TestCase):
    def test_pinned_libs_sizes_and_zero_collisions(self):
        steps = ("LC36", "LC37", "LC38", "UA36", "UA37", "UA38")
        for k in steps:
            self.assertIn(k, s3_run.WRITE_STEPS)
            fname, exp_sha, _ = s3_run.WRITE_STEPS[k]
            p = HELPER / fname
            self.assertTrue(p.is_file(), fname)
            raw = p.read_bytes()
            self.assertLessEqual(len(raw), 65520, fname)
            self.assertEqual(hashlib.sha256(raw).hexdigest(), exp_sha, fname)
            elf = ELFFile(io.BytesIO(raw))
            for seg in elf.iter_segments():
                if seg["p_type"] == "PT_DYNAMIC":
                    needed = [t for t in seg.iter_tags() if t.entry.d_tag == "DT_NEEDED"]
                    self.assertEqual(needed, [], fname)

        self.assertEqual(len({s3_run.LEVELS[k] for k in s3_run.WRITE_STEPS}), len(s3_run.WRITE_STEPS))
        self.assertIn("LC36", s3_run.READ_ONLY_STEPS)
        self.assertIn("UA36", s3_run.READ_ONLY_STEPS)

        lc = json.loads((CONTRIB / "lutclamp" / "lutclamp_s3_v1.json").read_text())
        ap = json.loads((CONTRIB / "ap" / "user3dlut_ap_s3_v1.json").read_text())
        lc_ranges = [(int(s["off"], 16), int(s["off"], 16) + s["len"]) for s in lc["sites"]]
        ap_ranges = [(int(s["off"], 16), int(s["off"], 16) + s["len"]) for s in ap["sites"]]
        for a0, a1 in lc_ranges:
            for b0, b1 in ap_ranges:
                self.assertTrue(a1 <= b0 or b1 <= a0, f"overlap {a0:#x}..{a1:#x} vs {b0:#x}..{b1:#x}")

        aaa = next(s for s in ap["sites"] if int(s["off"], 16) == 0x04B0F429)
        self.assertEqual(bytes.fromhex(aaa["changed"]), b"\x00/tmp_wbshd/l/")
        ux_aaa = next(s for s in ap["sites"] if int(s["off"], 16) == 0x04B0F437)
        self.assertEqual(ux_aaa["kind"], "guard")
        self.assertEqual(bytes.fromhex(ux_aaa["stock"]), b"AAA\x00")
        for add_va in (0x309B568, 0x309B5D8):
            site = next(s for s in ap["sites"] if int(s["off"], 16) == add_va)
            self.assertEqual(struct.unpack("<I", bytes.fromhex(site["changed"]))[0], 0x9110A863)
        ck_59c = next(s for s in ap["sites"] if int(s["off"], 16) == 0x3F1A63E)
        ck_1f5 = next(s for s in ap["sites"] if int(s["off"], 16) == 0x3EC0F12)
        self.assertEqual(ck_59c["kind"], "guard")
        self.assertEqual(bytes.fromhex(ck_59c["stock"]), bytes((0, 0, 0, 0, 0, 0, 1, 1, 0, 0, 0, 1, 1, 1)))
        self.assertEqual(ck_1f5["kind"], "guard")
        self.assertEqual(bytes.fromhex(ck_1f5["stock"]), bytes((0, 0, 0, 0, 0, 0, 1, 1, 0, 0, 0, 1, 0, 0)))
        ldir = next(s for s in ap["sites"] if int(s["off"], 16) == 0x04B0F43B)
        self.assertEqual(bytes.fromhex(ldir["changed"]), b"/tmp_wbshd/l\x00\x00")

    def test_synthetic_ap_unicorn_lifecycle_and_clamp(self):
        lc = json.loads((CONTRIB / "lutclamp" / "lutclamp_s3_v1.json").read_text())
        ap = json.loads((CONTRIB / "ap" / "user3dlut_ap_s3_v1.json").read_text())
        proc = SyntheticAppFw([lc, ap])

        t, _ = _run_pb(HELPER / "libJit_s3_LC36.so", proc)
        self.assertIn("verdict: READY", t)
        t, pw = _run_pb(HELPER / "libJit_s3_LC37.so", proc)
        self.assertIn("DONE: every site holds the target bytes (apply)", t)
        self.assertEqual(pw[-1][0], HOOK_VA)

        # Functional test of Backup_write@PLT + 8 clamp on synthetic memory
        uc = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
        uc.mem_map(0x0, 0x08ED0000)
        uc.mem_map(0x10000000, 0x40000)
        uc.mem_write(STUB, proc.read(APPFW_BASE + STUB, 8))
        uc.mem_write(HOOK_VA, proc.read(APPFW_BASE + HOOK_VA, 4))
        uc.mem_write(STUB + 12, proc.read(APPFW_BASE + STUB + 12, 4))
        for s in lc["sites"]:
            if s["kind"] == "site":
                va = int(s["off"], 16)
                uc.mem_write(va, proc.read(APPFW_BASE + va, s["len"]))
        uc.mem_write(0x10030000, b"\xc0\x03\x5f\xd6")
        uc.mem_write(STUB_GOT, struct.pack("<Q", 0x10030000))

        # PPLUT1=12 -> clamped to 0 in private .bss 0x08EB0018 (THREAD_RET)
        uc.mem_write(0x10010000, struct.pack("<Q", 0x1122334455667700 | 12))
        uc.reg_write(UC_ARM64_REG_SP, 0x10028000)
        uc.reg_write(UC_ARM64_REG_X1, 0x02CF0053)
        uc.reg_write(UC_ARM64_REG_X2, 0x10010000)
        uc.reg_write(UC_ARM64_REG_X30, THREAD_RET)
        uc.emu_start(STUB, THREAD_RET, count=2000)
        self.assertEqual(uc.reg_read(UC_ARM64_REG_X2), 0x08EB0018)
        self.assertEqual(struct.unpack("<Q", uc.mem_read(0x08EB0018, 8))[0], 0x1122334455667700)

        # PPLUT1 link (0x02CF1090) & BaseISO (0x02CF10FB) zero-clamped -> 0x08EB0028
        for bkid in (0x02CF1090, 0x02CF10FB, 0x02CF1020, 0x02CF1030, 0x02CF1033, 0x02CF190F):
            uc.mem_write(0x10010000, struct.pack("<Q", 0x1122334455667700 | 4))
            uc.reg_write(UC_ARM64_REG_SP, 0x10028000)
            uc.reg_write(UC_ARM64_REG_X1, bkid)
            uc.reg_write(UC_ARM64_REG_X2, 0x10010000)
            uc.reg_write(UC_ARM64_REG_X30, THREAD_RET)
            uc.emu_start(STUB, THREAD_RET, count=2000)
            self.assertEqual(uc.reg_read(UC_ARM64_REG_X2), 0x08EB0028, hex(bkid))
            self.assertEqual(struct.unpack("<Q", uc.mem_read(0x08EB0028, 8))[0], 0x1122334455667700, hex(bkid))

        # Apply UA37 -> APPLIED -> guard refusal -> reverse putback UA38 -> LC38 -> READY
        t, _ = _run_pb(HELPER / "libJit_s3_UA36.so", proc)
        self.assertIn("verdict: READY", t)
        t, _ = _run_pb(HELPER / "libJit_s3_UA37.so", proc)
        self.assertIn("DONE: every site holds the target bytes (apply)", t)
        t, _ = _run_pb(HELPER / "libJit_s3_UA36.so", proc)
        self.assertIn("verdict: APPLIED", t)

        bad = SyntheticAppFw([lc, ap])
        bad.write(APPFW_BASE + STUB, b"\x00\x00\x00\x00")
        t, pw = _run_pb(HELPER / "libJit_s3_LC37.so", bad)
        self.assertIn("!! refused:", t)
        self.assertEqual(pw, [])

        t, _ = _run_pb(HELPER / "libJit_s3_UA38.so", proc)
        self.assertIn("DONE: every site holds the target bytes (put back)", t)
        t, _ = _run_pb(HELPER / "libJit_s3_LC38.so", proc)
        self.assertIn("DONE: every site holds the target bytes (put back)", t)
        t, _ = _run_pb(HELPER / "libJit_s3_LC36.so", proc)
        self.assertIn("verdict: READY", t)

        # Optional real-firmware verification when S3_APPFW_SO / A7S3_CPAPP_B are supplied
        if os.environ.get("S3_APPFW_SO") and Path(os.environ["S3_APPFW_SO"]).is_file():
            for emu_script in (CONTRIB / "lutclamp" / "emu_lutclamp_s3.py", CONTRIB / "ap" / "emu_user3dlut_ap_s3.py"):
                r = subprocess.run([sys.executable, str(emu_script)], capture_output=True, text=True, check=True)
                self.assertIn("PASS", r.stdout)

    def test_launchers_desktop_and_cli_selftests(self):
        for name in ("user_3dlut_apply", "user_3dlut_putback"):
            self.assertTrue((ROOT / "macos" / f"{name}.command").is_file())
            self.assertTrue((ROOT / "windows" / f"{name}.cmd").is_file())
        d = json.loads((ROOT / "desktop/kit_options.json").read_text(encoding="utf8"))
        self.assertIn(("--user-3dlut-only",), [tuple(a["args"]) for a in d["actions"]])
        self.assertIn(("--user-3dlut-putback",), [tuple(a["args"]) for a in d["actions"]])
        self.assertIn(("--user-3dlut",), [tuple(b["args"]) for b in d["boxes"]])
        self.assertIn("--user-3dlut", d["extra"])

        for cli in (
            ["--user-3dlut-only"],
            ["user-3dlut-check"],
            ["--user-3dlut-putback"],
            ["apply", "--no-screen", "--user-3dlut"],
        ):
            for mode in ("--selftest", "--dry-run"):
                r = subprocess.run(
                    [sys.executable, "-I", "-B", str(CT6 / "s3_apply.py"), *cli, mode],
                    capture_output=True, text=True, encoding="utf8", errors="replace",
                )
                self.assertEqual(r.returncode, 0, (cli, mode, r.stdout[-400:], r.stderr[-400:]))

        r_apply = subprocess.run(
            [sys.executable, "-I", "-B", str(CT6 / "s3_apply.py"), "--user-3dlut-only", "--selftest"],
            capture_output=True, text=True, check=True,
        )
        self.assertLess(r_apply.stdout.index("LC37"), r_apply.stdout.index("UA37"))

        r_pb = subprocess.run(
            [sys.executable, "-I", "-B", str(CT6 / "s3_apply.py"), "--user-3dlut-putback", "--selftest"],
            capture_output=True, text=True, check=True,
        )
        self.assertLess(r_pb.stdout.index("UA38"), r_pb.stdout.index("LC38"))


if __name__ == "__main__":
    unittest.main()
