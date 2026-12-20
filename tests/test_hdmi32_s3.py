"""Offline tests and Unicorn emulation for hdmi32_s3_v1 & hdmi32_pro_s3_v1 (A7S III 5.01).

Status: OFFLINE-EMULATED ONLY — NOT YET RUN ON PHYSICAL HARDWARE.

Always runs (no firmware files required):
  - Design JSONs, generated C headers, SHA-256 library pins, ELF DT_NEEDED checks
  - Disjointness from stock/open-gate designs (lcdratio32_s3_v1, lcdcycle_s3_v3, ddxbase_s3_v1, ogsq_s3_v5)
  - s3_run / s3_apply / desktop/kit_options.json / launcher wiring and dry-run/selftest CLI
  - Full AArch64 Unicorn emulation of all 6 compiled .so binaries (m43..m48):
    read-only check, apply, idempotency, putback, guard/site refusals, and readback-failure rollbacks

Runs additionally when A7S III 5.01 cpapp-b.bin is provided via A7S3_CPAPP_B / S3_CPAPP (or windows/work/extracted/...):
  - Full ARM32 Thumb-2 Unicorn execution on real cpapp-b.bin patched by m44 + m47 ELFs:
    picture_ratio (0x1e4f64), desqueeze_ratio (0x1e4e50, codes 1..4 incl. stock 1.8x),
    hdmi_desqueeze_ratio (0x1e5364), 2.0x 4:3 centre crop disable (0x6122b8),
    pillarbox_rect_3x2, should_apply_3x2, VDF Cinema OSD hook (0x1e517c), and chunk 0x17 OSD hook (0x61033c).
"""
import hashlib
import json
import os
import struct
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CT6 = ROOT / "windows/tools/camera_tests/CT6_memory_read_check"
DES = ROOT / "windows/tools/modding/designs"
HLP = CT6 / "helper"
HS3 = CT6 / "helper_s3"
BASE = 0x108000
DRV_GLOBAL = 0x012A4BA8

sys.path.insert(0, str(CT6))
import s3_apply  # noqa: E402
import ct1_common as c  # noqa: E402
import s3_run  # noqa: E402

try:
    from unicorn import (
        Uc,
        UC_ARCH_ARM,
        UC_ARCH_ARM64,
        UC_ERR_FETCH_PROT,
        UC_ERR_WRITE_PROT,
        UC_HOOK_CODE,
        UC_HOOK_INTR,
        UC_MODE_ARM,
        UC_MODE_THUMB,
        UC_PROT_ALL,
        UC_PROT_READ,
        UC_PROT_WRITE,
        UcError,
    )
    from unicorn import arm64_const as A64
    from unicorn import arm_const as R32
    HAS_UNICORN = True
except ImportError:
    HAS_UNICORN = False

try:
    from capstone import Cs, CS_ARCH_ARM, CS_MODE_THUMB
    HAS_CAPSTONE = True
except ImportError:
    HAS_CAPSTONE = False

try:
    import Cryptodome  # noqa: F401
    HAS_CRYPTO = True
except ImportError:
    try:
        import Crypto  # noqa: F401
        HAS_CRYPTO = True
    except ImportError:
        HAS_CRYPTO = False


def _find_cpapp():
    candidates = []
    for var in ("A7S3_CPAPP_B", "S3_CPAPP"):
        if os.environ.get(var):
            candidates.append(Path(os.environ[var]))
    candidates.append(ROOT / "windows/work/extracted/a7s3_501/0700_part_image/dev/nflasha8/cpapp-b.bin")
    candidates.append(ROOT / "windows/work/extracted/a7s3_501/0700_part_image/dev/nflasha8_unpacked/cpapp-b.bin")
    for p in candidates:
        if p.is_file():
            return p
    return None


def _elf_needed(so_path):
    elf = so_path.read_bytes()
    off, es, num = struct.unpack_from("<Q", elf, 0x20)[0], *struct.unpack_from("<HH", elf, 0x36)
    ph = [struct.unpack_from("<IIQQQQQQ", elf, off + k * es) for k in range(num)]
    va2off = lambda va: next(p[2] + va - p[3] for p in ph if p[0] == 1 and p[3] <= va < p[3] + p[5])
    dyn = next(p for p in ph if p[0] == 2)
    tags, needed = {}, []
    for o in range(dyn[2], dyn[2] + dyn[5], 16):
        t, v = struct.unpack_from("<qQ", elf, o)
        if t == 0:
            break
        needed.append(v) if t == 1 else tags.__setitem__(t, v)
    cstr = lambda o: elf[o:elf.index(b"\0", o)].decode()
    return [cstr(va2off(tags[5]) + n) for n in needed]


def _load_elf_arm64(so_path):
    elf = so_path.read_bytes()
    off, es, num = struct.unpack_from("<Q", elf, 0x20)[0], *struct.unpack_from("<HH", elf, 0x36)
    ph = [struct.unpack_from("<IIQQQQQQ", elf, off + k * es) for k in range(num)]
    SOB, STUB, BUF, PHYS, STACK, STOP = 0x10000000, 0x20000000, 0x30000000, 0x410000000, 0x40000000, 0x50000000
    mu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    mu.reg_write(A64.UC_ARM64_REG_CPACR_EL1, mu.reg_read(A64.UC_ARM64_REG_CPACR_EL1) | (3 << 20))
    for base, size in ((SOB, 0x100000), (STUB, 0x1000), (STACK, 0x100000), (STOP, 0x1000)):
        mu.mem_map(base, size)
    mu.mem_map(BUF, 0x2000, UC_PROT_READ)
    for p in ph:
        if p[0] == 1:
            mu.mem_write(SOB + p[3], elf[p[2]:p[2] + p[5]])
    va2off = lambda va: next(p[2] + va - p[3] for p in ph if p[0] == 1 and p[3] <= va < p[3] + p[5])
    dyn = next(p for p in ph if p[0] == 2)
    tags, needed = {}, []
    for o in range(dyn[2], dyn[2] + dyn[5], 16):
        t, v = struct.unpack_from("<qQ", elf, o)
        if t == 0:
            break
        needed.append(v) if t == 1 else tags.__setitem__(t, v)
    cstr = lambda o: elf[o:elf.index(b"\0", o)].decode()
    assert [cstr(va2off(tags[5]) + n) for n in needed] == ["libsencore.so"]
    name = lambda i: cstr(va2off(tags[5]) + struct.unpack_from("<I", elf, va2off(tags[6]) + 24 * i)[0])
    stubs = {"_Z9dmm_allocjPj": STUB, "_Z8dmm_freej": STUB + 16, "sen_dma_transfer": STUB + 32}
    for a in stubs.values():
        mu.mem_write(a, struct.pack("<I", 0xD65F03C0))
    for t, s in ((7, 8), (23, 2)):
        for o in range(va2off(tags[t]), va2off(tags[t]) + tags[s], 24) if t in tags else ():
            where, info, add = struct.unpack_from("<QQq", elf, o)
            val = SOB + add if info & 0xFFFFFFFF == 1027 else stubs[name(info >> 32)]
            mu.mem_write(SOB + where, struct.pack("<Q", val))
    init = [struct.unpack("<Q", mu.mem_read(SOB + tags[25] + o, 8))[0] for o in range(0, tags[27], 8)]
    return mu, SOB, STUB, BUF, PHYS, STACK, STOP, init


def _run_elf(so_path, ram, read_only=False, fail_readback_after=None, capture_snapshots=False):
    mu, _SOB, STUB, BUF, PHYS, STACK, STOP, init = _load_elf_arm64(so_path)
    st = {
        "out": bytearray(), "writes": [], "alloc": 0, "n_writes": 0,
        "corrupt_next_read": False, "fds": {}, "buf_prot": UC_PROT_READ,
        "snapshots": [bytes(ram)] if capture_snapshots else None,
    }
    X = lambda n: getattr(A64, "UC_ARM64_REG_X%d" % n)

    def hook_code(uc, addr, _sz, _):
        if addr == STUB:
            uc.mem_write(uc.reg_read(X(1)), struct.pack("<I", 0x42))
            uc.reg_write(X(0), PHYS)
            st["alloc"] += 1
        elif addr == STUB + 16:
            assert uc.reg_read(X(0)) == 0x42
            uc.reg_write(X(0), 0)
            st["alloc"] -= 1
        elif addr == STUB + 32:
            d, src, dst, n = (uc.reg_read(X(i)) for i in range(4))
            if d == 0:
                assert dst == PHYS and src >= BASE and src + n <= BASE + len(ram)
                data = bytearray(ram[src - BASE:src - BASE + n])
                if st["corrupt_next_read"]:
                    for i in range(len(data)):
                        data[i] ^= 0x55
                    st["corrupt_next_read"] = False
                uc.mem_protect(BUF, 0x2000, UC_PROT_READ | UC_PROT_WRITE)
                uc.mem_write(BUF, bytes(data))
                uc.mem_protect(BUF, 0x2000, st["buf_prot"])
            elif d == 1:
                assert not read_only, "READ-ONLY checker attempted DMA write!"
                assert src == PHYS and n == 64 and (dst & 63) == 0
                old_line = bytes(ram[dst - BASE:dst - BASE + 64])
                new_line = bytes(uc.mem_read(BUF, 64))
                diffs = [i for i in range(64) if old_line[i] != new_line[i]]
                ram[dst - BASE:dst - BASE + 64] = new_line
                st["writes"].append((dst, diffs))
                if st["snapshots"] is not None:
                    st["snapshots"].append(bytes(ram))
                st["n_writes"] += 1
                if fail_readback_after is not None and st["n_writes"] == fail_readback_after:
                    st["corrupt_next_read"] = True
            else:
                raise AssertionError("bad DMA dir %d" % d)
            uc.reg_write(X(0), 0)

    def hook_svc(uc, _i, _):
        nr, a0, a1, a2, a3, a4, a5 = (uc.reg_read(X(i)) for i in (8, 0, 1, 2, 3, 4, 5))
        if nr == 56:
            raw = uc.mem_read(a1, 128)
            path = raw[:raw.index(0)].decode()
            if path == "/dev/mem":
                if read_only:
                    assert (a2 & 3) == 0, "checker must open /dev/mem O_RDONLY!"
                r = 4
            elif path.endswith("readcheck_result.txt"):
                r = 3
            elif path.startswith("/proc/"):
                r = 5
                st["fds"][5] = [b"im.elf\x00", 0]
            else:
                r = -2
        elif nr == 63:
            if a0 in st["fds"]:
                buf, pos = st["fds"][a0]
                chunk = buf[pos:pos + a2]
                if chunk:
                    uc.mem_write(a1, chunk)
                st["fds"][a0][1] = pos + len(chunk)
                r = len(chunk)
            else:
                r = 0
        elif nr == 64:
            if a0 == 3:
                st["out"].extend(uc.mem_read(a1, a2))
            r = a2
        elif nr == 57:
            st["fds"].pop(a0, None)
            r = 0
        elif nr == 222:
            assert a4 == 4 and a5 == PHYS
            if read_only:
                assert a2 == 1
            st["buf_prot"] = (UC_PROT_READ | UC_PROT_WRITE) if (a2 & 2) else UC_PROT_READ
            uc.mem_protect(BUF, 0x2000, st["buf_prot"])
            r = BUF
        elif nr in (61, 78, 160, 215, 172, 173, 174, 175, 176, 177):
            r = 0 if nr != 172 else 100
        else:
            raise AssertionError("unexpected syscall %d" % nr)
        uc.reg_write(X(0), r & 0xFFFFFFFFFFFFFFFF)

    mu.hook_add(UC_HOOK_CODE, hook_code, begin=STUB, end=STUB + 64)
    mu.hook_add(UC_HOOK_INTR, hook_svc)
    for fn in init:
        mu.reg_write(A64.UC_ARM64_REG_SP, STACK + 0xF0000)
        mu.reg_write(A64.UC_ARM64_REG_X30, STOP)
        mu.emu_start(fn, STOP)
    assert st["alloc"] == 0
    return st["out"].decode(), st


def _synth_buffer(designs):
    max_end = max(int(e["ram_address"], 16) + 16 for d in designs for e in d["sites"] + d["guards"])
    buf = bytearray((max_end - BASE + 0x1FFF) & ~0xFFF)
    for d in designs:
        seen = set()
        for s in d["sites"]:
            a = int(s["ram_address"], 16) - BASE
            if a not in seen:
                buf[a:a + 4] = bytes.fromhex(s["old"])
                seen.add(a)
        for g in d["guards"]:
            a = int(g["ram_address"], 16) - BASE
            b = bytes.fromhex(g["bytes"])
            buf[a:a + len(b)] = b
    return bytes(buf)


def _setup_arm32(ram_bytes):
    mu = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    mu.reg_write(R32.UC_ARM_REG_C1_C0_2, mu.reg_read(R32.UC_ARM_REG_C1_C0_2) | (0xF << 20))
    mu.reg_write(R32.UC_ARM_REG_FPEXC, 0x40000000)
    fw_start = BASE & ~0xFFF
    fw_size = (BASE - fw_start + len(ram_bytes) + 0xFFF) & ~0xFFF
    fw_end = fw_start + fw_size
    for r_lo, r_hi, prot in (
        (fw_start, 0xAE4000, UC_PROT_ALL),
        (0xAE4000, 0xEF8000, UC_PROT_READ),
        (0xEF8000, fw_end, UC_PROT_READ | UC_PROT_WRITE),
    ):
        a, b = max(r_lo, fw_start), min(r_hi, fw_end)
        if b > a:
            mu.mem_map(a, b - a, prot)
    mu.mem_write(BASE, ram_bytes)
    for base_m, sz in ((0x012A4000, 0x2000), (0x20000000, 0x40000), (0x20100000, 0x10000), (0x30000000, 0x10000)):
        mu.mem_map(base_m, sz)
    return mu


def _call_picture_ratio(img, panel_w, panel_h, panel_type, aspect_idx, fit):
    mu = _setup_arm32(img)
    SP, OUT, STOP = 0x20020000, 0x20030000, 0x3000F000
    mu.mem_write(SP, struct.pack("<III", fit, 0, OUT))
    mu.mem_write(OUT, b"\xaa" * 8)
    mu.reg_write(R32.UC_ARM_REG_SP, SP)
    mu.reg_write(R32.UC_ARM_REG_LR, STOP | 1)
    mu.reg_write(R32.UC_ARM_REG_R1, (panel_h << 16) | panel_w)
    mu.reg_write(R32.UC_ARM_REG_R2, panel_type)
    mu.reg_write(R32.UC_ARM_REG_R3, aspect_idx)
    mu.emu_start(0x1E4F64 | 1, STOP, count=200)
    assert mu.reg_read(R32.UC_ARM_REG_PC) == STOP, f"did not return: pc={mu.reg_read(R32.UC_ARM_REG_PC):#x}"
    return struct.unpack("<HHHH", mu.mem_read(OUT, 8))


def _call_desqueeze_ratio(img, panel_w, panel_h, aspect, code):
    mu = _setup_arm32(img)
    OBJ, VTAB, CODE_PTR, SP, OUT, STUB, STOP = 0x20100000, 0x20101000, 0x20102000, 0x20020000, 0x20030000, 0x30001000, 0x3000F000
    mu.mem_write(CODE_PTR, bytes([code]))
    mu.mem_write(OBJ, struct.pack("<I", VTAB))
    mu.mem_write(VTAB + 0x798, struct.pack("<I", STUB | 1))
    mu.mem_write(VTAB + 0x6C8, struct.pack("<I", (STUB + 16) | 1))
    mu.mem_write(STUB, b"\x42\xf2\x00\x00\xc2\xf2\x10\x00\x70\x47")
    mu.mem_write(STUB + 16, b"\x00\x20\x70\x47")

    def hook_stub(uc, addr, _sz, _):
        if addr == STUB:
            uc.reg_write(R32.UC_ARM_REG_R0, CODE_PTR)
        elif addr == STUB + 16:
            uc.reg_write(R32.UC_ARM_REG_R0, 0)

    mu.hook_add(UC_HOOK_CODE, hook_stub, begin=STUB, end=STUB + 32)
    mu.mem_write(SP + 8, struct.pack("<III", OUT, OBJ, 0))
    mu.reg_write(R32.UC_ARM_REG_SP, SP)
    mu.reg_write(R32.UC_ARM_REG_LR, STOP | 1)
    mu.reg_write(R32.UC_ARM_REG_R1, (panel_h << 16) | panel_w)
    mu.reg_write(R32.UC_ARM_REG_R3, aspect)
    mu.emu_start(0x1E4E50 | 1, STOP, count=200)
    assert mu.reg_read(R32.UC_ARM_REG_PC) == STOP
    return struct.unpack("<HHHH", mu.mem_read(OUT, 8))


def _call_hdmi_desqueeze(img, panel_w, panel_h, code, scan_type=0, aspect_ret=2):
    mu = _setup_arm32(img)
    OBJ, VTAB, CODE_PTR, SP, OUT, STUB, STOP = 0x20100000, 0x20101000, 0x20102000, 0x20020000, 0x20030000, 0x30001000, 0x3000F000
    mu.mem_write(CODE_PTR, bytes([code]))
    mu.mem_write(OBJ, struct.pack("<I", VTAB))
    mu.mem_write(VTAB + 0x798, struct.pack("<I", STUB | 1))
    mu.mem_write(VTAB + 0x490, struct.pack("<I", (STUB + 16) | 1))
    mu.mem_write(VTAB + 0x450, struct.pack("<I", (STUB + 32) | 1))
    mu.mem_write(VTAB + 0x6C8, struct.pack("<I", (STUB + 48) | 1))
    for off in (0, 16, 32, 48):
        mu.mem_write(STUB + off, b"\x70\x47")

    def hook_stub(uc, addr, _sz, _):
        if addr == STUB:
            uc.reg_write(R32.UC_ARM_REG_R0, CODE_PTR)
        elif addr == STUB + 16:
            uc.reg_write(R32.UC_ARM_REG_R0, scan_type)
        elif addr == STUB + 32:
            uc.reg_write(R32.UC_ARM_REG_R0, aspect_ret)
        elif addr == STUB + 48:
            uc.reg_write(R32.UC_ARM_REG_R0, 0)

    mu.hook_add(UC_HOOK_CODE, hook_stub, begin=STUB, end=STUB + 64)
    mu.mem_write(OUT, struct.pack("<HHHH", 0, 0, panel_w, panel_h))
    mu.mem_write(SP, struct.pack("<I", OBJ))
    mu.reg_write(R32.UC_ARM_REG_SP, SP)
    mu.reg_write(R32.UC_ARM_REG_LR, STOP | 1)
    mu.reg_write(R32.UC_ARM_REG_R2, (panel_h << 16) | panel_w)
    mu.reg_write(R32.UC_ARM_REG_R3, OUT)
    mu.reg_write(R32.UC_ARM_REG_R4, 8)
    mu.emu_start(0x1E5364 | 1, STOP, count=200)
    assert mu.reg_read(R32.UC_ARM_REG_PC) == STOP
    return struct.unpack("<HHHH", mu.mem_read(OUT, 8))


def _call_crop20(img):
    mu = _setup_arm32(img)
    OUT, CFG, OBJ, VTAB, CODE_PTR, STUB, STOP = 0x20030000, 0x20031000, 0x20100000, 0x20101000, 0x20102000, 0x30001000, 0x3000F000
    mu.mem_write(OUT + 8, struct.pack("<HHHHH", 0, 0, 1920, 1080, 1920))
    mu.mem_write(CFG + 0x1E, bytes([2]))
    mu.mem_write(CODE_PTR, bytes([4]))
    mu.mem_write(OBJ, struct.pack("<I", VTAB))
    mu.mem_write(VTAB + 0x798, struct.pack("<I", STUB | 1))
    mu.mem_write(VTAB + 0x6C8, struct.pack("<I", (STUB + 16) | 1))
    mu.mem_write(STUB, b"\x70\x47")
    mu.mem_write(STUB + 16, b"\x70\x47")

    def hook_stub(uc, addr, _sz, _):
        if addr == STUB:
            uc.reg_write(R32.UC_ARM_REG_R0, CODE_PTR)
        elif addr == STUB + 16:
            uc.reg_write(R32.UC_ARM_REG_R0, 0)
        elif addr in (0x625856, 0x62817A, 0x628282):
            uc.reg_write(R32.UC_ARM_REG_R0, 1)
            uc.reg_write(R32.UC_ARM_REG_PC, uc.reg_read(R32.UC_ARM_REG_LR))

    mu.hook_add(UC_HOOK_CODE, hook_stub, begin=STUB, end=STUB + 32)
    for fn in (0x625856, 0x62817A, 0x628282):
        mu.hook_add(UC_HOOK_CODE, hook_stub, begin=fn, end=fn + 2)
    mu.reg_write(R32.UC_ARM_REG_SP, 0x20020000)
    mu.reg_write(R32.UC_ARM_REG_LR, STOP | 1)
    mu.reg_write(R32.UC_ARM_REG_R0, OUT)
    mu.reg_write(R32.UC_ARM_REG_R1, CFG)
    mu.reg_write(R32.UC_ARM_REG_R2, OBJ)
    mu.reg_write(R32.UC_ARM_REG_R3, 4)
    mu.emu_start(0x6122B8 | 1, STOP, count=200)
    assert mu.reg_read(R32.UC_ARM_REG_PC) == STOP
    return struct.unpack_from("<H", mu.mem_read(OUT + 0x10, 2))[0]


def _verify_thumb2_cfg(ram_bytes):
    """Static Thumb-2 CFG walk of every function touched by hdmi32_s3_v1:
    - every reachable instruction decodes cleanly inside [fn_lo, fn_hi)
    - no instruction overlaps another instruction or a tbb jump table
    - every tbb [pc, reg] is dominated by cmp reg, #imm + bhi with imm < tlen
    - every reachable node reaches an exit and the intra-function CFG is acyclic
    - no 32-bit instruction in modified aligned windows straddles a 4-byte boundary.
    """
    md = Cs(CS_ARCH_ARM, CS_MODE_THUMB)
    aligned_windows = (
        (0x1E4FD8, 0x1E4FF0),
        (0x1E53B4, 0x1E53BE),  # 0x1e53bc[2:] is unmodified high-halfword of stock 32-bit tbb.w @ 0x1e53be
        (0x1E4E78, 0x1E4E7E),  # 0x1e4e7c[2:] is unmodified high-halfword of stock 32-bit tbb.w @ 0x1e4e7e
        (0x1E4ED0, 0x1E4EE8),
    )
    fn_specs = (
        ("picture_ratio", 0x1E4F64, 0x1E5066, {0x1E5034, 0x1E504C, 0x1E5064}, set(), {0x1E4F76: 6}),
        ("hdmi_desqueeze_ratio", 0x1E5364, 0x1E54B8, {0x1E54AA}, set(), {0x1E5386: 4, 0x1E53A0: 8, 0x1E53BE: 8, 0x1E53DC: 8}),
        ("desqueeze_ratio", 0x1E4E50, 0x1E4F62, {0x1E4F60}, set(), {0x1E4E7E: 4}),
        ("crop20", 0x6122B8, 0x6123F4, {0x6123F2}, {0x625856, 0x62817A, 0x628282}, {}),
    )
    cond_branches = {
        "beq", "bne", "bhs", "bcs", "blo", "bcc", "bmi", "bpl",
        "bvs", "bvc", "bhi", "bls", "bge", "blt", "bgt", "ble",
    }

    for name, fn_lo, fn_hi, exits, ext_calls, tbb_sizes in fn_specs:
        seen = set()
        work = [(fn_lo, None, ())]
        insns = {}
        edges = {}
        tbb_tables = []

        while work:
            state = work.pop()
            if state in seen:
                continue
            seen.add(state)
            pc, last_cmp, bounds_t = state
            assert fn_lo <= pc < fn_hi and (pc & 1) == 0, f"{name}: PC {pc:#x} out of bounds"
            insn = next(md.disasm(ram_bytes[pc - BASE : pc - BASE + 4], pc, count=1), None)
            assert insn is not None, f"{name}: failed to decode at {pc:#x}"
            assert pc + insn.size <= fn_hi, f"{name}: insn at {pc:#x} overruns fn_hi"
            for w_lo, w_hi in aligned_windows:
                if w_lo <= pc < w_hi and insn.size == 4:
                    assert pc % 4 == 0, f"{name}: straddling 32-bit insn at {pc:#x}"
            insns[pc] = pc + insn.size
            edges.setdefault(pc, set())
            mnem = insn.mnemonic.split(".")[0]
            op = insn.op_str.strip()
            bounds = dict(bounds_t)

            if pc in exits:
                continue
            if mnem == "tbb":
                reg = op.split(",")[-1].rstrip("]").strip()
                tlen = tbb_sizes.get(pc)
                assert tlen is not None, f"{name}: unexpected tbb at {pc:#x}"
                ub = bounds.get(reg)
                assert ub is not None and ub < tlen, f"{name}: unguarded tbb at {pc:#x} ({reg} bound={ub}, tlen={tlen})"
                tbl_base = pc + insn.size
                tbb_tables.append((tbl_base, tbl_base + tlen))
                for idx in range(tlen):
                    tgt = tbl_base + 2 * ram_bytes[tbl_base - BASE + idx]
                    edges[pc].add(tgt)
                    work.append((tgt, None, tuple(sorted(bounds.items()))))
            elif mnem == "b":
                tgt = int(op.lstrip("#"), 16)
                edges[pc].add(tgt)
                work.append((tgt, last_cmp, tuple(sorted(bounds.items()))))
            elif mnem in ("cbz", "cbnz"):
                tgt = int(op.split(",")[-1].strip().lstrip("#"), 16)
                for nxt in (tgt, pc + insn.size):
                    edges[pc].add(nxt)
                    work.append((nxt, None, tuple(sorted(bounds.items()))))
            elif mnem in cond_branches:
                tgt = int(op.lstrip("#"), 16)
                edges[pc].add(tgt)
                work.append((tgt, last_cmp, tuple(sorted(bounds.items()))))
                fall_bounds = dict(bounds)
                if mnem == "bhi" and last_cmp is not None:
                    c_reg, c_imm = last_cmp
                    fall_bounds[c_reg] = min(fall_bounds.get(c_reg, 0xFFFFFFFF), c_imm)
                edges[pc].add(pc + insn.size)
                work.append((pc + insn.size, last_cmp, tuple(sorted(fall_bounds.items()))))
            elif mnem == "bl":
                tgt = int(op.lstrip("#"), 16)
                assert tgt in ext_calls, f"{name}: unexpected bl {tgt:#x} at {pc:#x}"
                for r in ("r0", "r1", "r2", "r3", "ip", "lr"):
                    bounds.pop(r, None)
                edges[pc].add(pc + insn.size)
                work.append((pc + insn.size, None, tuple(sorted(bounds.items()))))
            elif mnem == "blx":
                for r in ("r0", "r1", "r2", "r3", "ip", "lr"):
                    bounds.pop(r, None)
                edges[pc].add(pc + insn.size)
                work.append((pc + insn.size, None, tuple(sorted(bounds.items()))))
            elif mnem == "cmp":
                parts = [p.strip() for p in op.split(",")]
                nxt_cmp = None
                if len(parts) == 2 and parts[1].startswith("#"):
                    nxt_cmp = (parts[0], int(parts[1][1:], 0))
                edges[pc].add(pc + insn.size)
                work.append((pc + insn.size, nxt_cmp, tuple(sorted(bounds.items()))))
            else:
                if mnem not in ("it", "ite", "itt") and "," in op:
                    dst = op.split(",")[0].strip()
                    if not dst.startswith("["):
                        bounds.pop(dst, None)
                edges[pc].add(pc + insn.size)
                work.append((pc + insn.size, None, tuple(sorted(bounds.items()))))

        sorted_insns = sorted(insns.items())
        for (a0, e0), (a1, _) in zip(sorted_insns, sorted_insns[1:]):
            assert e0 <= a1, f"{name}: overlapping insns {a0:#x}..{e0:#x} and {a1:#x}"
        for a0, e0 in sorted_insns:
            for t0, t1 in tbb_tables:
                assert e0 <= t0 or a0 >= t1, f"{name}: insn {a0:#x}..{e0:#x} overlaps tbb table {t0:#x}..{t1:#x}"

        rev = {u: set() for u in insns}
        for u, vs in edges.items():
            for v in vs:
                assert v in insns, f"{name}: missing edge target {v:#x} from {u:#x}"
                rev[v].add(u)
        can_exit = set(exits & set(insns))
        q = list(can_exit)
        while q:
            cur = q.pop()
            for p in rev[cur]:
                if p not in can_exit:
                    can_exit.add(p)
                    q.append(p)
        assert can_exit == set(insns), f"{name}: trapped nodes {[hex(x) for x in set(insns) - can_exit]}"

        color = {}
        def dfs(u):
            color[u] = 1
            for v in edges[u]:
                assert color.get(v, 0) != 1, f"{name}: cycle detected at {u:#x} -> {v:#x}"
                if color.get(v, 0) == 0:
                    dfs(v)
            color[u] = 2
        dfs(fn_lo)


class Hdmi32S3Tests(unittest.TestCase):
    def test_designs_headers_pins_and_disjointness(self):
        d_base = json.loads((DES / "hdmi32_s3_v1.json").read_text(encoding="utf-8"))
        d_pro = json.loads((DES / "hdmi32_pro_s3_v1.json").read_text(encoding="utf-8"))
        self.assertEqual(len(d_base["sites"]), 25)
        self.assertEqual(d_base["summary"]["unique_sites"], 24)
        self.assertEqual(len({s["ram_address"] for s in d_base["sites"]}), 24)
        self.assertEqual(len(d_base["guards"]), 12)
        self.assertEqual(len(d_pro["sites"]), 60)
        self.assertEqual(len(d_pro["guards"]), 7)
        self.assertEqual(d_base["artifact_sha256"], d_pro["artifact_sha256"])
        # Verify two-phase picture_ratio @ 0x1e4fe4 and bhi-first hdmi_desqueeze_ratio @ 0x1e53bc->b8->b4
        base_seq = [(int(s["ram_address"], 16), s["old"], s["new"]) for s in d_base["sites"]]
        self.assertEqual(base_seq[0], (0x1E4FE4, "acf80000", "080c1ce0"))
        self.assertEqual(base_seq[6], (0x1E4FE4, "080c1ce0", "f9d1002b"))
        self.assertEqual([a for a, _, _ in base_seq[7:10]], [0x1E53BC, 0x1E53B8, 0x1E53B4])
        for design in (d_base, d_pro):
            cur = {}
            for s in design["sites"]:
                a = int(s["ram_address"], 16)
                self.assertEqual(a % 4, 0)
                self.assertNotEqual(s["old"], s["new"])
                if a in cur:
                    self.assertEqual(s["old"], cur[a], f"broken chain at {a:#x}")
                cur[a] = s["new"]
        c0, c1 = (int(x, 16) for x in d_pro["summary"]["cave_range"])
        self.assertGreaterEqual(c0, 0x00AE2F80)
        self.assertLessEqual(c1, 0x00AE3180)
        self.assertLess(c1, 0x00AE4000)
        self.assertEqual(int(d_pro["guards"][0]["ram_address"], 16), 0x00AE2F70)

        for h in ("expected_words_hdmi32_s3_v1.h", "expected_words_hdmi32_pro_s3_v1.h"):
            self.assertTrue((HLP / h).is_file(), h)

        for step in ("m43", "m44", "m45", "m46", "m47", "m48"):
            name, sha, _ = s3_run.WRITE_STEPS[step]
            so = HS3 / name
            self.assertTrue(so.is_file(), name)
            self.assertLessEqual(so.stat().st_size, 65520, f"{name} exceeds 65520 B")
            self.assertEqual(c.sha256(so.read_bytes()), sha, step)
            self.assertEqual(s3_run.LEVELS[step], 3200 + int(step[1:]))
            self.assertEqual(_elf_needed(so), ["libsencore.so"], step)

        # Disjointness between hdmi32, hdmi32_pro, lcdratio32_s3_v1 (0x1e4f98), ddxbase_s3_v1, and ogsq_s3_v5
        base_addrs = {int(s["ram_address"], 16) for s in d_base["sites"]}
        pro_addrs = {int(s["ram_address"], 16) for s in d_pro["sites"]}
        self.assertFalse(base_addrs & pro_addrs)
        for other in ("ddxbase_s3_cave_v1.json", "ddxbase_s3_commit_v1.json", "ogsq_s3_v5.json"):
            p = DES / other
            if p.is_file():
                od = json.loads(p.read_text(encoding="utf-8"))
                oa = {int(s.get("ram_address", s.get("address", "0x0")), 16) for s in od.get("sites", [])}
                self.assertFalse((base_addrs | pro_addrs) & oa, f"overlap with {other}")
        self.assertNotIn(0x1E4F98, base_addrs | pro_addrs)

        # Check zero local machine paths or banned attribution
        for p in (
            DES / "hdmi32_s3_v1.json",
            DES / "hdmi32_pro_s3_v1.json",
            ROOT / "windows/tools/modding/s3/gen_s3_hdmi32.py",
            ROOT / "contrib/a7siii/hdmi32/README.md",
        ):
            txt = p.read_text(encoding="utf-8")
            self.assertNotIn("/Users/", txt, str(p))
            self.assertNotIn(".paradev", txt, str(p))
            self.assertNotIn("Co-Authored-By", txt, str(p))

    def test_wiring_plans_verdicts_kit_options_and_launchers(self):
        self.assertEqual(s3_apply.STEPS["hdmi32-check"], ("m43",))
        self.assertEqual(s3_apply.STEPS["hdmi32"], ("m43", "m44"))
        self.assertEqual(s3_apply.STEPS["hdmi32-putback"], ("m45",))
        self.assertEqual(s3_apply.STEPS["hdmi32-pro-check"], ("m46",))
        self.assertEqual(s3_apply.STEPS["hdmi32-pro"], ("m46", "m47"))
        self.assertEqual(s3_apply.STEPS["hdmi32-pro-putback"], ("m48",))
        self.assertEqual(s3_apply.plan_for(s3_apply.STEPS["hdmi32"], True), ("m43", "m44"))
        self.assertEqual(s3_apply.plan_for(s3_apply.STEPS["hdmi32-pro"], True), ("m46", "m47"))
        self.assertEqual(s3_apply.plan_for(s3_apply.STEPS["hdmi32-putback"], False), ("m45",))
        self.assertEqual(s3_apply.plan_for(s3_apply.STEPS["hdmi32-pro-putback"], False), ("m48",))
        self.assertEqual(s3_apply.plan_for(s3_apply.STEPS["apply"] + s3_apply.STEPS["hdmi32"], True)[0], "check")

        saved_which = s3_run.WHICH
        try:
            for step, lvl in (("m43", 43), ("m46", 46)):
                s3_run.WHICH = step
                for verdict, want_out, want_ok in (
                    (f"== level {lvl} verdict: READY: all guards and sites stock", "CHECK READY", True),
                    (f"== level {lvl} verdict: APPLIED: all guards and sites target", "CHECK APPLIED", True),
                    (f"== level {lvl} verdict: PARTLY APPLIED: some sites hold the stock bytes, some the design's", "CHECK PARTLY APPLIED", False),
                    (f"== level {lvl} verdict: NOT READY: guard mismatch", "CHECK NOT READY", False),
                ):
                    blob = (f"readcheck 1 level {lvl}\n{verdict}\n== done\n").encode()
                    r = s3_run.write_result(blob)
                    self.assertTrue(r["header_ok"] and r["complete"])
                    self.assertEqual(r["s3"]["outcome"], want_out)
                    self.assertEqual(r["s3"]["ok"], want_ok)
        finally:
            s3_run.WHICH = saved_which

        ko = json.loads((ROOT / "desktop/kit_options.json").read_text(encoding="utf-8"))
        action_args = [tuple(a["args"]) for a in ko["actions"]]
        for want in (
            ("hdmi32-check",), ("hdmi32",), ("hdmi32-putback",),
            ("hdmi32-pro-check",), ("hdmi32-pro",), ("hdmi32-pro-putback",),
        ):
            self.assertIn(want, action_args)
        self.assertIn("--hdmi32", ko["extra"])
        self.assertIn("--hdmi32-pro", ko["extra"])
        for name in (
            "hdmi32_check", "hdmi32_apply", "hdmi32_putback",
            "hdmi32_pro_check", "hdmi32_pro_apply", "hdmi32_pro_putback",
        ):
            self.assertTrue((ROOT / "macos" / (name + ".command")).is_file(), name)
            self.assertTrue((ROOT / "windows" / (name + ".cmd")).is_file(), name)

    @unittest.skipUnless(HAS_CRYPTO, "pycryptodomex/pycryptodome not installed")
    def test_apply_cli_dry_run_and_selftest(self):
        for args in (
            ["hdmi32-check", "--dry-run"],
            ["hdmi32", "--selftest"],
            ["hdmi32-putback", "--selftest"],
            ["hdmi32-pro-check", "--dry-run"],
            ["hdmi32-pro", "--selftest"],
            ["hdmi32-pro-putback", "--selftest"],
            ["apply", "--hdmi32", "--dry-run"],
            ["putback", "--hdmi32", "--dry-run"],
            ["apply", "--hdmi32-pro", "--dry-run"],
            ["putback", "--hdmi32-pro", "--dry-run"],
        ):
            r = subprocess.run(
                [sys.executable, "-I", "-B", str(CT6 / "s3_apply.py")] + args,
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(r.returncode, 0, f"{args}: {r.stdout}\n{r.stderr}")

    @unittest.skipUnless(HAS_UNICORN, "unicorn not installed")
    def test_aarch64_elf_emulation_full_lifecycle(self):
        d_base = json.loads((DES / "hdmi32_s3_v1.json").read_text(encoding="utf-8"))
        d_pro = json.loads((DES / "hdmi32_pro_s3_v1.json").read_text(encoding="utf-8"))
        cp_path = _find_cpapp()
        if cp_path is not None:
            stock = cp_path.read_bytes()
            self.assertEqual(hashlib.sha256(stock).hexdigest(), d_base["artifact_sha256"])
        else:
            stock = _synth_buffer((d_base, d_pro))

        m43, m44, m45 = (HS3 / s3_run.WRITE_STEPS[s][0] for s in ("m43", "m44", "m45"))
        m46, m47, m48 = (HS3 / s3_run.WRITE_STEPS[s][0] for s in ("m46", "m47", "m48"))

        for design, chk, app, put in (
            (d_base, m43, m44, m45),
            (d_pro, m46, m47, m48),
        ):
            ram = bytearray(stock)
            out, _ = _run_elf(chk, ram, read_only=True)
            self.assertIn("verdict: READY: every guard is as in the file and every site holds the stock bytes", out)
            self.assertEqual(bytes(ram), stock)

            out, st = _run_elf(app, ram)
            self.assertIn("DONE: every site holds the target bytes (apply)", out)
            self.assertEqual(len(st["writes"]), len(design["sites"]))

            out, _ = _run_elf(chk, ram, read_only=True)
            self.assertIn("verdict: APPLIED: every guard is as in the file and every site holds the design's bytes", out)

            # Idempotent 2nd apply -> NOTHING TO DO
            out, st2 = _run_elf(app, ram)
            self.assertIn("NOTHING TO DO", out)
            self.assertEqual(len(st2["writes"]), 0)

            # Putback -> restores exact stock bytes, idempotent 2nd run
            out, st_pb = _run_elf(put, ram)
            self.assertIn("DONE: every site holds the target bytes (put back)", out)
            self.assertEqual(len(st_pb["writes"]), len(design["sites"]))
            self.assertEqual(bytes(ram), stock)

            out, st_pb2 = _run_elf(put, ram)
            self.assertIn("NOTHING TO DO", out)
            self.assertEqual(len(st_pb2["writes"]), 0)

            # Guard corruption -> check says NOT READY, apply refuses with 0 writes
            g0 = int(design["guards"][0]["ram_address"], 16) - BASE
            bad = bytearray(stock)
            bad[g0] ^= 0xFF
            out_gchk, _ = _run_elf(chk, bad, read_only=True)
            self.assertIn("NOT READY", out_gchk)
            snap_bad = bytes(bad)
            out_gapp, st_gapp = _run_elf(app, bad)
            self.assertEqual(len(st_gapp["writes"]), 0)
            self.assertEqual(bytes(bad), snap_bad)
            self.assertIn("nothing is written", out_gapp)

            # Readback failure -> rolls back cleanly to stock
            for k in (1, min(3, len(design["sites"])), len(design["sites"])):
                rb = bytearray(stock)
                out_rb, _ = _run_elf(app, rb, fail_readback_after=k)
                self.assertEqual(bytes(rb), stock)
                self.assertTrue("put back" in out_rb or "rolled" in out_rb or "did not stick" in out_rb, out_rb)

        # Verify Unicorn UC_PROT_READ catches guest writes to the read-only DMA buffer
        probe = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
        probe.mem_map(0x10000000, 0x1000)
        probe.mem_map(0x30000000, 0x1000, UC_PROT_READ)
        probe.mem_write(0x10000000, struct.pack("<II", 0x39000020, 0xD65F03C0))  # strb w0, [x1]; ret
        probe.reg_write(A64.UC_ARM64_REG_X0, 0xEE)
        probe.reg_write(A64.UC_ARM64_REG_X1, 0x30000000)
        with self.assertRaises(UcError) as ctx:
            probe.emu_start(0x10000000, 0x10000008)
        self.assertEqual(ctx.exception.errno, UC_ERR_WRITE_PROT)

    @unittest.skipUnless(HAS_UNICORN, "unicorn not installed")
    def test_aarch64_two_phase_partly_resume_and_rollback(self):
        d_base = json.loads((DES / "hdmi32_s3_v1.json").read_text(encoding="utf-8"))
        d_pro = json.loads((DES / "hdmi32_pro_s3_v1.json").read_text(encoding="utf-8"))
        cp_path = _find_cpapp()
        stock = cp_path.read_bytes() if cp_path is not None else _synth_buffer((d_base, d_pro))
        m43, m44, m45 = (HS3 / s3_run.WRITE_STEPS[s][0] for s in ("m43", "m44", "m45"))

        ram_app = bytearray(stock)
        _, st_app = _run_elf(m44, ram_app, capture_snapshots=True)
        applied = bytes(ram_app)
        app_snaps = st_app["snapshots"]
        self.assertEqual(len(app_snaps), 26)
        self.assertEqual(app_snaps[0], stock)
        self.assertEqual(app_snaps[-1], applied)

        ram_pb = bytearray(applied)
        _, st_pb = _run_elf(m45, ram_pb, capture_snapshots=True)
        pb_snaps = st_pb["snapshots"]
        self.assertEqual(len(pb_snaps), 26)
        self.assertEqual(pb_snaps[0], applied)
        self.assertEqual(pb_snaps[-1], stock)

        # Verify exact 4-byte-aligned word write addresses from compiled ELFs match design order & reverse order
        app_addrs = [(dst + min(diffs)) & ~3 for dst, diffs in st_app["writes"]]
        pb_addrs = [(dst + min(diffs)) & ~3 for dst, diffs in st_pb["writes"]]
        want_addrs = [int(s["ram_address"], 16) for s in d_base["sites"]]
        self.assertEqual(app_addrs, want_addrs)
        self.assertEqual(pb_addrs, list(reversed(want_addrs)))

        # m43 check on every intermediate state 1..24 reports PARTLY APPLIED (with PARTLY on 0x1e4fe4 during phase 1)
        for k in range(1, 25):
            out_chk, _ = _run_elf(m43, bytearray(app_snaps[k]), read_only=True)
            self.assertIn("verdict: PARTLY APPLIED:", out_chk, f"k={k}: {out_chk}")
            if 1 <= k <= 6:
                self.assertIn("site 0x001e4fe4: PARTLY\n", out_chk, f"k={k}")

        # Resume apply (m44) and putback (m45) from ALL intermediate apply states 1..24
        for k in range(1, 25):
            r_app = bytearray(app_snaps[k])
            out_ra, st_ra = _run_elf(m44, r_app)
            self.assertIn("DONE: every site holds the target bytes (apply)", out_ra, f"resume apply k={k}")
            self.assertEqual(len(st_ra["writes"]), 25 - k)
            self.assertEqual(bytes(r_app), applied)

            r_pb = bytearray(app_snaps[k])
            out_rp, st_rp = _run_elf(m45, r_pb)
            self.assertIn("DONE: every site holds the target bytes (put back)", out_rp, f"putback from apply k={k}")
            self.assertEqual(len(st_rp["writes"]), k)
            self.assertEqual(bytes(r_pb), stock)

        # Resume putback (m45) and cross-resume apply (m44) from ALL intermediate putback states 1..24
        for k in range(1, 25):
            r_pb = bytearray(pb_snaps[k])
            out_rp, st_rp = _run_elf(m45, r_pb)
            self.assertIn("DONE: every site holds the target bytes (put back)", out_rp, f"resume putback k={k}")
            self.assertEqual(len(st_rp["writes"]), 25 - k)
            self.assertEqual(bytes(r_pb), stock)

            r_app = bytearray(pb_snaps[k])
            out_ra, st_ra = _run_elf(m44, r_app)
            self.assertIn("DONE: every site holds the target bytes (apply)", out_ra, f"apply from putback k={k}")
            self.assertEqual(len(st_ra["writes"]), k)
            self.assertEqual(bytes(r_app), applied)

        # Out-of-order corrupted states must be refused with 0 writes
        bad_app = bytearray(app_snaps[7])  # 0x1e4fe4 already at final, revert 0x1e4fd8 back to stock
        bad_app[0x1E4FD8 - BASE : 0x1E4FDC - BASE] = bytes.fromhex(d_base["sites"][1]["old"])
        snap_ba = bytes(bad_app)
        out_ba, st_ba = _run_elf(m44, bad_app)
        self.assertEqual(len(st_ba["writes"]), 0)
        self.assertEqual(bytes(bad_app), snap_ba)
        self.assertIn("nothing is written", out_ba)

        bad_pb = bytearray(stock)  # 0x1e4fe4 already at stock while dead-window 0x1e4fd8 still holds new
        bad_pb[0x1E4FD8 - BASE : 0x1E4FDC - BASE] = bytes.fromhex(d_base["sites"][1]["new"])
        snap_bp = bytes(bad_pb)
        out_bp, st_bp = _run_elf(m45, bad_pb)
        self.assertEqual(len(st_bp["writes"]), 0)
        self.assertEqual(bytes(bad_pb), snap_bp)
        self.assertIn("nothing is written", out_bp)
        self.assertIn("out-of-order repeated site state", out_bp)

        # Rollback on readback failure: from stock (incl. after phase 2), from phase-1 resume, and during putback
        for fail_k in (1, 4, 7, 10, 25):
            rb = bytearray(stock)
            out_rb, _ = _run_elf(m44, rb, fail_readback_after=fail_k)
            self.assertEqual(bytes(rb), stock, f"m44 rollback fail_k={fail_k}")
            self.assertIn("every site this run touched was put back", out_rb)

        for fail_k in (1, 3, 6):
            rb = bytearray(app_snaps[3])  # resume from phase-1 + 2 sites
            out_rb, _ = _run_elf(m44, rb, fail_readback_after=fail_k)
            self.assertEqual(bytes(rb), app_snaps[3], f"m44 resume rollback fail_k={fail_k}")
            self.assertIn("every site this run touched was put back", out_rb)

        for fail_k in (1, 16, 19, 22, 25):
            rb = bytearray(applied)
            out_rb, _ = _run_elf(m45, rb, fail_readback_after=fail_k)
            self.assertEqual(bytes(rb), applied, f"m45 rollback fail_k={fail_k}")
            self.assertIn("every site this run touched was put back", out_rb)

    @unittest.skipUnless(HAS_UNICORN and HAS_CAPSTONE, "unicorn and capstone required")
    def test_intermediate_states_cfg_and_arm32_unicorn(self):
        cp_path = _find_cpapp()
        if cp_path is None:
            self.skipTest("A7S III 5.01 cpapp-b.bin not present (set A7S3_CPAPP_B to enable real-firmware ARM32 emulation)")
        stock = cp_path.read_bytes()
        d_base = json.loads((DES / "hdmi32_s3_v1.json").read_text(encoding="utf-8"))
        self.assertEqual(hashlib.sha256(stock).hexdigest(), d_base["artifact_sha256"])

        m44, m45 = (HS3 / s3_run.WRITE_STEPS[s][0] for s in ("m44", "m45"))
        ram_app = bytearray(stock)
        _, st_app = _run_elf(m44, ram_app, capture_snapshots=True)
        applied = bytes(ram_app)
        ram_pb = bytearray(applied)
        _, st_pb = _run_elf(m45, ram_pb, capture_snapshots=True)
        self.assertEqual(bytes(ram_pb), stock)

        for label, snaps, is_putback in (
            ("m44_apply", st_app["snapshots"], False),
            ("m45_putback", st_pb["snapshots"], True),
        ):
            self.assertEqual(len(snaps), 26)
            for k, snap in enumerate(snaps):
                _verify_thumb2_cfg(snap)
                is_final_pict = (k >= 7) if not is_putback else (k <= 18)

                # 1. picture_ratio: all normal + fallback + edge paths across all intermediate states
                self.assertEqual(_call_picture_ratio(snap, 1920, 1080, 2, 2, 0),
                                 (150, 0, 1620, 1080) if is_final_pict else (0, 0, 1920, 1080), f"{label} k={k}")
                self.assertEqual(_call_picture_ratio(snap, 3840, 2160, 2, 2, 0),
                                 (300, 0, 3240, 2160) if is_final_pict else (0, 0, 3840, 2160), f"{label} k={k}")
                self.assertEqual(_call_picture_ratio(snap, 720, 480, 2, 2, 0), (0, 0, 720, 480))
                self.assertEqual(_call_picture_ratio(snap, 1920, 1080, 2, 2, 2), (0, 0, 1920, 1080))
                self.assertEqual(_call_picture_ratio(snap, 1920, 1080, 2, 2, 1), (0, 0, 1920, 1080))
                self.assertEqual(_call_picture_ratio(snap, 1920, 1080, 2, 6, 0), (0, 0, 1920, 1080))
                self.assertEqual(_call_picture_ratio(snap, 1920, 1080, 2, 4, 0), (0, 0, 1920, 1080))
                self.assertEqual(_call_picture_ratio(snap, 1440, 1080, 1, 2, 3), (0, 135, 1440, 810))
                # r2 < r0 with fit=2: stock/phase1-guarded gives (0,0,1440,1080); only the 1-word gap between 0x1e4fd8 & 0x1e4fdc shifts x=1080
                r_narrow = _call_picture_ratio(snap, 1440, 1080, 1, 2, 2)
                self.assertEqual(r_narrow[1:], (0, 1440, 1080), f"{label} k={k} narrow={r_narrow}")

                # 2. hdmi_desqueeze_ratio: OOB scan_type=0x17 must ALWAYS take bhi safely and produce centered valid rect
                for code in (1, 2, 3, 4):
                    rx, ry, rw, rh = _call_hdmi_desqueeze(snap, 1920, 1080, code, scan_type=0x17, aspect_ret=2)
                    self.assertEqual((rx, rw), (0, 1920))
                    self.assertTrue(0 < rh <= 1080 and 2 * ry + rh in (1078, 1080, 1082), f"{label} k={k} code={code}: {(rx, ry, rw, rh)}")
                for stype in (0, 1, 2, 3, 6, 7):
                    rx, ry, rw, rh = _call_hdmi_desqueeze(snap, 1920, 1080, 2, scan_type=stype, aspect_ret=2)
                    self.assertEqual((rx, rw), (0, 1920))
                    self.assertTrue(0 <= rh <= 1080, f"{label} k={k} stype={stype}: {(rx, ry, rw, rh)}")

                # 3. desqueeze_ratio: all 4 codes
                for code in (1, 2, 3, 4):
                    rx, ry, rw, rh = _call_desqueeze_ratio(snap, 1920, 1080, 2, code)
                    self.assertEqual((rx, rw), (0, 1920))
                    self.assertTrue(0 < rh <= 1080)

                # 4. crop20
                self.assertIn(_call_crop20(snap), (1440, 1920))

    @unittest.skipUnless(HAS_UNICORN, "unicorn not installed")
    def test_arm32_thumb2_cpapp_end_to_end(self):
        cp_path = _find_cpapp()
        if cp_path is None:
            self.skipTest("A7S III 5.01 cpapp-b.bin not present (set A7S3_CPAPP_B to enable real-firmware ARM32 emulation)")
        stock = cp_path.read_bytes()
        d_base = json.loads((DES / "hdmi32_s3_v1.json").read_text(encoding="utf-8"))
        self.assertEqual(hashlib.sha256(stock).hexdigest(), d_base["artifact_sha256"])

        ram = bytearray(stock)
        _run_elf(HS3 / s3_run.WRITE_STEPS["m44"][0], ram)
        _run_elf(HS3 / s3_run.WRITE_STEPS["m47"][0], ram)
        patched = bytes(ram)

        # Verify XN=1 enforcement on .rodata (>= 0xae4000) catches any non-.text cave placement
        for xn_target in (0x00AE4000, 0x00B79210):
            mu_xn = _setup_arm32(patched)
            with self.assertRaises(UcError) as ctx:
                mu_xn.emu_start(xn_target | 1, 0x3000F000, count=10)
            self.assertEqual(ctx.exception.errno, UC_ERR_FETCH_PROT)

        # 1. picture_ratio (0x1e4f64): stock 3:2 on 16:9 HDMI fills 1920x1080; patched 1620x1080 pillarboxed at x=150
        self.assertEqual(_call_picture_ratio(stock, 1920, 1080, 2, 2, 0), (0, 0, 1920, 1080))
        self.assertEqual(_call_picture_ratio(patched, 1920, 1080, 2, 2, 0), (150, 0, 1620, 1080))
        self.assertEqual(_call_picture_ratio(patched, 3840, 2160, 2, 2, 0), (300, 0, 3240, 2160))
        self.assertEqual(_call_picture_ratio(patched, 720, 480, 2, 2, 0), (0, 0, 720, 480))
        self.assertEqual(_call_picture_ratio(patched, 1920, 1080, 2, 2, 2), (0, 0, 1920, 1080))
        self.assertEqual(_call_picture_ratio(patched, 1440, 1080, 1, 2, 3), (0, 135, 1440, 810))

        # 2. desqueeze_ratio (0x1e4e50): S3 stock 3:2 desqueeze vs hdmi32_s3_v1 (1.3x, 1.5x, 1.8x, 2.0x)
        for code, st_h, pa_h in ((1, 832, 984), (2, 720, 852), (3, 600, 712), (4, 720, 640)):
            self.assertEqual(_call_desqueeze_ratio(stock, 1920, 1080, 2, code)[3], st_h)
            self.assertEqual(_call_desqueeze_ratio(patched, 1920, 1080, 2, code)[3], pa_h)

        # 3. hdmi_desqueeze_ratio (0x1e5364)
        for code, pa_h in ((1, 984), (2, 852), (3, 712), (4, 640)):
            self.assertEqual(_call_hdmi_desqueeze(patched, 1920, 1080, code, scan_type=0x17, aspect_ret=2)[3], pa_h)
            if code == 2:
                self.assertEqual(_call_hdmi_desqueeze(patched, 1920, 1080, 2, scan_type=1, aspect_ret=2)[3], 852)

        # 4. desqueeze 2.0x 4:3 centre crop (0x6122b8)
        self.assertEqual(_call_crop20(stock), 1440)
        self.assertEqual(_call_crop20(patched), 1920)

        # 5. hdmi32_pro_s3_v1 VDF hook (0x1e517c) & chunk 0x17 hook (0x61033c) on patched RAM
        def call_h1_vdf(img, drive_mode, is_dsq=0, hdmi32_off=False):
            buf = bytearray(img)
            if hdmi32_off:
                buf[0x1E4FE2 - BASE] = 0
            mu = _setup_arm32(bytes(buf))
            mu.mem_write(DRV_GLOBAL, struct.pack("<H", drive_mode))
            SP, OBJ = 0x20020000, 0x20100000
            mu.mem_write(SP + 0x40, struct.pack("<H", 0))
            mu.mem_write(SP + 0x48, struct.pack("<HHHH", 0, 0, 1920, 1080))
            def hook_dsq(uc, addr, _sz, _):
                if addr == 0x625856:
                    uc.reg_write(R32.UC_ARM_REG_R0, is_dsq)
                    uc.reg_write(R32.UC_ARM_REG_PC, uc.reg_read(R32.UC_ARM_REG_LR))
            mu.hook_add(UC_HOOK_CODE, hook_dsq, begin=0x625856, end=0x625858)
            mu.reg_write(R32.UC_ARM_REG_SP, SP)
            mu.reg_write(R32.UC_ARM_REG_R11, OBJ)
            mu.emu_start(0x1E517C | 1, 0x1E5244)
            return struct.unpack("<HHHH", mu.mem_read(SP + 0x48, 8))

        # Both open-gate drive modes (0x8c0, 0x820) pillarbox 1920x1080 -> 1620x1080 at x=150
        self.assertEqual(call_h1_vdf(patched, 0x08C0, is_dsq=0, hdmi32_off=True), (150, 0, 1620, 1080))
        self.assertEqual(call_h1_vdf(patched, 0x0820, is_dsq=0, hdmi32_off=True), (150, 0, 1620, 1080))
        # When hdmi32_s3_v1 byte 0x1e4fe2 != 0 (combined), active even on other drive mode
        self.assertEqual(call_h1_vdf(patched, 0xE011, is_dsq=0, hdmi32_off=False), (150, 0, 1620, 1080))
        # Inactive when neither hdmi32 nor open-gate drive mode (falls back to 0x1e5180 stock -> reaches 0x1e5184)
        mu_st = _setup_arm32(bytes(bytearray(patched[:0x1E4FE2 - BASE] + b"\x00" + patched[0x1E4FE2 - BASE + 1:])))
        mu_st.mem_write(DRV_GLOBAL, struct.pack("<H", 0xE011))
        mu_st.mem_write(0x20020040, struct.pack("<H", 0))
        mu_st.reg_write(R32.UC_ARM_REG_SP, 0x20020000)
        mu_st.emu_start(0x1E517C | 1, 0x1E5184)
        self.assertEqual(mu_st.reg_read(R32.UC_ARM_REG_PC), 0x1E5184)

        def call_h2_chunk17(img, aspect_val, is_dsq=0):
            mu = _setup_arm32(img)
            mu.mem_write(DRV_GLOBAL, struct.pack("<H", 0x08C0))
            SP, OBJ = 0x20020000, 0x20100000
            mu.mem_write(SP + 0x20, struct.pack("<I", aspect_val))
            mu.mem_write(SP + 0x40, struct.pack("<HHHH", 0, 0, 1920, 1080))
            def hook_dsq(uc, addr, _sz, _):
                if addr == 0x625856:
                    uc.reg_write(R32.UC_ARM_REG_R0, is_dsq)
                    uc.reg_write(R32.UC_ARM_REG_PC, uc.reg_read(R32.UC_ARM_REG_LR))
            mu.hook_add(UC_HOOK_CODE, hook_dsq, begin=0x625856, end=0x625858)
            mu.reg_write(R32.UC_ARM_REG_SP, SP)
            mu.reg_write(R32.UC_ARM_REG_R4, OBJ)
            mu.emu_start(0x61033C | 1, 0x61035C)
            return struct.unpack("<HHHH", mu.mem_read(SP + 0x40, 8))

        self.assertEqual(call_h2_chunk17(patched, 2, is_dsq=0), (150, 0, 1620, 1080))
        self.assertEqual(call_h2_chunk17(patched, 1, is_dsq=0), (0, 0, 1920, 1080))
        self.assertEqual(call_h2_chunk17(patched, 2, is_dsq=1), (0, 0, 1920, 1080))


if __name__ == "__main__":
    unittest.main()
