"""Unicorn AArch64 emulation tests for camid_bkclamp_s3_v1 (W36 check / W37 apply / W38 put back)
and live execution of the hooked Backup_write stub (0x16d9100).

OFFLINE-EMULATED ONLY — NOT YET RUN ON PHYSICAL HARDWARE.
"""
from __future__ import annotations

import hashlib
import io
import json
import struct
import sys
from pathlib import Path

from elftools.elf.elffile import ELFFile
from unicorn import UC_ARCH_ARM64, UC_HOOK_CODE, UC_HOOK_INTR, UC_MODE_ARM, Uc
from unicorn.arm64_const import (
    UC_ARM64_REG_CPACR_EL1,
    UC_ARM64_REG_LR,
    UC_ARM64_REG_PC,
    UC_ARM64_REG_SP,
    UC_ARM64_REG_W1,
    UC_ARM64_REG_X0,
    UC_ARM64_REG_X1,
    UC_ARM64_REG_X2,
    UC_ARM64_REG_X3,
    UC_ARM64_REG_X8,
    UC_ARM64_REG_X16,
    UC_ARM64_REG_X17,
)

ROOT = Path(__file__).resolve().parents[3]
DESIGN_PATH = ROOT / "windows/tools/modding/designs/camid_bkclamp_s3_v1.json"
S3_SHA = "eba89299273542e9de89d64f3bd380114b2b9df67a246a6927cd7a83f2043781"

STUB = 0x16D9100
STUB_GOT = 0x59A3E60
WORKER_RET = 0x301EE7C
THREAD_RET = 0x35B5D54
SLOT_A = 0x08EA2010
SLOT_B = 0x08EA2018

BKID_REEL = 0x02CF173E
BKID_NAMING = 0x02CF02A7

APP_BASE = 0x10000000
LIB_BASE = 0x40000000


def _align_up(v: int, a: int = 0x1000) -> int:
    return (v + a - 1) & ~(a - 1)


def run_pb(so_path: Path, appfw: bytes, maps_override: str | None = None,
           patch_va: dict[int, bytes] | None = None, fail_write: int | None = None,
           unseen_write: int | None = None) -> tuple[str, dict[int, int], bytearray]:
    """Run W36/W37/W38 ELF constructor in Unicorn against mapped regions of appFw.so."""
    patch_va = patch_va or {}
    seg0_buf = bytearray(0x3600000)
    for start, size in (
        (0x0, 0x1000),
        (0x16B0000, 0x30000),
        (0x35B5000, 0x1000),
    ):
        seg0_buf[start:start + size] = appfw[start:start + size]
    for va, data in patch_va.items():
        seg0_buf[va:va + len(data)] = data

    raw = so_path.read_bytes()
    ef = ELFFile(io.BytesIO(raw))
    uc = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    uc.reg_write(UC_ARM64_REG_CPACR_EL1, 3 << 20)
    max_v = max(s["p_vaddr"] + s["p_memsz"] for s in ef.iter_segments() if s["p_type"] == "PT_LOAD")
    uc.mem_map(LIB_BASE, _align_up(max_v + 0x10000))
    for s in ef.iter_segments():
        if s["p_type"] == "PT_LOAD":
            uc.mem_write(LIB_BASE + s["p_vaddr"], raw[s["p_offset"]:s["p_offset"] + s["p_filesz"]])
    rela = ef.get_section_by_name(".rela.dyn")
    if rela is not None:
        for rel in rela.iter_relocations():
            if rel["r_info_type"] == 1027:
                uc.mem_write(LIB_BASE + rel["r_offset"], struct.pack("<Q", LIB_BASE + rel["r_addend"]))

    uc.mem_map(APP_BASE, len(seg0_buf))
    uc.mem_write(APP_BASE, bytes(seg0_buf))

    stack = 0x70000000
    ret_addr = 0x7F000000
    uc.mem_map(stack - 0x40000, 0x50000)
    uc.mem_map(ret_addr, 0x1000)

    maps_text = maps_override or (
        f"{APP_BASE:x}-{APP_BASE + len(seg0_buf):x} r-xp 00000000 fc:8f 108743                         /usr/lib/appFw.so\n"
    )
    maps_bytes = maps_text.encode("utf8")
    fds: dict[int, tuple[str, int]] = {}
    next_fd = [10]
    res_chunks: list[bytes] = []
    pwrite_sites: dict[int, int] = {}
    wr_n = [0]

    def on_svc(u: Uc, intno: int, _) -> None:
        if intno != 2:
            return
        nr = u.reg_read(UC_ARM64_REG_X8)
        x0 = u.reg_read(UC_ARM64_REG_X0)
        x1 = u.reg_read(UC_ARM64_REG_X1)
        x2 = u.reg_read(UC_ARM64_REG_X2)
        x3 = u.reg_read(UC_ARM64_REG_X3)
        if nr == 56:  # openat
            path = bytes(u.mem_read(x1, 256)).split(b"\0", 1)[0].decode("utf8", "replace")
            if path in ("/proc/self/maps", "/proc/self/mem") or path.endswith("readcheck_result.txt"):
                fd = next_fd[0]
                next_fd[0] += 1
                fds[fd] = (path, 0)
                u.reg_write(UC_ARM64_REG_X0, fd)
            else:
                u.reg_write(UC_ARM64_REG_X0, (-2) & 0xFFFFFFFFFFFFFFFF)
        elif nr == 63:  # read
            path, pos = fds.get(x0, ("", 0))
            if path == "/proc/self/maps":
                chunk = maps_bytes[pos:pos + x2]
                fds[x0] = (path, pos + len(chunk))
                u.mem_write(x1, chunk)
                u.reg_write(UC_ARM64_REG_X0, len(chunk))
            else:
                u.reg_write(UC_ARM64_REG_X0, 0)
        elif nr == 67:  # pread64
            u.mem_write(x1, bytes(u.mem_read(x3, x2)))
            u.reg_write(UC_ARM64_REG_X0, x2)
        elif nr == 68:  # pwrite64
            wr_n[0] += 1
            if fail_write and wr_n[0] == fail_write:
                u.reg_write(UC_ARM64_REG_X0, (-5) & 0xFFFFFFFFFFFFFFFF)
                return
            data = bytes(u.mem_read(x1, x2))
            if not (unseen_write and wr_n[0] == unseen_write):
                u.mem_write(x3, data)
            pwrite_sites[x3 - APP_BASE] = pwrite_sites.get(x3 - APP_BASE, 0) + 1
            u.reg_write(UC_ARM64_REG_X0, x2)
        elif nr == 64:  # write
            if fds.get(x0, ("", 0))[0].endswith("readcheck_result.txt"):
                res_chunks.append(bytes(u.mem_read(x1, x2)))
            u.reg_write(UC_ARM64_REG_X0, x2)
        elif nr == 57:  # close
            fds.pop(x0, None)
            u.reg_write(UC_ARM64_REG_X0, 0)
        elif nr == 174:  # geteuid
            u.reg_write(UC_ARM64_REG_X0, 0)
        else:
            u.reg_write(UC_ARM64_REG_X0, 0)

    uc.hook_add(UC_HOOK_INTR, on_svc)
    init_arr = ef.get_section_by_name(".init_array")
    ctors = struct.unpack(f"<{init_arr['sh_size'] // 8}Q", uc.mem_read(LIB_BASE + init_arr["sh_addr"], init_arr["sh_size"]))
    for c in ctors:
        uc.reg_write(UC_ARM64_REG_SP, stack)
        uc.reg_write(UC_ARM64_REG_LR, ret_addr)
        uc.emu_start(c, ret_addr, count=2_000_000)

    out_mem = bytearray(uc.mem_read(APP_BASE, len(seg0_buf)))
    return b"".join(res_chunks).decode("utf8", "replace"), pwrite_sites, out_mem


def test_backup_write_clamp(applied_seg0: bytes | bytearray) -> None:
    """Execute the hooked Backup_write stub + island at APP_BASE + STUB in Unicorn."""
    uc = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    uc.reg_write(UC_ARM64_REG_CPACR_EL1, 3 << 20)
    uc.mem_map(APP_BASE, 0x9000000)
    uc.mem_write(APP_BASE, bytes(applied_seg0))

    backup_fn = APP_BASE + 0x7000000
    payload_addr = APP_BASE + 0x7010000
    uc.mem_write(APP_BASE + STUB_GOT, struct.pack("<Q", backup_fn))
    uc.mem_write(backup_fn, struct.pack("<I", 0xD65F03C0))  # RET

    seen_calls: list[tuple[int, int, bytes | None]] = []

    def on_backup_fn(u: Uc, _a: int, _s: int, _) -> None:
        w1 = u.reg_read(UC_ARM64_REG_W1)
        x2 = u.reg_read(UC_ARM64_REG_X2)
        pl = bytes(u.mem_read(x2, 8)) if x2 else None
        seen_calls.append((w1, x2, pl))
        u.reg_write(UC_ARM64_REG_X0, 0)

    uc.hook_add(UC_HOOK_CODE, on_backup_fn, begin=backup_fn, end=backup_fn)

    def invoke(bkid: int, orig: bytes | None, ret_off: int) -> tuple[int, int, bytes | None, bytes | None]:
        seen_calls.clear()
        if orig is not None:
            uc.mem_write(payload_addr, orig)
        uc.reg_write(UC_ARM64_REG_SP, APP_BASE + 0x7020000)
        uc.reg_write(UC_ARM64_REG_X0, bkid >> 16)
        uc.reg_write(UC_ARM64_REG_X1, bkid)
        uc.reg_write(UC_ARM64_REG_X2, payload_addr if orig is not None else 0)
        uc.reg_write(UC_ARM64_REG_LR, APP_BASE + ret_off)
        uc.emu_start(APP_BASE + STUB, APP_BASE + ret_off, count=200)
        assert uc.reg_read(UC_ARM64_REG_PC) == APP_BASE + ret_off
        assert len(seen_calls) == 1
        assert uc.reg_read(UC_ARM64_REG_X16) == APP_BASE + STUB_GOT
        assert uc.reg_read(UC_ARM64_REG_X17) == backup_fn
        w1, x2_seen, pl_seen = seen_calls[0]
        after_orig = bytes(uc.mem_read(payload_addr, 8)) if orig is not None else None
        return w1, x2_seen, pl_seen, after_orig

    hi = bytes.fromhex("11223344556677")
    # 1. BKID 0x02cf173e: 0x00 and 0x01 -> 0x02 (OFF); 0x02 and 0x03 -> unchanged
    for caller, slot_va in ((WORKER_RET, SLOT_A), (THREAD_RET, SLOT_B)):
        for in_b, exp_b, expect_clamped in ((0, 2, True), (1, 2, True), (2, 2, False), (3, 3, False)):
            orig = bytes([in_b]) + hi
            w1, x2s, pls, after_orig = invoke(BKID_REEL, orig, caller)
            assert after_orig == orig, "original payload buffer was mutated!"
            assert w1 == BKID_REEL
            if expect_clamped:
                assert x2s == APP_BASE + slot_va and pls == bytes([exp_b]) + hi, (hex(x2s), pls)
            else:
                assert x2s == payload_addr and pls == orig

    # 2. BKID 0x02cf02a7: 0x01/0x02 -> 0x00 (STANDARD); 0x00 -> unchanged
    for caller, slot_va in ((WORKER_RET, SLOT_A), (THREAD_RET, SLOT_B)):
        for in_b, expect_clamped in ((1, True), (2, True), (0, False)):
            orig = bytes([in_b]) + hi
            w1, x2s, pls, after_orig = invoke(BKID_NAMING, orig, caller)
            assert after_orig == orig
            if expect_clamped:
                assert x2s == APP_BASE + slot_va and pls == bytes([0]) + hi
            else:
                assert x2s == payload_addr and pls == orig

    # 3. Unknown caller -> unchanged even on matching BKID
    orig = bytes([0]) + hi
    _, x2s, pls, _ = invoke(BKID_REEL, orig, 0x1234560)
    assert x2s == payload_addr and pls == orig

    # 4. Unrelated BKID (e.g. 0x02cf1020, 0x02cf177e) -> unchanged
    for bkid in (0x02CF1020, 0x02CF177E):
        orig = bytes([0]) + hi
        _, x2s, pls, _ = invoke(bkid, orig, WORKER_RET)
        assert x2s == payload_addr and pls == orig

    # 5. NULL payload pointer -> unchanged
    _, x2s, pls, _ = invoke(BKID_REEL, None, WORKER_RET)
    assert x2s == 0 and pls is None


def main() -> int:
    appfw_path = Path(sys.argv[1])
    appfw = appfw_path.read_bytes()
    assert hashlib.sha256(appfw).hexdigest() == S3_SHA

    helper_s3 = ROOT / "windows/tools/camera_tests/CT6_memory_read_check/helper_s3"
    w36, w37, w38 = (
        helper_s3 / "libJit_s3_camid_bk36.so",
        helper_s3 / "libJit_s3_camid_bk37.so",
        helper_s3 / "libJit_s3_camid_bk38.so",
    )

    # 1. W36 at stock -> READY
    txt, wr, _ = run_pb(w36, appfw)
    assert "verdict: READY" in txt and not wr, txt

    # 2. W37 apply -> DONE; cave before hook, exact writes
    txt, wr, applied = run_pb(w37, appfw)
    assert "DONE: every site holds the target bytes (apply)" in txt, txt
    assert STUB in wr and all(0x016B1210 <= a < 0x016B12D0 or a == STUB for a in wr), wr

    # 3. W36 after apply -> APPLIED
    txt, wr2, _ = run_pb(w36, appfw, patch_va={a: bytes(applied[a:a + 16]) for a in wr})
    assert "verdict: APPLIED" in txt and not wr2, txt

    # 4. Exclusion guard: refused if bkclamp3_s3_v1 already hooked STUB
    txt, wr_ex, _ = run_pb(w37, appfw, patch_va={STUB: b"\x00\x00\x00\x00"})
    assert "refused" in txt and not wr_ex, txt

    # 5. W38 putback -> DONE & bit-exact stock
    des = json.loads(DESIGN_PATH.read_text(encoding="utf8"))
    applied_patches = {int(p["va"], 16): bytes.fromhex(p["new"]) for p in des["patches"]}
    txt, wr3, after_pb = run_pb(w38, appfw, patch_va=applied_patches)
    assert "DONE: every site holds the target bytes (put back)" in txt and len(wr3) == len(wr), txt
    assert after_pb[STUB:STUB + 4] == appfw[STUB:STUB + 4]
    assert after_pb[0x016B1210:0x016B12D0] == appfw[0x016B1210:0x016B12D0]

    # 6. Rollback on fail_write / unseen_write at every write index for apply & putback
    n_sites = len(wr)
    for idx in range(1, n_sites + 1):
        t_f, _, mem_f = run_pb(w37, appfw, fail_write=idx)
        assert "NOT DONE:" in t_f and mem_f[0x016B1210:0x016B12D0] == appfw[0x016B1210:0x016B12D0] and mem_f[STUB:STUB + 4] == appfw[STUB:STUB + 4], t_f
        t_u, _, mem_u = run_pb(w37, appfw, unseen_write=idx)
        assert "NOT DONE:" in t_u and mem_u[0x016B1210:0x016B12D0] == appfw[0x016B1210:0x016B12D0] and mem_u[STUB:STUB + 4] == appfw[STUB:STUB + 4], t_u
        t_p, _, mem_p = run_pb(w38, appfw, patch_va=applied_patches, fail_write=idx)
        assert "NOT DONE:" in t_p and mem_p[STUB:STUB + 4] == applied[STUB:STUB + 4] and mem_p[0x016B1210:0x016B12D0] == applied[0x016B1210:0x016B12D0], t_p

    # 7. Execute hooked Backup_write stub in Unicorn across all clamp/passthrough paths
    test_backup_write_clamp(applied)
    print(f"camid_bkclamp_s3_v1: W36/W37/W38 ({n_sites} writes + {3 * n_sites} rollbacks) + live Backup_write clamp emulation ALL PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
