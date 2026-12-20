# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
"""Offline tests for A7S III 5.01 12MP 3840x2560 59.94p / 50p open gate (V5/V6, Y19/Y20, Z19/Z20).

OFFLINE-EMULATED ONLY - not yet tested on physical hardware.
"""
import hashlib
import json
import os
import re
import struct
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CT6 = ROOT / "windows/tools/camera_tests/CT6_memory_read_check"
HELPER = CT6 / "helper"
LIBS = CT6 / "helper_s3"
DESIGNS = ROOT / "windows/tools/modding/designs"
sys.path.insert(0, str(CT6))
import s3_run  # noqa: E402

CP_SHA = "63122fceaeed8934258dba414bb215e4fc48631860eb6537e1b0c84cbe5d6843"
AV_SHA = "27b7ab03f0b7a3ad93329e19a9d6c873cc3b22253edc7b18b2821dca3675666b"
LM_SHA = "59ea134f5a40166379258126b7ff02c0b36b9846129b22b4cdc7faa52c927459"
CP_BASE = 0x108000


def _find_fw():
    env = os.environ.get("S3_FW_DIR")
    roots = [Path(env)] if env else []
    roots.append(ROOT / "windows/work/extracted/a7s3_501")
    for r in roots:
        for cp_rel in ("0700_part_image/dev/nflasha8/cpapp-b.bin", "0700_part_image/dev/nflasha8_unpacked/cpapp-b.bin"):
            for av_rel in ("0700_part_image/dev/nflasha7_unpacked/av-cam.bin", "0700_part_image/dev/nflasha3_unpacked/av-cam.bin"):
                for lm_rel in ("0700_part_image/dev/nflasha15/lib/libmpr.so", "0700_part_image/dev/nflasha15_unpacked/lib/libmpr.so"):
                    cp, av, lm = r / cp_rel, r / av_rel, r / lm_rel
                    if cp.is_file() and av.is_file() and lm.is_file():
                        if (hashlib.sha256(cp.read_bytes()).hexdigest() == CP_SHA
                                and hashlib.sha256(av.read_bytes()).hexdigest() == AV_SHA
                                and hashlib.sha256(lm.read_bytes()).hexdigest() == LM_SHA):
                            return cp, av, lm
    return None


def _plan(*args):
    r = subprocess.run([sys.executable, "-I", "-B", str(CT6 / "s3_apply.py"), *args, "--dry-run"],
                       capture_output=True, text=True, encoding="utf8", errors="replace")
    steps = []
    for ln in r.stdout.splitlines():
        p = ln.split()
        if len(p) >= 2 and ln.startswith("  ") and p[0].endswith(".") and p[0][:-1].isdigit():
            steps.append(p[1])
    return r.returncode, steps, r.stdout + r.stderr


def _parse_mp_header(path):
    t = path.read_text(encoding="ascii")
    out = {}
    for name in ("mp_av", "mp_lm"):
        body = t.split("struct mp_site %s[] = {" % name)[1].split("};")[0]
        rows = []
        for a, n, k, s, c in re.findall(r"\{ (0x[0-9a-f]+), (\d+), (\d+), \{ ([^}]*) \}, \{ ([^}]*) \} \}", body):
            sb = bytes(int(x, 16) for x in s.split(","))[:int(n)]
            cb = bytes(int(x, 16) for x in c.split(","))[:int(n)]
            rows.append((int(a, 16), int(n), int(k), sb, cb))
        out[name] = rows
    first = int(re.search(r"MP_AV_FIRST (0x[0-9a-f]+)UL", t).group(1), 16)
    span = int(re.search(r"MP_AV_BYTES (0x[0-9a-f]+)UL", t).group(1), 16)
    return out, first, span


class S3Og60WiringTests(unittest.TestCase):
    def test_pins_and_sizes(self):
        for k, design in (("V5", b"ogsq60_s3_v1"), ("V6", b"ogsq60_s3_v1"),
                          ("Y19", b"ogfile2560_60p_s3_v1"), ("Y20", b"ogfile2560_60p_s3_v1"),
                          ("Z19", b"encmem_s3_v1"), ("Z20", b"encmem_s3_v1")):
            name, sha, _ = s3_run.WRITE_STEPS[k]
            data = (LIBS / name).read_bytes()
            self.assertLessEqual(len(data), 65520, "%s exceeds 65520 B" % name)
            self.assertEqual(hashlib.sha256(data).hexdigest(), sha, "%s SHA mismatch" % k)
            self.assertIn(design, data)

    def test_levels_and_names_unique(self):
        want = {"V5": 1105, "V6": 1106, "Y19": 1219, "Y20": 1220, "Z19": 1419, "Z20": 1420}
        self.assertEqual({k: s3_run.LEVELS[k] for k in want}, want)
        self.assertFalse(set(want.values()) & {v for k, v in s3_run.LEVELS.items() if k not in want})
        names = [v[0].lower() for v in s3_run.WRITE_STEPS.values()]
        self.assertEqual(len(names), len(set(names)))

    def test_designs_and_no_overlap(self):
        sq = json.loads((DESIGNS / "ogsq60_s3_v1.json").read_text(encoding="utf-8"))
        og = json.loads((DESIGNS / "ogfile2560_60p_s3_v1.json").read_text(encoding="utf-8"))
        em = json.loads((DESIGNS / "encmem_s3_v1.json").read_text(encoding="utf-8"))
        self.assertEqual(len(sq["required_sites"]), 2)
        self.assertEqual(len(sq["patches"]), 19)
        self.assertEqual(len(og["descriptors"]), 26)
        self.assertEqual(len(og["patches"]), 90)
        self.assertEqual(len(em["patches"]), 1)
        self.assertTrue(all(d["one_core"] == 1 for d in og["descriptors"]))
        self.assertEqual(em["patches"][0]["file_off"], "0x38d8fc")
        self.assertEqual(em["patches"][0]["old"], "74040000")
        self.assertEqual(em["patches"][0]["new"], "86040000")

        og_ranges = [(int(p["file_off"], 16), int(p["file_off"], 16) + len(bytes.fromhex(p["old"]))) for p in og["patches"]]
        for fn in ("ogfile2560_hs_s_s3_v2.json", "ogfile2560_hs_s_s3_v1.json", "ogfile4224_s3_v1.json", "ogfile4224r300_s3_v1.json"):
            other = json.loads((DESIGNS / fn).read_text(encoding="utf-8"))
            for op in other["patches"]:
                if op["binary"] != "av-cam.bin":
                    continue
                oa = int(op["file_off"], 16)
                ob = oa + len(bytes.fromhex(op["old"]))
                self.assertFalse(any(wa < ob and oa < wb for wa, wb in og_ranges), "overlap with %s at %#x" % (fn, oa))

        sq_ranges = [(int(p["addr"], 16), int(p["addr"], 16) + len(bytes.fromhex(p["old"]))) for p in sq["patches"]]
        v5 = json.loads((DESIGNS / "ogsq_s3_v5.json").read_text(encoding="utf-8"))
        for op in v5["patches"]:
            oa = int(op["addr"], 16)
            ob = oa + len(bytes.fromhex(op["old"]))
            self.assertFalse(any(wa < ob and oa < wb for wa, wb in sq_ranges), "sq overlap with ogsq_s3_v5 at %#x" % oa)

    def test_plans(self):
        self.assertEqual(_plan("og60")[1], ["V5", "Y19", "Z19"])
        self.assertEqual(_plan("og60-putback")[1], ["Z20", "Y20", "V6"])
        self.assertEqual(_plan("hs422")[1], ["Z19"])
        self.assertEqual(_plan("hs422-putback")[1], ["Z20"])
        rc, steps, out = _plan("apply", "--og60", "--hs422")
        self.assertEqual((rc, steps), (0, ["check", "L5", "L16", "L19", "V5", "Y19", "Z19", "S16", "C19"]), out)
        rc, steps, out = _plan("putback", "--og60", "--hs422")
        self.assertEqual((rc, steps), (0, ["C20", "S17", "Z20", "Y20", "V6", "L20", "L17", "L6"]), out)
        rc, steps, out = _plan("apply")
        self.assertEqual((rc, steps), (0, ["check", "L5", "L16", "L19", "S16", "C19"]), out)


def _load_elf64(mu, lib_bytes, base, stubs=None):
    e_phoff = struct.unpack_from("<Q", lib_bytes, 32)[0]
    e_phentsize, e_phnum = struct.unpack_from("<HH", lib_bytes, 54)
    init_arr = None
    init_sz = 0
    for i in range(e_phnum):
        off = e_phoff + i * e_phentsize
        p_type, _p_flags, p_offset, p_vaddr, _p_paddr, p_filesz, _p_memsz, _p_align = struct.unpack_from("<IIQQQQQQ", lib_bytes, off)
        if p_type == 1:
            mu.mem_write(base + p_vaddr, lib_bytes[p_offset : p_offset + p_filesz])
        elif p_type == 2:
            for j in range(0, p_filesz, 16):
                tag, val = struct.unpack_from("<qQ", lib_bytes, p_offset + j)
                if tag == 25:
                    init_arr = base + val
                elif tag == 27:
                    init_sz = val
                elif tag == 0:
                    break
    e_shoff = struct.unpack_from("<Q", lib_bytes, 40)[0]
    e_shentsize, e_shnum = struct.unpack_from("<HH", lib_bytes, 58)
    dynsym = None
    dynstr = None
    for i in range(e_shnum):
        so = e_shoff + i * e_shentsize
        sh_type = struct.unpack_from("<I", lib_bytes, so + 4)[0]
        sh_off = struct.unpack_from("<Q", lib_bytes, so + 24)[0]
        sh_sz = struct.unpack_from("<Q", lib_bytes, so + 32)[0]
        sh_link = struct.unpack_from("<I", lib_bytes, so + 40)[0]
        if sh_type == 11:  # SHT_DYNSYM
            dynsym = (sh_off, sh_sz)
            str_so = e_shoff + sh_link * e_shentsize
            str_off = struct.unpack_from("<Q", lib_bytes, str_so + 24)[0]
            str_sz = struct.unpack_from("<Q", lib_bytes, str_so + 32)[0]
            dynstr = lib_bytes[str_off : str_off + str_sz]
    for i in range(e_shnum):
        so = e_shoff + i * e_shentsize
        sh_type = struct.unpack_from("<I", lib_bytes, so + 4)[0]
        if sh_type == 4:
            sh_off = struct.unpack_from("<Q", lib_bytes, so + 24)[0]
            sh_sz = struct.unpack_from("<Q", lib_bytes, so + 32)[0]
            for j in range(0, sh_sz, 24):
                r_off, r_info, r_add = struct.unpack_from("<QQq", lib_bytes, sh_off + j)
                rt = r_info & 0xFFFFFFFF
                sym_i = r_info >> 32
                if rt == 1027:  # R_AARCH64_RELATIVE
                    mu.mem_write(base + r_off, struct.pack("<Q", base + r_add))
                elif rt in (1025, 1026) and stubs and dynsym and dynstr:  # GLOB_DAT / JUMP_SLOT
                    st_name = struct.unpack_from("<I", lib_bytes, dynsym[0] + sym_i * 24)[0]
                    end = dynstr.find(b"\x00", st_name)
                    sname = dynstr[st_name:end].decode("ascii", "replace")
                    if sname in stubs:
                        mu.mem_write(base + r_off, struct.pack("<Q", stubs[sname]))
    assert init_arr and init_sz >= 8
    return struct.unpack("<Q", mu.mem_read(init_arr, 8))[0]


def _emu_mp_lib(lib_bytes, av0, lm0, av_first, av_span, allowed):
    from unicorn import Uc, UC_ARCH_ARM64, UC_MODE_ARM, UC_HOOK_INTR
    from unicorn import arm64_const as A

    BASE, STACK, RET_STUB = 0x10000000, 0x20000000, 0x30000000
    AV_VA, LM_AT, AVCAM_PHYS = 0x40000000, 0x7F82D15000, 0x401000000
    LM_MAP = (len(lm0) + 0xFFF) & ~0xFFF

    mu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    mu.mem_map(BASE, 0x20000)
    mu.mem_map(STACK, 0x20000)
    mu.mem_map(RET_STUB, 0x1000)
    mu.mem_write(RET_STUB, struct.pack("<I", 0xD65F03C0))
    mu.mem_map(LM_AT, LM_MAP)
    mu.mem_write(LM_AT, bytes(lm0))
    ctor = _load_elf64(mu, lib_bytes, BASE)

    av, lm = bytearray(av0), bytearray(lm0)
    state = {"av_map": None, "maps_pos": 0, "result": bytearray(), "violations": [], "writes": 0}
    MAPS = b"5500000000-5500010000 r-xp 00000000 b3:0f 11 /usr/bin/pmcacmd\n%x-%x r-xp 00000000 b3:0f 4242 /usr/lib/libmpr.so\n" % (LM_AT, LM_AT + LM_MAP)

    def cstr(addr):
        out = bytearray()
        for k in range(256):
            b = bytes(mu.mem_read(addr + k, 1))
            if b == b"\x00":
                break
            out += b
        return out.decode("ascii", "replace")

    def on_intr(uc, _intno, _):
        nr = uc.reg_read(A.UC_ARM64_REG_X8)
        a0, a1, a2, a3, a4, a5 = [uc.reg_read(getattr(A, "UC_ARM64_REG_X%d" % k)) for k in range(6)]
        ret = 0
        if nr == 56:
            p = cstr(a1)
            if p == "/dev/mem":
                ret = 4
            elif p == "/proc/self/maps":
                state["maps_pos"] = 0
                ret = 5
            elif p == "/proc/self/mem":
                ret = 6
            elif p.endswith(".txt") or "result" in p or "/tmp" in p or "/mnt" in p or "/dev/shm" in p:
                ret = 3
            else:
                ret = -2
        elif nr == 57:
            ret = 0
        elif nr == 63:
            if a0 == 5:
                chunk = MAPS[state["maps_pos"] : state["maps_pos"] + a2]
                uc.mem_write(a1, chunk)
                state["maps_pos"] += len(chunk)
                ret = len(chunk)
        elif nr == 64:
            if a0 == 3:
                state["result"] += bytes(uc.mem_read(a1, a2))
            ret = a2
        elif nr == 67:
            if a0 == 4:
                off = a3 - AVCAM_PHYS
                if state["av_map"] and av_first <= off and off + a2 <= av_first + state["av_map"]:
                    uc.mem_write(a1, bytes(uc.mem_read(AV_VA + off - av_first, a2)))
                    ret = a2
                else:
                    state["violations"].append("pread64 OOB %#x+%#x" % (off, a2))
                    ret = -14
        elif nr == 68:
            if a0 == 6 and LM_AT <= a3 and a3 + a2 <= LM_AT + LM_MAP:
                data = bytes(uc.mem_read(a1, a2))
                for k, y in enumerate(data):
                    if y != lm[a3 - LM_AT + k] and y not in allowed.get(("lm", a3 - LM_AT + k), ()):
                        state["violations"].append("lm %#x -> %02x" % (a3 - LM_AT + k, y))
                uc.mem_write(a3, data)
                lm[a3 - LM_AT : a3 - LM_AT + a2] = data
                ret = a2
            else:
                ret = -14
        elif nr == 222:
            if a4 == 4 and a5 == AVCAM_PHYS + av_first and a1 == av_span:
                uc.mem_map(AV_VA, a1)
                uc.mem_write(AV_VA, bytes(av[av_first : av_first + a1]))
                state["av_map"] = a1
                ret = AV_VA
            else:
                state["violations"].append("bad mmap fd=%d off=%#x len=%#x" % (a4, a5, a1))
                ret = -1
        elif nr == 215:
            if state["av_map"] and a0 == AV_VA:
                got = bytes(uc.mem_read(AV_VA, state["av_map"]))
                for k, (x, y) in enumerate(zip(av[av_first : av_first + state["av_map"]], got)):
                    if x != y:
                        if y not in allowed.get(("av", av_first + k), ()):
                            state["violations"].append("av %#x %02x->%02x" % (av_first + k, x, y))
                        state["writes"] += 1
                av[av_first : av_first + state["av_map"]] = got
                uc.mem_unmap(AV_VA, state["av_map"])
                state["av_map"] = None
            ret = 0
        elif nr in (82, 83):
            ret = 0
        else:
            ret = -38
        uc.reg_write(A.UC_ARM64_REG_X0, ret & 0xFFFFFFFFFFFFFFFF)

    mu.hook_add(UC_HOOK_INTR, on_intr)
    mu.reg_write(A.UC_ARM64_REG_SP, STACK + 0x1F000)
    mu.reg_write(A.UC_ARM64_REG_LR, RET_STUB)
    mu.reg_write(A.UC_ARM64_REG_CPACR_EL1, 3 << 20)
    mu.emu_start(ctor, RET_STUB, count=2_000_000)
    txt = state["result"].decode("utf-8", "replace")
    outcome = "UNKNOWN"
    for line in txt.splitlines():
        low = line.lower()
        if "nothing is written" in low or "nothing written" in low or "refused" in low:
            outcome = "NOTHING WRITTEN"
        elif "nothing to do" in low or "already applied" in low or "already as in the file" in low:
            outcome = "NOTHING TO DO"
        elif "applied:" in low or "put back:" in low or "result: done" in low or "-> done" in low or (line.startswith("== ") and "written" in low and "nothing" not in low):
            if outcome == "UNKNOWN":
                outcome = "DONE"
    if outcome == "UNKNOWN" and "!! " not in txt and state["writes"] > 0:
        outcome = "DONE"
    return av, lm, txt, outcome, state["violations"]


def _emu_cp_lib(lib_bytes, cp_mem_init, rec_addr, allowed_ranges):
    """Run an AArch64 readcheck.c level 5/6 (MULTI_REC) .so in Unicorn with modeled coprocessor DMA."""
    from unicorn import Uc, UC_ARCH_ARM64, UC_MODE_ARM, UC_HOOK_CODE, UC_HOOK_INTR
    from unicorn import arm64_const as A

    BASE, STACK, RET_STUB = 0x10000000, 0x20000000, 0x30000000
    DMA_PHYS, DMA_VA, DMA_SZ = 0x420000000, 0x50000000, 0x4000
    STUB_ALLOC, STUB_FREE, STUB_DMA = 0x30000100, 0x30000110, 0x30000120

    mu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    mu.mem_map(BASE, 0x20000)
    mu.mem_map(STACK, 0x20000)
    mu.mem_map(RET_STUB, 0x1000)
    mu.mem_map(DMA_VA, DMA_SZ)
    for addr in (RET_STUB, STUB_ALLOC, STUB_FREE, STUB_DMA):
        mu.mem_write(addr, struct.pack("<I", 0xD65F03C0))
    stubs = {"_Z9dmm_allocjPj": STUB_ALLOC, "_Z8dmm_freej": STUB_FREE, "sen_dma_transfer": STUB_DMA}
    ctor = _load_elf64(mu, lib_bytes, BASE, stubs=stubs)

    cp = dict(cp_mem_init)  # addr -> bytearray (page-aligned or sparse dict of bytes)
    state = {"result": bytearray(), "violations": [], "writes": 0}

    def read_cp(addr, length):
        return bytes(cp.get(addr + k, 0) for k in range(length))

    def write_cp(addr, data):
        for k, b in enumerate(data):
            a = addr + k
            old = cp.get(a, 0)
            if b != old:
                if not any(lo <= a < hi for lo, hi in allowed_ranges):
                    state["violations"].append("cp %#x %02x->%02x" % (a, old, b))
                state["writes"] += 1
            cp[a] = b

    def on_stub(uc, addr, _sz, _):
        if addr == STUB_ALLOC:
            h_ptr = uc.reg_read(A.UC_ARM64_REG_X1)
            uc.mem_write(h_ptr, struct.pack("<I", 77))
            uc.reg_write(A.UC_ARM64_REG_X0, DMA_PHYS)
        elif addr == STUB_FREE:
            uc.reg_write(A.UC_ARM64_REG_X0, 0)
        elif addr == STUB_DMA:
            direction = uc.reg_read(A.UC_ARM64_REG_X0)
            src = uc.reg_read(A.UC_ARM64_REG_X1)
            dst = uc.reg_read(A.UC_ARM64_REG_X2)
            n = uc.reg_read(A.UC_ARM64_REG_X3)
            if direction == 0:
                uc.mem_write(DMA_VA + (dst - DMA_PHYS), read_cp(src, n))
            else:
                write_cp(dst, bytes(uc.mem_read(DMA_VA + (src - DMA_PHYS), n)))
            uc.reg_write(A.UC_ARM64_REG_X0, 0)

    def cstr(addr):
        out = bytearray()
        for k in range(256):
            b = bytes(mu.mem_read(addr + k, 1))
            if b == b"\x00":
                break
            out += b
        return out.decode("ascii", "replace")

    def on_intr(uc, _intno, _):
        nr = uc.reg_read(A.UC_ARM64_REG_X8)
        a0, a1, a2, a3 = [uc.reg_read(getattr(A, "UC_ARM64_REG_X%d" % k)) for k in range(4)]
        ret = 0
        if nr == 56:
            p = cstr(a1)
            ret = 4 if p == "/dev/mem" else 3 if (p.endswith(".txt") or "result" in p or "/tmp" in p or "/mnt" in p or "/dev/shm" in p) else -2
        elif nr == 57:
            ret = 0
        elif nr == 64:
            if a0 == 3:
                state["result"] += bytes(uc.mem_read(a1, a2))
            ret = a2
        elif nr == 222:
            ret = DMA_VA
        elif nr == 215:
            ret = 0
        elif nr in (82, 83):
            ret = 0
        else:
            ret = -38
        uc.reg_write(A.UC_ARM64_REG_X0, ret & 0xFFFFFFFFFFFFFFFF)

    mu.hook_add(UC_HOOK_CODE, on_stub, begin=STUB_ALLOC, end=STUB_DMA + 4)
    mu.hook_add(UC_HOOK_INTR, on_intr)
    mu.reg_write(A.UC_ARM64_REG_SP, STACK + 0x1F000)
    mu.reg_write(A.UC_ARM64_REG_LR, RET_STUB)
    mu.reg_write(A.UC_ARM64_REG_CPACR_EL1, 3 << 20)
    mu.emu_start(ctor, RET_STUB, count=3_000_000)
    txt = state["result"].decode("utf-8", "replace")
    outcome = "UNKNOWN"
    for line in txt.splitlines():
        if line.startswith("DONE: "):
            outcome = "DONE"
        elif line.startswith("NOTHING TO DO"):
            outcome = "NOTHING TO DO"
        elif "nothing is written" in line:
            outcome = "NOTHING WRITTEN"
    return cp, txt, outcome, state["violations"]


class S3Og60EmuTests(unittest.TestCase):
    @unittest.skipUnless(_find_fw(), "S3_FW_DIR not set or a7s3_501 firmware missing")
    def test_unicorn_mp_libs_and_avcam(self):
        _, av_p, lm_p = _find_fw()
        av_stock, lm_stock = av_p.read_bytes(), lm_p.read_bytes()
        l19, _, _ = _parse_mp_header(HELPER / "expected_mp_ogfile2560_hs_s_s3_v2.h")
        y_hdr, y_first, y_span = _parse_mp_header(HELPER / "expected_mp_ogfile2560_60p_s3_v1.h")
        z_hdr, z_first, z_span = _parse_mp_header(HELPER / "expected_mp_encmem_s3_v1.h")

        def apply_hdr(av0, lm0, hdr):
            av, lm = bytearray(av0), bytearray(lm0)
            for off, n, k, _s, c in hdr["mp_av"]:
                if k:
                    av[off : off + n] = c
            for off, n, k, _s, c in hdr["mp_lm"]:
                if k:
                    lm[off : off + n] = c
            return bytes(av), bytes(lm)

        def allowed_for(hdr):
            al = {}
            for off, n, k, s, c in hdr["mp_av"]:
                if k:
                    for i in range(n):
                        al.setdefault(("av", off + i), set()).update((s[i], c[i]))
            return al

        y19, y20 = (LIBS / "libJit_s3_Y19.so").read_bytes(), (LIBS / "libJit_s3_Y20.so").read_bytes()
        z19, z20 = (LIBS / "libJit_s3_Z19.so").read_bytes(), (LIBS / "libJit_s3_Z20.so").read_bytes()
        y_al, z_al = allowed_for(y_hdr), allowed_for(z_hdr)

        av, _, txt, out, v = _emu_mp_lib(y19, av_stock, lm_stock, y_first, y_span, y_al)
        self.assertEqual((out, v, bytes(av)), ("NOTHING WRITTEN", [], av_stock), txt)

        av_l19, lm_l19 = apply_hdr(av_stock, lm_stock, l19)
        av_y, lm_y, txt, out, v = _emu_mp_lib(y19, av_l19, lm_l19, y_first, y_span, y_al)
        self.assertEqual((out, v), ("DONE", []), txt)
        exp_y, _ = apply_hdr(av_l19, lm_l19, y_hdr)
        self.assertEqual(bytes(av_y), exp_y)

        av_y2, _, txt, out, v = _emu_mp_lib(y19, av_y, lm_y, y_first, y_span, y_al)
        self.assertEqual((out, v, bytes(av_y2)), ("NOTHING TO DO", [], exp_y), txt)

        av_z, lm_z, txt, out, v = _emu_mp_lib(z19, av_y, lm_y, z_first, z_span, z_al)
        self.assertEqual((out, v), ("DONE", []), txt)
        exp_z, _ = apply_hdr(av_y, lm_y, z_hdr)
        self.assertEqual(bytes(av_z), exp_z)

        av_z2, _, txt, out, v = _emu_mp_lib(z19, av_z, lm_z, z_first, z_span, z_al)
        self.assertEqual((out, v, bytes(av_z2)), ("NOTHING TO DO", [], exp_z), txt)

        av_bad, _, txt, out, v = _emu_mp_lib(y20, av_z, lm_z, y_first, y_span, y_al)
        self.assertEqual((out, v, bytes(av_bad)), ("NOTHING WRITTEN", [], exp_z), txt)

        av_uz, _, txt, out, v = _emu_mp_lib(z20, av_z, lm_z, z_first, z_span, z_al)
        self.assertEqual((out, v, bytes(av_uz)), ("DONE", [], exp_y), txt)
        av_uy, _, txt, out, v = _emu_mp_lib(y20, av_uz, lm_z, y_first, y_span, y_al)
        self.assertEqual((out, v, bytes(av_uy)), ("DONE", [], av_l19), txt)

        av_for = bytearray(av_l19)
        av_for[0x38D8F8 + 8] ^= 0x10
        av_fb, _, txt, out, v = _emu_mp_lib(y19, av_for, lm_l19, y_first, y_span, y_al)
        self.assertEqual((out, v, bytes(av_fb)), ("NOTHING WRITTEN", [], bytes(av_for)), txt)

        # Real A7S III av-cam.bin UNITFN + throughput gate (0x217c2c / 0x217fe8)
        from unicorn import Uc, UC_ARCH_ARM64, UC_MODE_ARM
        from unicorn import arm64_const as A
        self.assertEqual(struct.unpack_from("<3I", av_z, 0x326D20), (0x470, 0x471, 0x46F))
        self.assertEqual(struct.unpack_from("<4I", av_z, 0x38D8F8), (0x486, 0x486, 0x477, 0x47A))
        self.assertEqual(struct.unpack_from("<I", av_z, 0x217C30)[0] & 0xFF000000, 0x34000000)
        mu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
        AVB = 0x40000000
        mu.mem_map(AVB, 0xD00000)
        mu.mem_write(AVB, bytes(av_z[:0xD00000]))
        mu.reg_write(A.UC_ARM64_REG_X24, 3840 * 2560)
        mu.reg_write(A.UC_ARM64_REG_X25, 3840 * 2560 * 60)
        mu.reg_write(A.UC_ARM64_REG_X8, 0x870001)
        mu.emu_start(AVB + 0x217FE8, AVB + 0x218004, count=64)
        nzcv = mu.reg_read(A.UC_ARM64_REG_NZCV)
        self.assertTrue((((nzcv >> 29) & 1) == 0) or (((nzcv >> 30) & 1) == 1))

    @unittest.skipUnless(_find_fw(), "S3_FW_DIR not set or a7s3_501 firmware missing")
    def test_unicorn_v5_v6_ntsc_and_pal(self):
        cp_p, _, _ = _find_fw()
        cp_raw = cp_p.read_bytes()
        sq = json.loads((DESIGNS / "ogsq60_s3_v1.json").read_text(encoding="utf-8"))
        v5_lib = (LIBS / "libJit_s3_V5.so").read_bytes()
        v6_lib = (LIBS / "libJit_s3_V6.so").read_bytes()

        # Synthetic pointer chain matching IMAGER=0x12a41f0 -> ctrl=0x2000000 -> +0x698 obj=0x2001000 -> ids=0x2002000, base=0x2003000
        IMAGER, CTRL, OBJ, IDS, REC_BASE, REC_SZ = 0x12A41F0, 0x2000000, 0x2001000, 0x2002000, 0x2003000, 0x15C
        REC_ADDR = REC_BASE + 10 * REC_SZ

        def build_mem(apply_l5, variant, corrupt=False):
            m = {}
            def put(addr, data):
                for k, b in enumerate(data):
                    m[addr + k] = b
            # Populate all required_sites and patch lines from cpapp-b.bin
            for rs in sq["required_sites"]:
                a = int(rs["addr"], 16)
                data = bytes.fromhex(rs["bytes"] if apply_l5 else rs["stock"])
                put(a, data)
            for p in sq["patches"]:
                a = int(p["addr"], 16)
                old_b = bytes.fromhex(p["old"])
                # Grab surrounding 64-byte lines from cpapp-b.bin
                lo = (a & ~63)
                hi = (a + len(old_b) + 63) & ~63
                for x in range(lo, hi):
                    m.setdefault(x, cp_raw[x - CP_BASE])
                put(a, old_b)
            # Pointer chain
            put(IMAGER, struct.pack("<I", CTRL))
            put(CTRL + 0x698, struct.pack("<I", OBJ))
            put(OBJ, struct.pack("<6I", 0, 13, IDS, 0, REC_BASE, 0))
            put(IDS + 10 * 4, struct.pack("<I", 0x820))
            put(REC_ADDR, bytes.fromhex(sq["stored_records"]["0x820"][variant]["stock"]))
            if corrupt:
                a = int(sq["patches"][0]["addr"], 16)
                m[a] ^= 0xFF
            return m

        allowed = [(int(p["addr"], 16), int(p["addr"], 16) + len(bytes.fromhex(p["old"]))) for p in sq["patches"]]
        allowed.append((REC_ADDR, REC_ADDR + REC_SZ))

        # 1. V5 refuses when L5 is not applied
        m_stk = build_mem(apply_l5=False, variant="ntsc")
        m_after, txt, out, v = _emu_cp_lib(v5_lib, m_stk, REC_ADDR, allowed)
        self.assertEqual((out, v, m_after), ("NOTHING WRITTEN", [], m_stk), txt)

        # 2. Both NTSC and PAL: V5 apply -> V5 idempotent -> V6 putback == exact L5 state
        for var in ("ntsc", "pal"):
            m_l5 = build_mem(apply_l5=True, variant=var)
            m_v5, txt, out, v = _emu_cp_lib(v5_lib, m_l5, REC_ADDR, allowed)
            self.assertEqual((out, v), ("DONE", []), txt)
            for p in sq["patches"]:
                a = int(p["addr"], 16)
                new_b = bytes.fromhex(p["new"])
                self.assertEqual(bytes(m_v5[a + k] for k in range(len(new_b))), new_b)
            exp_rec = bytes.fromhex(sq["stored_records"]["0x820"][var]["design"])
            self.assertEqual(bytes(m_v5[REC_ADDR + k] for k in range(REC_SZ)), exp_rec)

            # Re-running V5: the 19 patch sites and stored record all report "already holds the target bytes";
            # the 2 required L5 guard sites (stock == changed == v5_new) match FROM so readcheck.c reports DONE with 0 byte changes.
            m_v5_2, txt, out, v = _emu_cp_lib(v5_lib, m_v5, REC_ADDR, allowed)
            self.assertEqual((out, v, m_v5_2), ("DONE", [], m_v5), txt)
            self.assertEqual(txt.count("already holds the target bytes"), 20, txt)

            m_v6, txt, out, v = _emu_cp_lib(v6_lib, m_v5, REC_ADDR, allowed)
            self.assertEqual((out, v), ("DONE", []), txt)
            for k in set(m_v6) | set(m_l5):
                self.assertEqual(m_v6.get(k, 0), m_l5.get(k, 0), "mismatch at %#x" % k)

        # 3. Foreign byte refusal
        m_bad = build_mem(apply_l5=True, variant="ntsc", corrupt=True)
        m_after, txt, out, v = _emu_cp_lib(v5_lib, m_bad, REC_ADDR, allowed)
        self.assertEqual((out, v, m_after), ("NOTHING WRITTEN", [], m_bad), txt)


if __name__ == "__main__":
    unittest.main()