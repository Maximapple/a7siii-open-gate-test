# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
"""AArch64 Unicorn real-binary hook + ELF lifecycle verification for lutclamp_s3_v1.

OFFLINE-EMULATED ONLY — not yet tested on physical hardware.
"""
from __future__ import annotations

import hashlib
import os
import struct
import sys
from pathlib import Path

from elftools.elf.elffile import ELFFile
from unicorn import UC_ARCH_ARM64, UC_HOOK_INTR, UC_MODE_ARM, Uc
from unicorn.arm64_const import *

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[3]
HELPER_S3 = REPO / "windows" / "tools" / "camera_tests" / "CT6_memory_read_check" / "helper_s3"

S3_SHA = "eba89299273542e9de89d64f3bd380114b2b9df67a246a6927cd7a83f2043781"
APPFW_BASE = 0x7F00000000
RX_END = 0x0502835F
RW_OFF = 0x05028800
RW_VA = 0x05038800
RW_FSZ = 0x00D178D8
RW_END = 0x08ECD320

STUB = 0x016D9100
HOOK_VA = STUB + 8
STUB_PAGE = 0x059A3000
STUB_GOT = 0x059A3E60
THREAD_RET = 0x035B5D54
WRAPPER = 0x035B5D90
WRAPPER_RETS = (0x02FF5080, 0x0300B908, 0x0300C400, 0x0301EB08, 0x0301EE7C)

CAVE = 0x016C0000
SLOT_PP_WRK = 0x08EB0010
SLOT_PP_THR = 0x08EB0018
SLOT_ZERO_WRK = 0x08EB0020
SLOT_ZERO_THR = 0x08EB0028

PAGESIZE = 4096


class SparseAppFw:
    def __init__(self, raw: bytes | None = None):
        self.pages: dict[int, bytearray] = {}
        self.raw = raw
        self.maps_text = (
            f"{APPFW_BASE:010x}-{APPFW_BASE + RX_END:010x} r-xp 00000000 fd:00 1 /usr/lib/appFw.so\n"
            f"{APPFW_BASE + RW_VA:010x}-{APPFW_BASE + RW_END:010x} rw-p 05028800 fd:00 1 /usr/lib/appFw.so\n"
        )

    def _page(self, pa: int) -> bytearray | None:
        if pa in self.pages:
            return self.pages[pa]
        va = pa - APPFW_BASE
        if not ((0 <= va < RX_END) or (RW_VA <= va < RW_END)):
            return None
        buf = bytearray(PAGESIZE)
        if self.raw is not None:
            for c in range(PAGESIZE):
                v = va + c
                if 0 <= v < RX_END:
                    buf[c] = self.raw[v]
                elif RW_VA <= v < RW_VA + RW_FSZ:
                    buf[c] = self.raw[RW_OFF + (v - RW_VA)]
        self.pages[pa] = buf
        return buf

    def read(self, addr: int, n: int) -> bytes | None:
        out = bytearray()
        while n > 0:
            pa = addr & ~(PAGESIZE - 1)
            po = addr & (PAGESIZE - 1)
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
            pa = (addr + i) & ~(PAGESIZE - 1)
            po = (addr + i) & (PAGESIZE - 1)
            pg = self._page(pa)
            if pg is None:
                return False
            k = min(len(data) - i, PAGESIZE - po)
            pg[po:po + k] = data[i:i + k]
            i += k
        return True


def run_pb_elf(so_path: Path, proc: SparseAppFw, fail_on_pwrite: int | None = None) -> tuple[str, list[tuple[int, int]]]:
    raw_so = so_path.read_bytes()
    elf = ELFFile(__import__("io").BytesIO(raw_so))
    for seg in elf.iter_segments():
        if seg["p_type"] == "PT_DYNAMIC":
            for tag in seg.iter_tags():
                assert tag.entry.d_tag != "DT_NEEDED", f"unexpected DT_NEEDED in {so_path.name}"

    uc = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    SO_BASE = 0x10000000
    STACK_TOP = 0x20000000
    uc.mem_map(SO_BASE, 0x100000)
    uc.mem_map(STACK_TOP - 0x40000, 0x40000)

    for seg in elf.iter_segments():
        if seg["p_type"] == "PT_LOAD":
            va = SO_BASE + seg["p_vaddr"]
            off = seg["p_offset"]
            fsz = seg["p_filesz"]
            uc.mem_write(va, raw_so[off:off + fsz])

    rela = elf.get_section_by_name(".rela.dyn")
    if rela is not None:
        for rel in rela.iter_relocations():
            if rel["r_info_type"] == 1027:  # R_AARCH64_RELATIVE
                uc.mem_write(SO_BASE + rel["r_offset"], struct.pack("<Q", SO_BASE + rel["r_addend"]))

    init_arr = elf.get_section_by_name(".init_array")
    ctors = list(struct.unpack(f"<{init_arr.data_size // 8}Q", init_arr.data()))
    # .init_array values may be relocated; resolve via rela if zero
    if rela is not None:
        ia_va = init_arr["sh_addr"]
        ia_end = ia_va + init_arr.data_size
        ctors = [struct.unpack("<Q", uc.mem_read(SO_BASE + off, 8))[0] for off in range(ia_va, ia_end, 8)]

    def read_cstr(ptr: int) -> str:
        out = bytearray()
        while True:
            b = uc.mem_read(ptr, 1)[0]
            if b == 0:
                return out.decode("utf8", "replace")
            out.append(b)
            ptr += 1

    fds: dict[int, tuple[str, int]] = {}
    next_fd = 10
    result_buf = bytearray()
    pwrite_calls: list[tuple[int, int]] = []
    STOP_ADDR = SO_BASE + 0xFFFF0

    def hook_svc(uc_obj, intno, user_data):
        nonlocal next_fd
        if intno != 2:
            return
        nr = uc_obj.reg_read(UC_ARM64_REG_X8)
        x0 = uc_obj.reg_read(UC_ARM64_REG_X0)
        x1 = uc_obj.reg_read(UC_ARM64_REG_X1)
        x2 = uc_obj.reg_read(UC_ARM64_REG_X2)
        x3 = uc_obj.reg_read(UC_ARM64_REG_X3)
        if nr == 175:  # geteuid
            uc_obj.reg_write(UC_ARM64_REG_X0, 0)
        elif nr == 56:  # openat
            path = read_cstr(x1)
            fd = next_fd
            next_fd += 1
            fds[fd] = (path, 0)
            uc_obj.reg_write(UC_ARM64_REG_X0, fd)
        elif nr == 57:  # close
            fds.pop(x0, None)
            uc_obj.reg_write(UC_ARM64_REG_X0, 0)
        elif nr == 63:  # read
            path, pos = fds.get(x0, ("", 0))
            if path == "/proc/self/maps":
                data = proc.maps_text.encode("utf8")[pos:pos + x2]
                uc_obj.mem_write(x1, data)
                fds[x0] = (path, pos + len(data))
                uc_obj.reg_write(UC_ARM64_REG_X0, len(data))
            else:
                uc_obj.reg_write(UC_ARM64_REG_X0, 0)
        elif nr == 64:  # write
            data = bytes(uc_obj.mem_read(x1, x2))
            path, _ = fds.get(x0, ("", 0))
            if "readcheck_result" in path:
                result_buf.extend(data)
            uc_obj.reg_write(UC_ARM64_REG_X0, x2)
        elif nr == 67:  # pread64
            data = proc.read(x3, x2)
            if data is None:
                uc_obj.reg_write(UC_ARM64_REG_X0, (1 << 64) - 14)
            else:
                uc_obj.mem_write(x1, data)
                uc_obj.reg_write(UC_ARM64_REG_X0, len(data))
        elif nr == 68:  # pwrite64
            pwrite_calls.append((x3 - APPFW_BASE, x2))
            if fail_on_pwrite is not None and len(pwrite_calls) == fail_on_pwrite:
                uc_obj.reg_write(UC_ARM64_REG_X0, (1 << 64) - 5)  # -EIO
            else:
                data = bytes(uc_obj.mem_read(x1, x2))
                ok = proc.write(x3, data)
                uc_obj.reg_write(UC_ARM64_REG_X0, x2 if ok else (1 << 64) - 5)
        else:
            uc_obj.reg_write(UC_ARM64_REG_X0, (1 << 64) - 38)

    uc.hook_add(UC_HOOK_INTR, hook_svc)
    for fn in ctors:
        uc.reg_write(UC_ARM64_REG_SP, STACK_TOP - 0x100)
        uc.reg_write(UC_ARM64_REG_X30, STOP_ADDR)
        uc.emu_start(fn, STOP_ADDR, count=5_000_000)

    return result_buf.decode("utf8", "replace"), pwrite_calls


def run_hook_suite(raw: bytes, proc: SparseAppFw) -> None:
    uc = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    uc.mem_map(APPFW_BASE, 0x05100000)
    uc.mem_write(APPFW_BASE, raw[:RX_END])
    # Overlay modified pages from SparseAppFw (island + STUB+8 hook + .bss page)
    for pa, pg in proc.pages.items():
        if pa < APPFW_BASE + 0x05100000:
            uc.mem_write(pa, bytes(pg))
    # Map STUB_GOT page and SLOT_PAGE (.bss), plus a `ret` stub for Backup_write
    got_page = (APPFW_BASE + STUB_GOT) & ~(PAGESIZE - 1)
    uc.mem_map(got_page, PAGESIZE)
    uc.mem_map(APPFW_BASE + 0x08EB0000, PAGESIZE)
    STACK = 0x30000000
    BUF = 0x30001000
    FAKE_BK_WRITE = 0x30002000
    uc.mem_map(STACK - 0x10000, 0x20000)
    uc.mem_write(FAKE_BK_WRITE, b"\xc0\x03\x5f\xd6")  # ret
    uc.mem_write(APPFW_BASE + STUB_GOT, struct.pack("<Q", FAKE_BK_WRITE))
    UPPER = 0xA5A5A5A5A5A5A500

    def invoke(ret_va: int, bkid: int, val: int | None):
        if val is not None:
            uc.mem_write(BUF, struct.pack("<Q", UPPER | (val & 0xFF)))
            x2_in = BUF
        else:
            x2_in = 0
        uc.reg_write(UC_ARM64_REG_SP, STACK)
        uc.reg_write(UC_ARM64_REG_X30, APPFW_BASE + ret_va)
        if ret_va == THREAD_RET:
            uc.reg_write(UC_ARM64_REG_X0, bkid >> 16)
            uc.reg_write(UC_ARM64_REG_X1, bkid)
            uc.reg_write(UC_ARM64_REG_X2, x2_in)
            entry = APPFW_BASE + STUB
        else:
            uc.reg_write(UC_ARM64_REG_X0, bkid)
            uc.reg_write(UC_ARM64_REG_X1, x2_in)
            uc.reg_write(UC_ARM64_REG_X2, 1)
            entry = APPFW_BASE + WRAPPER
        uc.emu_start(entry, APPFW_BASE + ret_va, count=5000)
        x2_out = uc.reg_read(UC_ARM64_REG_X2)
        seen = struct.unpack("<Q", uc.mem_read(x2_out, 8))[0] if x2_out else None
        orig = struct.unpack("<Q", uc.mem_read(BUF, 8))[0] if val is not None else None
        return x2_out, seen, orig

    # 1. Picture Profile 0x02CF0053/4: 0..11 pass untouched, 12..15 clamp -> 0
    for bkid in (0x02CF0053, 0x02CF0054):
        for pp in range(0, 12):
            x2_out, seen, orig = invoke(WRAPPER_RETS[0], bkid, pp)
            assert x2_out == BUF and seen == (UPPER | pp) and orig == (UPPER | pp)
        for pp in (12, 13, 14, 15, 99):
            x2_out, seen, orig = invoke(WRAPPER_RETS[2], bkid, pp)
            assert x2_out == APPFW_BASE + SLOT_PP_WRK and seen == UPPER and orig == (UPPER | pp)
            x2_out, seen, orig = invoke(THREAD_RET, bkid, pp)
            assert x2_out == APPFW_BASE + SLOT_PP_THR and seen == UPPER and orig == (UPPER | pp)

    # 2. All 23 zero-clamped S3 LUT / Log / PPLUT / BaseSensitivity BKIDs across all 6 callers
    zero_bkids = (
        list(range(0x02CF1020, 0x02CF1026))
        + [0x02CF1030, 0x02CF1031, 0x02CF1033]
        + list(range(0x02CF1090, 0x02CF1098))
        + [0x02CF10FB, 0x02CF10FC]
        + list(range(0x02CF190F, 0x02CF1913))
    )
    assert len(zero_bkids) == 23
    for idx, bkid in enumerate(zero_bkids):
        ret_va = WRAPPER_RETS[idx % len(WRAPPER_RETS)]
        x2_out, seen, _ = invoke(ret_va, bkid, 0)
        assert x2_out == BUF and seen == UPPER
        x2_out, seen, orig = invoke(ret_va, bkid, 3)
        assert x2_out == APPFW_BASE + SLOT_ZERO_WRK and seen == UPPER and orig == (UPPER | 3)
        x2_out, seen, orig = invoke(THREAD_RET, bkid, 7)
        assert x2_out == APPFW_BASE + SLOT_ZERO_THR and seen == UPPER and orig == (UPPER | 7)

    # 3. Unrelated BKIDs, NULL pointer, unknown caller pass untouched
    for bkid in (0x02CF0055, 0x02CF1026, 0x02CF1032, 0x02CF108F, 0x02CF1098, 0x02CF1913):
        x2_out, seen, _ = invoke(WRAPPER_RETS[0], bkid, 5)
        assert x2_out == BUF and seen == (UPPER | 5)
    x2_out, seen, _ = invoke(THREAD_RET, 0x02CF1020, None)
    assert x2_out == 0 and seen is None

    uc.mem_write(BUF, struct.pack("<Q", UPPER | 9))
    uc.reg_write(UC_ARM64_REG_SP, STACK)
    uc.reg_write(UC_ARM64_REG_X1, 0x02CF1020)
    uc.reg_write(UC_ARM64_REG_X2, BUF)
    uc.reg_write(UC_ARM64_REG_X30, APPFW_BASE + 0x01234568)
    uc.emu_start(APPFW_BASE + STUB, APPFW_BASE + 0x01234568, count=5000)
    assert uc.reg_read(UC_ARM64_REG_X2) == BUF

    # 4. Chaining after STUB+0 (bkclamp3 / camid style jump to STUB+4)
    uc.mem_write(BUF, struct.pack("<Q", UPPER | 1))
    uc.reg_write(UC_ARM64_REG_SP, STACK)
    uc.reg_write(UC_ARM64_REG_X1, 0x02CF1020)
    uc.reg_write(UC_ARM64_REG_X2, BUF)
    uc.reg_write(UC_ARM64_REG_X30, APPFW_BASE + THREAD_RET)
    uc.reg_write(UC_ARM64_REG_X16, APPFW_BASE + STUB_PAGE)
    uc.emu_start(APPFW_BASE + STUB + 4, APPFW_BASE + THREAD_RET, count=5000)
    assert uc.reg_read(UC_ARM64_REG_X2) == APPFW_BASE + SLOT_ZERO_THR
    assert struct.unpack("<Q", uc.mem_read(APPFW_BASE + SLOT_ZERO_THR, 8))[0] == UPPER

    print(f"lutclamp_s3 hook suite PASS ({len(zero_bkids)} zero-clamped + 2 PP BKIDs, 6 callers, chain OK)")


def main() -> int:
    appfw = Path(os.environ.get("S3_APPFW_SO", ""))
    if not appfw.is_file():
        raise SystemExit("Set S3_APPFW_SO=/path/to/appFw.so")
    raw = appfw.read_bytes()
    assert hashlib.sha256(raw).hexdigest() == S3_SHA
    proc = SparseAppFw(raw)

    l36 = HELPER_S3 / "libJit_s3_LC36.so"
    l37 = HELPER_S3 / "libJit_s3_LC37.so"
    l38 = HELPER_S3 / "libJit_s3_LC38.so"

    t, pw = run_pb_elf(l36, proc)
    assert "verdict: READY" in t and not pw
    t, pw = run_pb_elf(l37, proc)
    assert "DONE: every site holds the target bytes (apply)" in t
    assert pw[-1][0] == HOOK_VA, f"hook must be written last: {pw[-1]}"
    t, pw = run_pb_elf(l36, proc)
    assert "verdict: APPLIED" in t and not pw

    run_hook_suite(raw, proc)

    bad_proc = SparseAppFw(raw)
    bad_proc.write(APPFW_BASE + STUB, b"\x00\x00\x00\x00")
    t, pw = run_pb_elf(l37, bad_proc)
    assert "!! refused:" in t and not pw

    rb_proc = SparseAppFw(raw)
    t, _ = run_pb_elf(l37, rb_proc, fail_on_pwrite=4)
    assert "NOT DONE: a step failed; every site this run touched was put back" in t
    assert rb_proc.read(APPFW_BASE + HOOK_VA, 4) == raw[HOOK_VA:HOOK_VA + 4]
    assert rb_proc.read(APPFW_BASE + CAVE, 16) == raw[CAVE:CAVE + 16]

    t, pw = run_pb_elf(l38, proc)
    assert "DONE: every site holds the target bytes (put back)" in t
    assert pw[0][0] == HOOK_VA, f"hook must be restored first: {pw[0]}"
    assert proc.read(APPFW_BASE + HOOK_VA, 4) == raw[HOOK_VA:HOOK_VA + 4]
    assert proc.read(APPFW_BASE + CAVE, 320) == raw[CAVE:CAVE + 320]
    t, _ = run_pb_elf(l36, proc)
    assert "verdict: READY" in t
    print("lutclamp_s3_v1 Unicorn suite PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
