# SPDX-License-Identifier: GPL-3.0-only
"""Offline Unicorn and lifecycle tests for Full 16-Ratio Movie Aspect Markers on Sony A7S III (firmware 5.01).

Covers 100% volatile RAM-only appFw.so step modules:
  - aspect_bkclamp_a7siii_v1 (AB36/AB37/AB38): Backup_write clamp at THREAD_PRE (0x035B5D4C) & WRAPPER (0x035B5D90)
    for BKID 0x02CF0326 / 0x02CF0327 (mask 0xB30E = {1,2,3,8,9,12,13,15} and >= 16 -> 0)
  - aspect16_a7siii_v1 (AS36/AS37/AS38): unlocks all 8 stock-gated Aspect Marker ratios -> 16/16 total options

Variable Shutter (HIGH_RES_SS) is already 100% enabled in stock A7S III 5.01 firmware.
OFFLINE-EMULATED ONLY — not yet tested on physical hardware.
"""
from __future__ import annotations

import hashlib
import json
import struct
import subprocess
import sys
import unittest
from pathlib import Path

from elftools.elf.elffile import ELFFile
from unicorn import UC_ARCH_ARM64, UC_HOOK_CODE, UC_HOOK_INTR, UC_MODE_ARM, Uc
from unicorn import arm64_const as A

ROOT = Path(__file__).resolve().parents[1]
CT6 = ROOT / "windows/tools/camera_tests/CT6_memory_read_check"
sys.path.insert(0, str(CT6))
sys.path.insert(0, str(CT6.parent / "CT1_usb_first_contact"))
import s3_run as F  # noqa: E402

CONTRIB = ROOT / "contrib/a7siii/aspect_markers"
DESIGNS = ROOT / "windows/tools/modding/designs"
S3 = CT6 / "helper_s3"
LIB_MAX = 65520
SEG0_END_OFF = 0x0502835F
SEG1_VA_START = 0x05038800
SEG1_END_OFF = 0x08ECD320
SEG1_DELTA = 0x10000

STUB = 0x016D9100
STUB_PAGE = 0x059A3000
STUB_GOT = 0x059A3E60
THREAD_PRE = 0x035B5D4C
THREAD_CALL = 0x035B5D50
THREAD_RET = 0x035B5D54
WRAPPER = 0x035B5D90
WRAPPER_TAIL = 0x035B5D9C
WRAPPER_RETS = (0x02FF5080, 0x0300B908, 0x0300C400, 0x0301EB08, 0x0301EE7C)
SLOT_WRK = 0x08EB0100
SLOT_THR = 0x08EB0108
BKID_CENTER = 0x02CF0326
BKID_MR_CENTER = 0x02CF0327

STOCK_PLT_BYTES = bytes.fromhex("501602d0113247f91082399120021fd6")
STOCK_THR_PRE_BYTES = bytes.fromhex("20fc4f53")  # lsr w0, w1, #0x10
STOCK_THR_CALL_BYTES = bytes.fromhex("eccceb96")  # bl #0x16d9100
STOCK_WRP_BYTES = bytes.fromhex("e20301aae103002a00fc4f53d7ec3b14")

# Real A7S III 5.01 appFw.so bytes for inh_0x1c2c3e0 (row[1]) and guard branch 0x026D3A8C..0x026D3A98
INH1_VA = 0x01C2C3E0
INH1_BYTES = bytes.fromhex(
    "fd7bbda9fd030091f35301a9b3a30091e00313aa2a3049946ffb319414584039"
    "e00313aa5d2f4994e003142af35341a9fd7bc3a8c0035fd6"
)
GUARD_VA = 0x026D3A8C
GUARD_BYTES = bytes.fromhex("bf22007181030054e00314aa")


def _build_appfw_pages(design: dict, patched: bool = False) -> dict[int, bytearray]:
    pages: dict[int, bytearray] = {}

    def put_bytes(off: int, data: bytes) -> None:
        for i, b in enumerate(data):
            p = (off + i) & ~0xFFF
            if p not in pages:
                pages[p] = bytearray(b"\x00" * 0x1000)
            pages[p][(off + i) & 0xFFF] = b

    for g in design["guards"]:
        put_bytes(int(g["file_off"], 16), bytes.fromhex(g["expected"]))
    for p in design["patches"]:
        put_bytes(int(p["file_off"], 16), bytes.fromhex(p["new" if patched else "old"]))
    return pages


def _read_appfw(pages: dict[int, bytearray], off: int, n: int) -> bytes:
    return bytes(pages[(off + i) & ~0xFFF][(off + i) & 0xFFF] for i in range(n))


def _patch_snippet(base: int, raw: bytes, patches: list[dict]) -> bytes:
    buf = bytearray(raw)
    for p in patches:
        va = int(p["va"], 16)
        new_b = bytes.fromhex(p["new"])
        if base <= va < base + len(buf):
            buf[va - base:va - base + len(new_b)] = new_b
    return bytes(buf)


def _emulate_pb_elf(so_path: Path, pages: dict[int, bytearray], fail_on_pwrite_idx: int | None = None) -> tuple[str, int]:
    AP_BASE = 0x10000000
    SEG0_END = AP_BASE + SEG0_END_OFF
    SEG1_BEG = AP_BASE + SEG1_VA_START
    SEG1_END = AP_BASE + SEG1_END_OFF
    ELF_BASE = 0x20000000
    STACK_TOP = 0x210F0000
    STOP_ADDR = 0x22000000

    mu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    mu.reg_write(A.UC_ARM64_REG_CPACR_EL1, mu.reg_read(A.UC_ARM64_REG_CPACR_EL1) | (3 << 20))
    mu.mem_map(ELF_BASE, 0x40000)
    mu.mem_map(0x21000000, 0x100000)
    mu.mem_map(STOP_ADDR, 0x1000)
    mu.mem_write(STOP_ADDR, b"\xc0\x03\x5f\xd6")

    raw = so_path.read_bytes()
    with so_path.open("rb") as f:
        ef = ELFFile(f)
        for seg in ef.iter_segments():
            if seg["p_type"] == "PT_LOAD":
                mu.mem_write(ELF_BASE + seg["p_vaddr"], raw[seg["p_offset"]:seg["p_offset"] + seg["p_filesz"]])
        rela = ef.get_section_by_name(".rela.dyn")
        if rela:
            for r in rela.iter_relocations():
                if r["r_info_type"] == 1027:
                    mu.mem_write(ELF_BASE + r["r_offset"], struct.pack("<Q", ELF_BASE + r["r_addend"]))
        ia_sec = ef.get_section_by_name(".init_array")
        ia = mu.mem_read(ELF_BASE + ia_sec["sh_addr"], ia_sec["sh_size"])
        inits = [struct.unpack_from("<Q", ia, i)[0] for i in range(0, len(ia), 8) if struct.unpack_from("<Q", ia, i)[0]]

    maps_bytes = (
        f"{AP_BASE:x}-{SEG0_END:x} r-xp 00000000 00:00 1 /usr/lib/appFw.so\n"
        f"{SEG1_BEG:x}-{SEG1_END:x} rw-p 05028800 00:00 1 /usr/lib/appFw.so\n"
    ).encode("ascii")
    fds: dict[int, tuple[str, int]] = {}
    nxt = [10]
    out = bytearray()
    pwrite_calls = [0]

    def cstr(ptr: int) -> str:
        buf = bytearray()
        for i in range(256):
            b = bytes(mu.mem_read(ptr + i, 1))
            if b == b"\x00":
                break
            buf.extend(b)
        return buf.decode("utf-8", "replace")

    def on_intr(uc, intno, _):
        if intno != 2:
            uc.emu_stop()
            return
        nr = uc.reg_read(A.UC_ARM64_REG_X8)
        a0 = uc.reg_read(A.UC_ARM64_REG_X0)
        a1 = uc.reg_read(A.UC_ARM64_REG_X1)
        a2 = uc.reg_read(A.UC_ARM64_REG_X2)
        a3 = uc.reg_read(A.UC_ARM64_REG_X3)
        if nr == 56:  # openat
            path = cstr(a1)
            fd = nxt[0]
            nxt[0] += 1
            fds[fd] = (path, 0)
            uc.reg_write(A.UC_ARM64_REG_X0, fd)
        elif nr == 57:  # close
            uc.reg_write(A.UC_ARM64_REG_X0, 0)
        elif nr == 63:  # read
            path, pos = fds.get(a0, ("", 0))
            if path.endswith("/proc/self/maps"):
                chunk = maps_bytes[pos:pos + a2]
                fds[a0] = (path, pos + len(chunk))
                uc.mem_write(a1, chunk)
                uc.reg_write(A.UC_ARM64_REG_X0, len(chunk))
            else:
                uc.reg_write(A.UC_ARM64_REG_X0, 0)
        elif nr == 64:  # write
            out.extend(bytes(uc.mem_read(a1, a2)))
            uc.reg_write(A.UC_ARM64_REG_X0, a2)
        elif nr == 67:  # pread64
            off = a3 - AP_BASE
            foff = off if off < SEG1_VA_START else off - SEG1_DELTA
            uc.mem_write(a1, _read_appfw(pages, foff, a2))
            uc.reg_write(A.UC_ARM64_REG_X0, a2)
        elif nr == 68:  # pwrite64
            idx = pwrite_calls[0]
            pwrite_calls[0] += 1
            if fail_on_pwrite_idx is not None and idx == fail_on_pwrite_idx:
                uc.reg_write(A.UC_ARM64_REG_X0, (-5) & 0xFFFFFFFFFFFFFFFF)
                return
            off = a3 - AP_BASE
            foff = off if off < SEG1_VA_START else off - SEG1_DELTA
            data = bytes(uc.mem_read(a1, a2))
            for i, b in enumerate(data):
                pages[(foff + i) & ~0xFFF][(foff + i) & 0xFFF] = b
            uc.reg_write(A.UC_ARM64_REG_X0, a2)
        elif nr == 175:  # geteuid
            uc.reg_write(A.UC_ARM64_REG_X0, 0)
        else:
            uc.reg_write(A.UC_ARM64_REG_X0, (-38) & 0xFFFFFFFFFFFFFFFF)

    mu.hook_add(UC_HOOK_INTR, on_intr)
    for init_va in inits:
        mu.reg_write(A.UC_ARM64_REG_SP, STACK_TOP)
        mu.reg_write(A.UC_ARM64_REG_X30, STOP_ADDR)
        mu.emu_start(init_va, STOP_ADDR, count=2_000_000)
    return out.decode("utf-8", "replace"), pwrite_calls[0]


class TestAspectMarkersS3(unittest.TestCase):
    def test_pins_elf_size_needed_and_non_collision(self):
        for code in ("AB36", "AB37", "AB38", "AS36", "AS37", "AS38"):
            name, sha, _ = F.WRITE_STEPS[code]
            p = S3 / name
            self.assertTrue(p.is_file(), name)
            raw = p.read_bytes()
            self.assertLessEqual(len(raw), LIB_MAX, name)
            self.assertEqual(hashlib.sha256(raw).hexdigest(), sha, name)
            with p.open("rb") as f:
                ef = ELFFile(f)
                dyn = ef.get_section_by_name(".dynamic")
                needed = [t.needed for t in dyn.iter_tags() if t.entry.d_tag == "DT_NEEDED"] if dyn else []
                self.assertEqual(needed, [], name)

        d_ab = json.loads((DESIGNS / "aspect_bkclamp_a7siii_v1.json").read_text(encoding="utf8"))
        d_as = json.loads((DESIGNS / "aspect16_a7siii_v1.json").read_text(encoding="utf8"))
        self.assertFalse(d_ab["persistent_writes"])
        self.assertFalse(d_as["persistent_writes"])
        self.assertIn("OFFLINE-EMULATED ONLY", d_ab["status"])
        self.assertIn("OFFLINE-EMULATED ONLY", d_as["status"])
        self.assertEqual(set(d_ab["bkids"]), {hex(BKID_CENTER), hex(BKID_MR_CENTER)})

        cave_lo = min(int(p["va"], 16) for p in d_ab["patches"] if "cave" in p["id"])
        cave_hi = max(int(p["va"], 16) + p["len"] for p in d_ab["patches"] if "cave" in p["id"])
        self.assertGreaterEqual(cave_lo, 0x016C5010)
        self.assertLessEqual(cave_hi, 0x016C5148)
        self.assertEqual([int(s, 16) for s in d_ab["rw_slots"]], [SLOT_WRK, SLOT_THR])

    def test_compiled_so_lifecycle_refusal_and_rollback(self):
        for prefix, design_name in (("AB", "aspect_bkclamp_a7siii_v1"), ("AS", "aspect16_a7siii_v1")):
            design = json.loads((DESIGNS / f"{design_name}.json").read_text(encoding="utf8"))
            so36 = S3 / F.WRITE_STEPS[f"{prefix}36"][0]
            so37 = S3 / F.WRITE_STEPS[f"{prefix}37"][0]
            so38 = S3 / F.WRITE_STEPS[f"{prefix}38"][0]

            pages = _build_appfw_pages(design, patched=False)
            stock_snap = {k: bytes(v) for k, v in pages.items()}

            txt, pw = _emulate_pb_elf(so36, pages)
            self.assertEqual(pw, 0)
            self.assertIn("== level 36 verdict: READY:", txt)

            bad_pages = _build_appfw_pages(design, patched=False)
            g_foff = int(design["guards"][1]["file_off"], 16)
            bad_pages[g_foff & ~0xFFF][g_foff & 0xFFF] ^= 0xFF
            txt_bad, pw_bad = _emulate_pb_elf(so37, bad_pages)
            self.assertEqual(pw_bad, 0)
            self.assertIn("!! refused:", txt_bad)

            fault_pages = _build_appfw_pages(design, patched=False)
            txt_flt, _ = _emulate_pb_elf(so37, fault_pages, fail_on_pwrite_idx=1)
            self.assertIn("NOT DONE:", txt_flt)
            for k, v in stock_snap.items():
                self.assertEqual(bytes(fault_pages[k]), v)

            txt_app, pw_app = _emulate_pb_elf(so37, pages)
            self.assertGreater(pw_app, 0)
            self.assertIn("DONE: every site holds the target bytes (apply)", txt_app)
            for p in design["patches"]:
                foff = int(p["file_off"], 16)
                self.assertEqual(_read_appfw(pages, foff, p["len"]).hex(), p["new"])

            txt_chk2, pw_chk2 = _emulate_pb_elf(so36, pages)
            self.assertEqual(pw_chk2, 0)
            self.assertIn("== level 36 verdict: APPLIED:", txt_chk2)

            txt_idem, pw_idem = _emulate_pb_elf(so37, pages)
            self.assertEqual(pw_idem, 0)
            self.assertIn("NOTHING TO DO:", txt_idem)

            txt_pb, _ = _emulate_pb_elf(so38, pages)
            self.assertIn("DONE: every site holds the target bytes (put back)", txt_pb)
            for k, v in stock_snap.items():
                self.assertEqual(bytes(pages[k]), v)

    def test_aspect16_inh_and_guard_emulation(self):
        d_as = json.loads((DESIGNS / "aspect16_a7siii_v1.json").read_text(encoding="utf8"))

        # 1. inh_0x1c2c3e0 (row[1]): stock reads ASP_obj[0x16] (0), applied reads ASP_obj[0x19] (row[4] 4:3)
        for patched, obj_row1, obj_4_3, want in (
            (False, 0, 1, 0),
            (True, 0, 1, 1),
            (True, 1, 0, 0),
        ):
            code = _patch_snippet(INH1_VA, INH1_BYTES, d_as["patches"]) if patched else INH1_BYTES
            mu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
            mu.mem_map(INH1_VA & ~0xFFF, 0x2000)
            mu.mem_write(INH1_VA, code)
            for pg in (0x028AB000, 0x02E78000):
                mu.mem_map(pg, 0x1000)
            for fn_va in (0x02E7849C, 0x02E78178, 0x028AB1B4):
                mu.mem_write(fn_va, b"\xc0\x03\x5f\xd6")
            mu.mem_map(0x09000000, 0x3000)
            mu.reg_write(A.UC_ARM64_REG_SP, 0x09001000)
            asp_obj = 0x09002000
            mu.mem_write(asp_obj + 0x16, bytes([obj_row1]))
            mu.mem_write(asp_obj + 0x19, bytes([obj_4_3]))
            stop = 0x09002500
            mu.mem_write(stop, b"\xc0\x03\x5f\xd6")
            mu.reg_write(A.UC_ARM64_REG_X30, stop)

            def on_code(uc, addr, _sz, _):
                if addr == 0x028AB1B4:
                    uc.reg_write(A.UC_ARM64_REG_X0, asp_obj)

            mu.hook_add(UC_HOOK_CODE, on_code, begin=0x028AB1B4, end=0x028AB1B8)
            mu.emu_start(INH1_VA, stop, count=200)
            self.assertEqual(mu.reg_read(A.UC_ARM64_REG_W0), want)

        # 2. Guard branch 0x026D3A90: stock rejects w21==8 (falls to 0x026D3A94), applied skips to 0x026D3B00
        for patched, val, want_pc in (
            (False, 8, 0x026D3A94),
            (False, 4, 0x026D3B00),
            (True, 8, 0x026D3B00),
            (True, 4, 0x026D3B00),
        ):
            code = _patch_snippet(GUARD_VA, GUARD_BYTES, d_as["patches"]) if patched else GUARD_BYTES
            mu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
            mu.mem_map(GUARD_VA & ~0xFFF, 0x2000)
            mu.mem_write(GUARD_VA, code)
            mu.reg_write(A.UC_ARM64_REG_W21, val)
            mu.emu_start(GUARD_VA, 0, count=2)
            self.assertEqual(mu.reg_read(A.UC_ARM64_REG_PC), want_pc)

    def test_backup_write_clamp_and_multi_hook_chaining(self):
        d_ab = json.loads((DESIGNS / "aspect_bkclamp_a7siii_v1.json").read_text(encoding="utf8"))

        def setup_bk_uc(chain_other_hooks: bool = False):
            mu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
            for pg, sz in ((0x016C5000, 0x2000), (0x016D9000, 0x2000), (STUB_PAGE, 0x2000), (0x02FF5000, 0x2000),
                           (0x0300B000, 0x3000), (0x0301E000, 0x2000), (0x035B5000, 0x2000),
                           (0x08EB0000, 0x2000), (0x15000000, 0x2000)):
                mu.mem_map(pg, sz)
            mu.mem_write(STUB, STOCK_PLT_BYTES)
            mu.mem_write(THREAD_PRE, STOCK_THR_PRE_BYTES + STOCK_THR_CALL_BYTES)
            mu.mem_write(WRAPPER, STOCK_WRP_BYTES)
            pages = _build_appfw_pages(d_ab, patched=False)
            if chain_other_hooks:
                # Simulate dualbaseiso at WRAPPER_TAIL (0x035B5D9C) & THREAD_CALL (0x035B5D50) setting x11=1,
                # plus STUB+0 (camid -> x13=1) and STUB+8 (lutclamp -> x12=1).
                t_dbi_w = 0x016C5700
                t_dbi_t = 0x016C5740
                t0 = 0x016C5800
                t8 = 0x016C5900
                mu.mem_write(t_dbi_w, struct.pack("<2I", 0xD280002B, 0x14000000 | (((STUB - (t_dbi_w + 4)) // 4) & 0x3FFFFFF)))
                mu.mem_write(WRAPPER_TAIL, struct.pack("<I", 0x14000000 | (((t_dbi_w - WRAPPER_TAIL) // 4) & 0x3FFFFFF)))
                mu.mem_write(t_dbi_t, struct.pack("<2I", 0xD280002B, 0x94000000 | (((STUB - (t_dbi_t + 4)) // 4) & 0x3FFFFFF))
                             + struct.pack("<I", 0x14000000 | (((THREAD_RET - (t_dbi_t + 8)) // 4) & 0x3FFFFFF)))
                mu.mem_write(THREAD_CALL, struct.pack("<I", 0x14000000 | (((t_dbi_t - THREAD_CALL) // 4) & 0x3FFFFFF)))

                d_pg0 = ((STUB_PAGE - (t0 & ~0xFFF)) >> 12)
                adrp0 = 0x90000000 | ((d_pg0 & 3) << 29) | (((d_pg0 >> 2) & 0x7FFFF) << 5) | 16
                d_b0 = ((STUB + 4 - (t0 + 8)) // 4) & 0x3FFFFFF
                mu.mem_write(t0, struct.pack("<3I", adrp0, 0xD280002D, 0x14000000 | d_b0))
                mu.mem_write(STUB, struct.pack("<I", 0x14000000 | (((t0 - STUB) // 4) & 0x3FFFFFF)))

                d_pg8 = ((STUB_PAGE - ((t8 + 4) & ~0xFFF)) >> 12)
                adrp8 = 0x90000000 | ((d_pg8 & 3) << 29) | (((d_pg8 >> 2) & 0x7FFFF) << 5) | 16
                add_i = 0x91000210 | (0xE60 << 10)  # add x16, x16, #0xe60
                d_b8 = ((STUB + 12 - (t8 + 12)) // 4) & 0x3FFFFFF
                mu.mem_write(t8, struct.pack("<4I", 0xD280002C, adrp8, add_i, 0x14000000 | d_b8))
                mu.mem_write(STUB + 8, struct.pack("<I", 0x14000000 | (((t8 - (STUB + 8)) // 4) & 0x3FFFFFF)))

            txt, _ = _emulate_pb_elf(S3 / F.WRITE_STEPS["AB37"][0], pages)
            self.assertIn("DONE: every site holds the target bytes (apply)", txt)
            for p in d_ab["patches"]:
                mu.mem_write(int(p["va"], 16), bytes.fromhex(p["new"]))
            fake_target = 0x15001000
            mu.mem_write(fake_target, b"\xc0\x03\x5f\xd6")
            mu.mem_write(STUB_GOT, struct.pack("<Q", fake_target))
            return mu, fake_target

        mu, fake_target = setup_bk_uc(chain_other_hooks=True)
        caller_buf = 0x15000100
        unstock_vals = (1, 2, 3, 8, 9, 12, 13, 15, 16, 255)
        stock_vals = (0, 4, 5, 6, 7, 10, 11, 14)

        def call_wrp(bkid: int, val_u64: int, lr_va: int, is_null: bool = False):
            if not is_null:
                mu.mem_write(caller_buf, struct.pack("<Q", val_u64))
            mu.reg_write(A.UC_ARM64_REG_W0, bkid)
            mu.reg_write(A.UC_ARM64_REG_X1, 0 if is_null else caller_buf)
            mu.reg_write(A.UC_ARM64_REG_X11, 0)
            mu.reg_write(A.UC_ARM64_REG_X12, 0)
            mu.reg_write(A.UC_ARM64_REG_X13, 0)
            mu.reg_write(A.UC_ARM64_REG_X30, lr_va)
            mu.emu_start(WRAPPER, fake_target, count=400)
            return (mu.reg_read(A.UC_ARM64_REG_X2), mu.reg_read(A.UC_ARM64_REG_X11),
                    mu.reg_read(A.UC_ARM64_REG_X12), mu.reg_read(A.UC_ARM64_REG_X13),
                    mu.reg_read(A.UC_ARM64_REG_W0), mu.reg_read(A.UC_ARM64_REG_W1))

        # 1. WRAPPER: un-stock mask 0xB30E + >=16 clamp to 0 across all 5 WRAPPER_RETS & chain dualbaseiso + STUB+0/+8
        for lr in WRAPPER_RETS:
            for bkid in (BKID_CENTER, BKID_MR_CENTER):
                for v in unstock_vals:
                    x2_out, x11, x12, x13, w0_out, w1_out = call_wrp(bkid, 0xAABBCCDD00112200 | v, lr)
                    self.assertEqual(x2_out, SLOT_WRK)
                    self.assertEqual((x11, x12, x13), (1, 1, 1))
                    self.assertEqual((w0_out, w1_out), (bkid >> 16, bkid))
                    self.assertEqual(struct.unpack("<Q", mu.mem_read(SLOT_WRK, 8))[0], 0xAABBCCDD00112200)
                    self.assertEqual(struct.unpack("<Q", mu.mem_read(caller_buf, 8))[0], 0xAABBCCDD00112200 | v)

        # 2. All 8 stock values pass UNCLAMPED
        for v in stock_vals:
            x2_out, x11, x12, x13, _, _ = call_wrp(BKID_MR_CENTER, 0x3300 | v, WRAPPER_RETS[0])
            self.assertEqual(x2_out, caller_buf)
            self.assertEqual((x11, x12, x13), (1, 1, 1))

        # 3. Non-target BKIDs, unknown caller, NULL x1 pass cleanly
        self.assertEqual(call_wrp(0x02CF0325, 8, WRAPPER_RETS[0])[0], caller_buf)
        self.assertEqual(call_wrp(BKID_MR_CENTER, 8, 0x02FF0004)[0], caller_buf)
        self.assertEqual(call_wrp(BKID_MR_CENTER, 0, WRAPPER_RETS[0], is_null=True)[0], 0)

        # 4. THREAD_PRE (0x035B5D4C): b CAVE_THR -> 0x035B5D50 (dualbaseiso) -> STUB (+ STUB hooks) -> 0x035B5D54
        for bkid in (BKID_CENTER, BKID_MR_CENTER):
            for v in unstock_vals:
                mu.mem_write(caller_buf, struct.pack("<Q", 0x9988776655443300 | v))
                mu.reg_write(A.UC_ARM64_REG_W1, bkid)
                mu.reg_write(A.UC_ARM64_REG_X2, caller_buf)
                mu.reg_write(A.UC_ARM64_REG_X11, 0)
                mu.reg_write(A.UC_ARM64_REG_X12, 0)
                mu.reg_write(A.UC_ARM64_REG_X13, 0)
                mu.emu_start(THREAD_PRE, THREAD_RET, count=400)
                self.assertEqual(mu.reg_read(A.UC_ARM64_REG_X2), SLOT_THR)
                self.assertEqual((mu.reg_read(A.UC_ARM64_REG_X11), mu.reg_read(A.UC_ARM64_REG_X12), mu.reg_read(A.UC_ARM64_REG_X13)), (1, 1, 1))
                self.assertEqual(struct.unpack("<Q", mu.mem_read(SLOT_THR, 8))[0], 0x9988776655443300)
            for v in stock_vals:
                mu.mem_write(caller_buf, struct.pack("<Q", 0x5500 | v))
                mu.reg_write(A.UC_ARM64_REG_W1, bkid)
                mu.reg_write(A.UC_ARM64_REG_X2, caller_buf)
                mu.emu_start(THREAD_PRE, THREAD_RET, count=400)
                self.assertEqual(mu.reg_read(A.UC_ARM64_REG_X2), caller_buf)

    def test_cli_selftest_dry_run_desktop_launchers_and_docs(self):
        ui = json.loads((ROOT / "desktop/kit_options.json").read_text(encoding="utf8"))
        act_args = [tuple(a["args"]) for a in ui["actions"]]
        for flag in ("--aspect-markers-check", "--aspect-markers-only", "--aspect-markers-putback"):
            self.assertIn((flag,), act_args)
        box_args = [tuple(b["args"]) for b in ui["boxes"]]
        self.assertIn(("--aspect-markers",), box_args)
        self.assertIn("--aspect-markers", ui["extra"])

        for rel in (
            "macos/aspect_markers_check.command",
            "macos/aspect_markers_apply.command",
            "macos/aspect_markers_putback.command",
            "windows/aspect_markers_check.cmd",
            "windows/aspect_markers_apply.cmd",
            "windows/aspect_markers_putback.cmd",
        ):
            self.assertTrue((ROOT / rel).is_file(), rel)

        readme = (ROOT / "README.md").read_text(encoding="utf8")
        c_readme = (CONTRIB / "README.md").read_text(encoding="utf8")
        self.assertIn("OFFLINE-EMULATED ONLY", readme)
        self.assertIn("OFFLINE-EMULATED ONLY", c_readme)
        self.assertIn("HIGH_RES_SS", c_readme)

        for cmd in (
            ["--aspect-markers-check", "--selftest"],
            ["--aspect-markers-only", "--selftest"],
            ["--aspect-markers-putback", "--selftest"],
            ["aspect-markers-check", "--dry-run"],
            ["aspect-markers", "--dry-run"],
            ["aspect-markers-putback", "--dry-run"],
            ["apply", "--aspect-markers", "--selftest"],
            ["putback", "--aspect-markers", "--dry-run"],
        ):
            r = subprocess.run(
                [sys.executable, "-I", "-B", str(CT6 / "s3_apply.py"), *cmd],
                capture_output=True, text=True, encoding="utf8", errors="replace", timeout=60,
            )
            self.assertEqual(r.returncode, 0, f"{cmd}: {r.stderr[-400:]}")


if __name__ == "__main__":
    unittest.main()
