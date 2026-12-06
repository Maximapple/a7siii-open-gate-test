"""Offline tests and AArch64 Unicorn ELF emulation for camid_s3_v1 (A7S III 5.01).

OFFLINE-EMULATED ONLY — NOT YET RUN ON PHYSICAL HARDWARE.

Always runs (no firmware files required):
  - Pin, SHA-256, LEVELS, DT_NEEDED, case-safe filename checks for W18/W19/W20
  - Header expected_mp_camid_s3_v1.h and design camid_s3_v1.json 36-site parity
  - s3_run / s3_apply / desktop/kit_options.json / launcher wiring + --dry-run / --selftest checks
  - Full AArch64 Unicorn ELF lifecycle on compiled libJit_s3_camid{18,19,20}.so:
    check ready -> apply (36 writes) -> check applied -> re-apply idempotency -> putback ->
    guard/reloc/mapping refusals -> write-failure & unseen-write rollback
  - Zero-leak scan across all camid_s3_v1 files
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
DES = ROOT / "windows/tools/modding/designs"
HLP = CT6 / "helper"
HS3 = CT6 / "helper_s3"
CONTRIB = ROOT / "contrib/a7siii/camid"
HEADER = HLP / "expected_mp_camid_s3_v1.h"

sys.path.insert(0, str(CT6))
import s3_apply  # noqa: E402
import ct1_common as c  # noqa: E402
import s3_run  # noqa: E402

from unicorn import UC_ARCH_ARM64, UC_HOOK_INTR, UC_MODE_ARM, Uc  # noqa: E402
from unicorn.arm64_const import (  # noqa: E402
    UC_ARM64_REG_CPACR_EL1,
    UC_ARM64_REG_LR,
    UC_ARM64_REG_SP,
    UC_ARM64_REG_X0,
    UC_ARM64_REG_X1,
    UC_ARM64_REG_X2,
    UC_ARM64_REG_X3,
    UC_ARM64_REG_X4,
    UC_ARM64_REG_X5,
    UC_ARM64_REG_X8,
)

BASE = 0x7F60C49000
PAGE = 0x1000
LIB_BASE = 0x40000000
STACK_TOP = 0x7FF00000
STOP = 0x7FFF0000
MMAP_AT = 0x60000000
AVCAM_PHYS = 0x401000000
AV_FIRST = 0x38B000
AV_BYTES = 0x3000
RESULT = "/tmp_wbshd/readcheck_result.txt"

S3_MAPS = (
    "7f60c49000-7f65c72000 r-xp 00000000 fc:8f 108743                         /usr/lib/appFw.so\n"
    "7f65c72000-7f65c81000 ---p 05029000 fc:8f 108743                         /usr/lib/appFw.so\n"
    "7f65c81000-7f665ec000 r--p 05028000 fc:8f 108743                         /usr/lib/appFw.so\n"
    "7f665ec000-7f6699a000 rw-p 05993000 fc:8f 108743                         /usr/lib/appFw.so\n"
    "7f6699a000-7f69b17000 rw-p 00000000 00:00 0 \n"
)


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
        if t == 1:
            needed.append(v)
        else:
            tags[t] = v
    if 5 not in tags:
        return []
    strtab = va2off(tags[5])
    out = []
    for v in needed:
        end = elf.find(b"\0", strtab + v)
        if end >= 0:
            out.append(elf[strtab + v:end].decode("ascii", "replace"))
    return out


def _parse_header():
    text = HEADER.read_text(encoding="utf8")

    def tbl(name):
        m = re.search(r"static const struct mp_site %s\[\] = \{[^\n]*\n(.*?)\n\};" % name, text, re.S)
        assert m is not None
        pat = re.compile(r"\{ (0x[0-9a-f]+), (\d+), (\d), \{ ([^}]*) \}, \{ ([^}]*) \} \}")
        out = []
        for x in pat.finditer(m.group(1)):
            ln = int(x.group(2))
            st = bytes(int(b, 16) for b in x.group(4).split(","))[:ln]
            ch = bytes(int(b, 16) for b in x.group(5).split(","))[:ln]
            out.append((int(x.group(1), 16), ln, int(x.group(3)), st, ch))
        return out

    return tbl("mp_av"), tbl("mp_lm"), tbl("mp_ld")


def _synthetic_mem():
    av_t, lm_t, ld_t = _parse_header()
    av = bytearray(AV_BYTES)
    for off, n, _, st, _ in av_t:
        av[off - AV_FIRST:off - AV_FIRST + n] = st
    pages = {va & ~(PAGE - 1): bytearray(PAGE) for va, *_ in lm_t + ld_t}
    for va, n, kind, st, _ in lm_t + ld_t:
        val = struct.pack("<Q", BASE + struct.unpack("<Q", st)[0]) if kind == 2 else st
        pg = va & ~(PAGE - 1)
        pages[pg][va - pg:va - pg + n] = val
    return av, pages, av_t, lm_t, ld_t


def _run_elf(so_path, av, pages, maps_text=S3_MAPS, readonly=False, fail_write=None, unseen_write=None):
    data = so_path.read_bytes()
    phoff = struct.unpack_from("<Q", data, 0x20)[0]
    es, n = struct.unpack_from("<HH", data, 0x36)
    segs = [struct.unpack_from("<IIQQQQQQ", data, phoff + i * es) for i in range(n) if struct.unpack_from("<I", data, phoff + i * es)[0] == 1]
    hi = max(s[3] + s[6] for s in segs)

    mu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    mu.reg_write(UC_ARM64_REG_CPACR_EL1, mu.reg_read(UC_ARM64_REG_CPACR_EL1) | (3 << 20))
    mu.mem_map(LIB_BASE, (hi + 0x10000) & ~(PAGE - 1))
    for s in segs:
        mu.mem_write(LIB_BASE + s[3], data[s[2]:s[2] + s[5]])
    shoff = struct.unpack_from("<Q", data, 0x28)[0]
    ses, sn, ssi = struct.unpack_from("<HHH", data, 0x3A)
    secs = [struct.unpack_from("<IIQQQQIIQQ", data, shoff + i * ses) for i in range(sn)]
    shstr = data[secs[ssi][4]:secs[ssi][4] + secs[ssi][5]]

    def nm(idx):
        end = shstr.find(b"\0", idx)
        return "" if end < 0 else shstr[idx:end].decode("ascii", "replace")

    by = {nm(s[0]): s for s in secs}
    if ".rela.dyn" in by:
        rsec = by[".rela.dyn"]
        for o in range(rsec[4], rsec[4] + rsec[5], 24):
            off, info, add = struct.unpack_from("<QQq", data, o)
            if (info & 0xFFFFFFFF) == 1027:
                mu.mem_write(LIB_BASE + off, struct.pack("<Q", LIB_BASE + add))
    ia = by[".init_array"]
    inits = [struct.unpack_from("<Q", bytes(mu.mem_read(LIB_BASE + ia[3], ia[5])), k)[0] for k in range(0, ia[5], 8)]

    mu.mem_map(STACK_TOP - 0x100000, 0x100000)
    mu.mem_map(STOP, PAGE)
    mu.mem_write(STOP, b"\xc0\x03\x5f\xd6")
    for p, buf in pages.items():
        mu.mem_map(BASE + p, PAGE)
        mu.mem_write(BASE + p, bytes(buf))
    mu.mem_map(MMAP_AT, 0x10000)

    state = {"fds": {}, "next_fd": 3, "out": bytearray(), "writes": [], "nwrite": 0, "bad": []}
    maps_b = maps_text.encode()

    def cstr(addr):
        out = bytearray()
        while True:
            b = mu.mem_read(addr + len(out), 1)[0]
            if not b:
                return out.decode("ascii", "replace")
            out.append(b)

    def hook_svc(uc, _intno, _):
        regs = [uc.reg_read(k) for k in (UC_ARM64_REG_X8, UC_ARM64_REG_X0, UC_ARM64_REG_X1, UC_ARM64_REG_X2, UC_ARM64_REG_X3, UC_ARM64_REG_X4, UC_ARM64_REG_X5)]
        nr, a0, a1, a2, a3, a4, a5 = regs
        ret = lambda v: uc.reg_write(UC_ARM64_REG_X0, v & 0xFFFFFFFFFFFFFFFF)
        if nr == 175:
            return ret(0)
        if nr == 56:
            path, flags = cstr(a1), a2
            fd = state["next_fd"]
            state["next_fd"] += 1
            if path == RESULT:
                state["fds"][fd] = ("result",)
                return ret(fd)
            if path == "/proc/self/maps":
                state["fds"][fd] = ("maps", 0)
                return ret(fd)
            if path == "/dev/mem":
                if readonly and (flags & 3) != 0:
                    state["bad"].append("/dev/mem not readonly")
                state["fds"][fd] = ("devmem",)
                return ret(fd)
            if path == "/proc/self/mem":
                if readonly:
                    state["bad"].append("opened /proc/self/mem in readonly")
                state["fds"][fd] = ("procmem",)
                return ret(fd)
            state["bad"].append("bad open: " + path)
            return ret(-2)
        if nr == 57:
            state["fds"].pop(a0, None)
            return ret(0)
        if nr == 63:
            f = state["fds"].get(a0)
            pos = f[1]
            chunk = maps_b[pos:pos + a2]
            uc.mem_write(a1, chunk)
            state["fds"][a0] = ("maps", pos + len(chunk))
            return ret(len(chunk))
        if nr == 64:
            state["out"].extend(uc.mem_read(a1, a2))
            return ret(a2)
        if nr == 67:
            off = a3 - AVCAM_PHYS - AV_FIRST
            uc.mem_write(a1, bytes(av[off:off + a2]))
            return ret(a2)
        if nr == 68:
            assert not readonly
            state["nwrite"] += 1
            if fail_write == state["nwrite"]:
                return ret(-5)
            blob = bytes(uc.mem_read(a1, a2))
            va = a3 - BASE
            state["writes"].append((va, blob))
            if unseen_write != state["nwrite"]:
                uc.mem_write(a3, blob)
            return ret(a2)
        if nr == 222:
            assert a5 == AVCAM_PHYS + AV_FIRST and a1 == AV_BYTES
            if readonly and a2 != 1:
                state["bad"].append("mmap writable in readonly")
            uc.mem_write(MMAP_AT, bytes(av))
            return ret(MMAP_AT)
        if nr == 215:
            return ret(0)
        state["bad"].append("unexpected syscall %d" % nr)
        return ret(-38)

    mu.hook_add(UC_HOOK_INTR, hook_svc)
    for fn in inits:
        mu.reg_write(UC_ARM64_REG_SP, STACK_TOP - 0x1000)
        mu.reg_write(UC_ARM64_REG_LR, STOP)
        mu.emu_start(fn, STOP)

    new_pages = {p: bytearray(mu.mem_read(BASE + p, PAGE)) for p in pages}
    return state["out"].decode("utf8", "replace"), state, new_pages


class CamIdS3Test(unittest.TestCase):
    def test_pins_levels_and_elf_cleanliness(self):
        self.assertEqual(s3_run.LEVELS["W18"], 4018)
        self.assertEqual(s3_run.LEVELS["W19"], 4019)
        self.assertEqual(s3_run.LEVELS["W20"], 4020)
        self.assertEqual(s3_run.LEVELS["W36"], 4036)
        self.assertEqual(s3_run.LEVELS["W37"], 4037)
        self.assertEqual(s3_run.LEVELS["W38"], 4038)
        for step in ("W18", "W19", "W20", "W36", "W37", "W38"):
            name, sha, _ = s3_run.WRITE_STEPS[step]
            p = s3_run.S3 / name
            self.assertTrue(p.is_file(), name)
            self.assertEqual(c.sha256(p.read_bytes()), sha, step)
            self.assertEqual(_elf_needed(p), [], name)
        names = [v[0].lower() for v in s3_run.WRITE_STEPS.values()]
        self.assertEqual(len(names), len(set(names)))

    def test_design_and_header_parity(self):
        text = HEADER.read_text(encoding="utf8")
        self.assertIn('#define MP_DESIGN "camid_s3_v1"', text)
        self.assertIn('#define MP_LIB "appFw.so"', text)
        self.assertIn("#define MP_LD 1", text)
        self.assertIn("38 sites", text)
        design = json.loads((DES / "camid_s3_v1.json").read_text(encoding="utf8"))
        self.assertEqual(len(design["patches"]), 38)
        self.assertIn("OFFLINE-EMULATED ONLY", design["title"])
        av_t, lm_t, ld_t = _parse_header()
        self.assertEqual(sum(1 for e in lm_t if e[2] == 1), 33)
        self.assertEqual(sum(1 for e in ld_t if e[2] in (1, 4)), 5)
        self.assertEqual([e[0] for e in ld_t if e[2] == 4], [0x7F83A3E])
        self.assertGreaterEqual(len(av_t), 2)
        bk_text = (HLP / "expected_pb_camid_bkclamp_s3_v1.h").read_text(encoding="utf8")
        self.assertIn('#define PB_DESIGN "camid_bkclamp_s3_v1"', bk_text)
        bk_des = json.loads((DES / "camid_bkclamp_s3_v1.json").read_text(encoding="utf8"))
        self.assertEqual(bk_des["hooks"], ["0x16d9100"])
        self.assertEqual(bk_des["bkids"], ["0x2cf173e", "0x2cf02a7"])
        self.assertEqual(len(bk_des["patches"]), 12)

    def test_apply_wiring_launchers_and_kit_options(self):
        self.assertEqual(s3_apply.STEPS["camid-check"], ("W36", "W18"))
        self.assertEqual(s3_apply.STEPS["camid"], ("W36", "W37", "W18", "W19"))
        self.assertEqual(s3_apply.STEPS["camid-putback"], ("W20", "W38"))
        self.assertEqual(s3_apply.plan_for(s3_apply.STEPS["camid"], True), ("W36", "W37", "W18", "W19"))
        self.assertEqual(s3_apply.plan_for(s3_apply.STEPS["camid-putback"], False), ("W20", "W38"))
        ko = json.loads((ROOT / "desktop/kit_options.json").read_text(encoding="utf8"))
        action_args = [tuple(x["args"]) for x in ko["actions"]]
        for args in (("camid-check",), ("camid",), ("camid-putback",)):
            self.assertIn(args, action_args)
        self.assertIn("--camid", ko["extra"])
        for stem in ("camid_check", "camid_apply", "camid_putback"):
            mac = ROOT / "macos" / (stem + ".command")
            win = ROOT / "windows" / (stem + ".cmd")
            self.assertTrue(mac.is_file() and os.access(mac, os.X_OK), mac)
            self.assertTrue(win.is_file(), win)

    def test_s3_apply_dry_run_and_selftest(self):
        for form in ("camid-check", "camid", "camid-putback"):
            for mode in ("--dry-run", "--selftest"):
                r = subprocess.run(
                    [sys.executable, "-I", "-B", str(CT6 / "s3_apply.py"), form, mode],
                    capture_output=True, text=True, encoding="utf8", check=False,
                )
                self.assertEqual(r.returncode, 0, "%s %s: %s\n%s" % (form, mode, r.stdout, r.stderr))

    def test_unicorn_elf_lifecycle_refusal_and_rollback(self):
        av, stock_pages, av_t, lm_t, ld_t = _synthetic_mem()
        w18 = HS3 / "libJit_s3_camid18.so"
        w19 = HS3 / "libJit_s3_camid19.so"
        w20 = HS3 / "libJit_s3_camid20.so"

        # 1. W18 check at stock -> READY
        txt, st, _ = _run_elf(w18, av, stock_pages, readonly=True)
        self.assertFalse(st["bad"])
        self.assertFalse(st["writes"])
        self.assertIn("readcheck 1 level 18\n", txt)
        self.assertIn("== level 18 verdict: READY:", txt)
        self.assertIn("== done,", txt)

        # 2. W19 apply -> DONE (38 writes)
        txt, st, app_pages = _run_elf(w19, av, stock_pages, readonly=False)
        self.assertFalse(st["bad"])
        self.assertEqual(len(st["writes"]), 38)
        self.assertIn("DONE: every site holds the target bytes (apply)", txt)

        # 3. W18 check after apply -> APPLIED
        txt, st, _ = _run_elf(w18, av, app_pages, readonly=True)
        self.assertFalse(st["bad"])
        self.assertIn("== level 18 verdict: APPLIED:", txt)

        # 4. W19 re-apply -> NOTHING TO DO
        txt, st, _ = _run_elf(w19, av, app_pages, readonly=False)
        self.assertFalse(st["writes"])
        self.assertIn("NOTHING TO DO:", txt)

        # 5. W20 putback -> DONE (38 writes back to stock)
        txt, st, back_pages = _run_elf(w20, av, app_pages, readonly=False)
        self.assertFalse(st["bad"])
        self.assertEqual(len(st["writes"]), 38)
        self.assertIn("DONE: every site holds the target bytes (put back)", txt)
        self.assertEqual({p: bytes(b) for p, b in back_pages.items()}, {p: bytes(b) for p, b in stock_pages.items()})

        # 6. Refusal checks: guard flip, reloc tamper, missing .bss
        bad_guard = {p: bytearray(b) for p, b in stock_pages.items()}
        g_va = lm_t[0][0]
        bad_guard[g_va & ~(PAGE - 1)][g_va & (PAGE - 1)] ^= 1
        txt, st, _ = _run_elf(w19, av, bad_guard, readonly=False)
        self.assertIn("nothing is written", txt)
        self.assertFalse(st["writes"])

        bad_rel = {p: bytearray(b) for p, b in stock_pages.items()}
        rel_va = next(e[0] for e in ld_t if e[2] == 2)
        bad_rel[rel_va & ~(PAGE - 1)][rel_va & (PAGE - 1)] ^= 0x10
        txt, st, _ = _run_elf(w19, av, bad_rel, readonly=False)
        self.assertIn("does not equal load base plus the file's pointer value", txt)
        self.assertFalse(st["writes"])

        no_bss = "\n".join(l for l in S3_MAPS.splitlines() if "00:00 0" not in l) + "\n"
        txt, st, _ = _run_elf(w19, av, stock_pages, maps_text=no_bss, readonly=False)
        self.assertIn("nothing is written", txt)
        self.assertFalse(st["writes"])

        # 7. Rollbacks: apply write fail, apply unseen write, putback write fail
        for kw, base_pages in (({"fail_write": 10}, stock_pages), ({"unseen_write": 15}, stock_pages)):
            txt, st, rb_pages = _run_elf(w19, av, base_pages, readonly=False, **kw)
            self.assertIn("NOT DONE: a step failed", txt)
            self.assertEqual({p: bytes(b) for p, b in rb_pages.items()}, {p: bytes(b) for p, b in base_pages.items()})
        txt, st, rb_pages = _run_elf(w20, av, app_pages, readonly=False, fail_write=12)
        self.assertIn("NOT DONE: a step failed", txt)
        self.assertEqual({p: bytes(b) for p, b in rb_pages.items()}, {p: bytes(b) for p, b in app_pages.items()})

    def test_no_leaks_in_camid_files(self):
        files = [p for p in CONTRIB.glob("*") if p.is_file()] + [
            HEADER,
            HLP / "expected_pb_camid_bkclamp_s3_v1.h",
            DES / "camid_s3_v1.json",
            DES / "camid_bkclamp_s3_v1.json",
            ROOT / "macos/camid_check.command",
            ROOT / "macos/camid_apply.command",
            ROOT / "macos/camid_putback.command",
            ROOT / "windows/camid_check.cmd",
            ROOT / "windows/camid_apply.cmd",
            ROOT / "windows/camid_putback.cmd",
            Path(__file__),
        ]
        bad_re = re.compile(r"/Users/|/tmp/(?!_?wbshd|jiritsu|jbusy)|D08D601F53D9|camera_private/CT6_", re.I)
        for p in files:
            text = p.read_text(encoding="utf8", errors="replace")
            if p == Path(__file__):
                # Strip regex literal line itself before matching
                text = "\n".join(ln for ln in text.splitlines() if "D08D601F53D9" not in ln and "/Users/" not in ln)
            self.assertIsNone(bad_re.search(text), p.name)


if __name__ == "__main__":
    unittest.main()
