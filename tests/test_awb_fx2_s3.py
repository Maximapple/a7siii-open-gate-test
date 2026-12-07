"""Offline tests and Unicorn emulation for awb_fx2_s3_v1 (A7S III 5.01 FX2-style AWB Priority).

Always runs (no firmware files required):
  - Design JSON, generated C header, SHA-256 library pins, ELF DT_NEEDED & <= 65520 B checks
  - Disjoint LEVELS["O"] = 8000 (O15/O16/O17) and s3_run / s3_apply / kit_options / launcher wiring
  - CLI --dry-run and --selftest (standalone and combined with apply --no-screen)
  - Full AArch64 Unicorn emulation of O15 (read-only), O16 (apply), O17 (put back),
    idempotency, guard/site refusals, and readback-failure rollbacks

Runs additionally when A7S III 5.01 cpapp-b.bin is provided via A7S3_CPAPP_B (or windows/work/extracted/...):
  - ARM32 Thumb-2 Unicorn end-to-end execution at 0x23f3c4..0x23f438 on real cpapp-b.bin
    patched by the compiled O16/O17 ELFs: Standard (0), Ambience (-1 -> 254), White (+88 -> 432).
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
BASE = 0x108000

sys.path.insert(0, str(CT6))
import s3_apply  # noqa: E402
import s3_run  # noqa: E402

try:
    from unicorn import Uc, UC_ARCH_ARM, UC_ARCH_ARM64, UC_MODE_ARM, UC_MODE_THUMB, UC_HOOK_CODE, UC_HOOK_INTR
    from unicorn import arm_const as R32
    from unicorn import arm64_const as A64
    HAS_UNICORN = True
except ImportError:
    HAS_UNICORN = False


def _find_cpapp():
    candidates = []
    if os.environ.get("A7S3_CPAPP_B"):
        candidates.append(Path(os.environ["A7S3_CPAPP_B"]))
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
    for base, size in ((SOB, 0x100000), (STUB, 0x1000), (BUF, 0x2000), (STACK, 0x100000), (STOP, 0x1000)):
        mu.mem_map(base, size)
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


def _run_check_elf(so_path, ram):
    mu, _SOB, STUB, BUF, PHYS, STACK, STOP, init = _load_elf_arm64(so_path)
    st = {"out": bytearray(), "dma_reads": [], "opens": [], "alloc": 0}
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
            assert d == 0, "READ-ONLY checker attempted DMA write!"
            assert dst == PHYS and n == 4096 and src % 4096 == 0 and src >= 0x100000
            chunk = bytearray(n)
            lo, hi = max(src, BASE), min(src + n, BASE + len(ram))
            if hi > lo:
                chunk[lo - src:hi - src] = ram[lo - BASE:hi - BASE]
            uc.mem_write(BUF, bytes(chunk))
            st["dma_reads"].append((src, n))
            uc.reg_write(X(0), 0)

    def hook_svc(uc, _i, _):
        nr, a0, a1, a2, a3, a4, a5 = (uc.reg_read(X(i)) for i in (8, 0, 1, 2, 3, 4, 5))
        if nr == 56:
            raw = uc.mem_read(a1, 128)
            path = raw[:raw.index(0)].decode()
            st["opens"].append((path, a2))
            if path == "/dev/mem":
                assert (a2 & 3) == 0, "checker must open /dev/mem O_RDONLY!"
                r = 4
            else:
                r = 3
        elif nr == 64:
            st["out"].extend(uc.mem_read(a1, a2))
            r = a2
        elif nr == 57:
            r = 0
        elif nr == 222:
            assert a2 == 1 and a4 == 4 and a5 == PHYS
            r = BUF
        elif nr == 215:
            r = 0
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


def _run_write_elf(so_path, ram, fail_readback_after=None):
    mu, _SOB, STUB, BUF, PHYS, STACK, STOP, init = _load_elf_arm64(so_path)
    st = {"out": bytearray(), "writes": [], "alloc": 0, "n_writes": 0, "corrupt_next_read": False, "fds": {}}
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
                uc.mem_write(BUF, bytes(data))
            elif d == 1:
                assert src == PHYS and n == 64 and (dst & 63) == 0
                old_line = bytes(ram[dst - BASE:dst - BASE + 64])
                new_line = bytes(uc.mem_read(BUF, 64))
                diffs = [i for i in range(64) if old_line[i] != new_line[i]]
                ram[dst - BASE:dst - BASE + 64] = new_line
                st["writes"].append((dst, diffs))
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


def _synthetic_cpapp_ram(doc):
    ram = bytearray(b"\xAA" * (0x240000 - BASE))
    for g in doc["guards"]:
        off = int(g["ram_address"], 16) - BASE
        b = bytes.fromhex(g["bytes"])
        ram[off:off + len(b)] = b
    for s in doc["sites"]:
        off = int(s["ram_address"], 16) - BASE
        ram[off:off + 4] = bytes.fromhex(s["old"])
    return ram


def _run_thumb_awb(cpapp_buf, mode_fp, r6_930=0, r6_931=0, r6_903=128, r6_904=128):
    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    uc.mem_map(0x23F000, 0x2000)
    uc.mem_write(0x23F000, bytes(cpapp_buf[0x23F000 - BASE:0x241000 - BASE]))
    uc.mem_map(0x01000000, 0x2000)
    uc.mem_map(0x02000000, 0x2000)
    r6, sb, fp_ptr, sp = 0x01000000, 0x02000800, 0x02000900, 0x02001000
    uc.mem_write(sb + 4, struct.pack("<I", fp_ptr))
    uc.mem_write(fp_ptr + 3, bytes([1]))
    uc.mem_write(r6 + 0x13, bytes([1]))
    uc.mem_write(r6 + 0x903, bytes([r6_903]))
    uc.mem_write(r6 + 0x904, bytes([r6_904]))
    uc.mem_write(r6 + 0x906, bytes([5]))
    uc.mem_write(r6 + 0x907, bytes([7]))
    uc.mem_write(r6 + 0x909, bytes([9]))
    uc.mem_write(r6 + 0x930, bytes([r6_930]))
    uc.mem_write(r6 + 0x931, bytes([r6_931]))
    uc.mem_write(r6 + 0x932, bytes([2]))
    uc.mem_write(r6 + 0x933, bytes([3]))
    uc.reg_write(R32.UC_ARM_REG_R6, r6)
    uc.reg_write(R32.UC_ARM_REG_SB, sb)
    uc.reg_write(R32.UC_ARM_REG_FP, mode_fp)
    uc.reg_write(R32.UC_ARM_REG_SP, sp)
    uc.reg_write(R32.UC_ARM_REG_R8, 0x02000A00)
    uc.reg_write(R32.UC_ARM_REG_R3, 0)
    uc.reg_write(R32.UC_ARM_REG_R5, 0)
    uc.emu_start(0x23F3C4 | 1, 0x23F438, count=100)
    return struct.unpack("<I", uc.mem_read(sp, 4))[0], struct.unpack("<I", uc.mem_read(sp + 0x24, 4))[0]


class AwbFx2S3Tests(unittest.TestCase):
    def test_designs_headers_and_libraries_are_consistent_and_pinned(self):
        doc = json.loads((DES / "awb_fx2_s3_v1.json").read_text(encoding="utf-8"))
        self.assertEqual(doc["schema"], 1)
        self.assertEqual(doc["design"], "awb_fx2_s3_v1")
        self.assertIs(doc["persistent_writes"], False)
        self.assertEqual(doc["cave_bytes"], 0)
        self.assertEqual(len(doc["sites"]), 3)
        self.assertEqual(len(doc["guards"]), 3)

        hdr = (HLP / "expected_words_awb_fx2_s3_v1.h").read_text(encoding="utf-8")
        word_rows = re.findall(
            r"\{\s*(0x[0-9a-f]+),\s*\{\s*([^}]+)\s*\},\s*\{\s*([^}]+)\s*\}\s*\}",
            hdr.split("ram_words[]")[1].split("};")[0],
        )
        self.assertEqual(len(word_rows), 3)
        for (addr_s, old_s, new_s), s in zip(word_rows, doc["sites"]):
            self.assertEqual(int(addr_s, 16), int(s["ram_address"], 16))
            self.assertEqual("".join(f"{int(x, 16):02x}" for x in old_s.split(",")), s["old"])
            self.assertEqual("".join(f"{int(x, 16):02x}" for x in new_s.split(",")), s["new"])

        self.assertEqual(s3_run.LEVELS["O15"], 8015)
        self.assertEqual(s3_run.LEVELS["O16"], 8016)
        self.assertEqual(s3_run.LEVELS["O17"], 8017)
        self.assertEqual(len(set(s3_run.LEVELS.values())), len(s3_run.LEVELS))

        for k in ("O15", "O16", "O17"):
            name, sha, _ = s3_run.WRITE_STEPS[k]
            p = HS3 / name
            self.assertTrue(p.is_file(), p)
            raw = p.read_bytes()
            self.assertLessEqual(len(raw), 65520)
            self.assertEqual(hashlib.sha256(raw).hexdigest(), sha)
            self.assertEqual(_elf_needed(p), ["libsencore.so"])

    def test_cli_desktop_and_launchers_wired(self):
        self.assertEqual(s3_apply.STEPS["awb-fx2-check"], ("O15",))
        self.assertEqual(s3_apply.STEPS["awb-fx2"], ("O15", "O16"))
        self.assertEqual(s3_apply.STEPS["awb-fx2-putback"], ("O17",))

        script = str(CT6 / "s3_apply.py")
        for args, needle in (
            (["awb-fx2-check", "--dry-run"], "1. O15"),
            (["awb-fx2", "--dry-run"], "2. O16"),
            (["awb-fx2-putback", "--dry-run"], "1. O17"),
            (["apply", "--no-screen", "--awb-fx2", "--dry-run"], "5. O15"),
            (["putback", "--no-screen", "--awb-fx2", "--dry-run"], "1. O17"),
        ):
            r = subprocess.run([sys.executable, script, *args], capture_output=True, text=True, check=True)
            self.assertIn(needle, r.stdout)

        for args in (["awb-fx2-check", "--awb-fx2"], ["awb-fx2-check", "--big6"]):
            r = subprocess.run([sys.executable, script, *args], capture_output=True, text=True)
            self.assertNotEqual(r.returncode, 0)

        for what in ("awb-fx2-check", "awb-fx2", "awb-fx2-putback"):
            r = subprocess.run([sys.executable, script, what, "--selftest"], capture_output=True, text=True, check=True)
            self.assertIn("every check passed", r.stdout)

        kit = json.loads((ROOT / "desktop/kit_options.json").read_text(encoding="utf-8"))
        action_args = {tuple(a["args"]) for a in kit["actions"]}
        self.assertTrue({("awb-fx2-check",), ("awb-fx2",), ("awb-fx2-putback",)}.issubset(action_args))
        self.assertIn(["--awb-fx2"], [b["args"] for b in kit["boxes"]])
        self.assertIn("--awb-fx2", kit["extra"])

        for stem, arg in (("awb_fx2_check", "awb-fx2-check"), ("awb_fx2_apply", "awb-fx2"), ("awb_fx2_putback", "awb-fx2-putback")):
            mac = ROOT / f"macos/{stem}.command"
            win = ROOT / f"windows/{stem}.cmd"
            self.assertTrue(mac.is_file() and os.access(mac, os.X_OK), mac)
            self.assertIn(arg, mac.read_text(encoding="utf-8"))
            self.assertTrue(win.is_file(), win)
            raw_win = win.read_bytes()
            self.assertIn(b"\r\n", raw_win)
            self.assertIn(arg, raw_win.decode("utf-8"))

    @unittest.skipUnless(HAS_UNICORN, "unicorn not installed")
    def test_arm64_elf_lifecycle_refusals_and_rollback(self):
        doc = json.loads((DES / "awb_fx2_s3_v1.json").read_text(encoding="utf-8"))
        stock = bytes(_synthetic_cpapp_ram(doc))
        ram = bytearray(stock)

        O15 = HS3 / s3_run.WRITE_STEPS["O15"][0]
        O16 = HS3 / s3_run.WRITE_STEPS["O16"][0]
        O17 = HS3 / s3_run.WRITE_STEPS["O17"][0]

        out, st = _run_check_elf(O15, ram)
        self.assertIn("verdict: READY: all guards and sites stock", out)
        self.assertEqual([flags & 3 for p, flags in st["opens"] if p == "/dev/mem"], [0])
        self.assertTrue(all(p.endswith("readcheck_result.txt") or (flags & 3) == 0 for p, flags in st["opens"]))
        self.assertEqual(bytes(ram), stock)

        out, st = _run_write_elf(O16, ram)
        self.assertIn("DONE: every site holds the target bytes (apply)", out)
        self.assertEqual(len(st["writes"]), 3)

        out, _ = _run_check_elf(O15, ram)
        self.assertIn("verdict: APPLIED: all guards and sites target", out)
        expected_applied = bytearray(stock)
        for s in doc["sites"]:
            a = int(s["ram_address"], 16) - BASE
            expected_applied[a:a + 4] = bytes.fromhex(s["new"])
        self.assertEqual(bytes(ram), bytes(expected_applied))

        out_idem, st_idem = _run_write_elf(O16, ram)
        self.assertEqual(len(st_idem["writes"]), 0)
        self.assertIn("NOTHING TO DO", out_idem)

        out_pb, st_pb = _run_write_elf(O17, ram)
        self.assertIn("DONE: every site holds the target bytes (put back)", out_pb)
        self.assertEqual(len(st_pb["writes"]), 3)
        self.assertEqual(bytes(ram), stock)

        out_pb2, st_pb2 = _run_write_elf(O17, ram)
        self.assertEqual(len(st_pb2["writes"]), 0)
        self.assertIn("NOTHING TO DO", out_pb2)

        for so, base_img in ((O16, stock), (O17, bytes(expected_applied))):
            for g in doc["guards"]:
                ga = int(g["ram_address"], 16) - BASE
                for off in range(g["len"]):
                    bad = bytearray(base_img)
                    bad[ga + off] ^= 0x01
                    snap = bytes(bad)
                    o, s = _run_write_elf(so, bad)
                    self.assertEqual(len(s["writes"]), 0)
                    self.assertEqual(bytes(bad), snap)
                    self.assertIn("nothing is written", o)
            for s_row in doc["sites"]:
                sa = int(s_row["ram_address"], 16) - BASE
                bad = bytearray(base_img)
                bad[sa] ^= 0xFF
                snap = bytes(bad)
                o, s = _run_write_elf(so, bad)
                self.assertEqual(len(s["writes"]), 0)
                self.assertEqual(bytes(bad), snap)
                self.assertIn("nothing is written", o)

        for so, base_img in ((O16, stock), (O17, bytes(expected_applied))):
            for k in (1, 2, 3):
                bad = bytearray(base_img)
                o, _ = _run_write_elf(so, bad, fail_readback_after=k)
                self.assertEqual(bytes(bad), base_img)
                self.assertTrue("put back" in o or "rolled" in o or "did not stick" in o, o)

    @unittest.skipUnless(HAS_UNICORN, "unicorn not installed")
    def test_arm32_thumb2_cpapp_end_to_end(self):
        cp_path = _find_cpapp()
        if cp_path is None:
            self.skipTest("A7S III 5.01 cpapp-b.bin not present (set A7S3_CPAPP_B to enable real-firmware ARM32 emulation)")
        stock = cp_path.read_bytes()
        doc = json.loads((DES / "awb_fx2_s3_v1.json").read_text(encoding="utf-8"))
        self.assertEqual(hashlib.sha256(stock).hexdigest(), doc["artifact_sha256"])

        ram = bytearray(stock)
        O15 = HS3 / s3_run.WRITE_STEPS["O15"][0]
        O16 = HS3 / s3_run.WRITE_STEPS["O16"][0]
        O17 = HS3 / s3_run.WRITE_STEPS["O17"][0]

        out0, _ = _run_check_elf(O15, ram)
        self.assertIn("verdict: READY: all guards and sites stock", out0)
        _run_write_elf(O16, ram)
        out1, _ = _run_check_elf(O15, ram)
        self.assertIn("verdict: APPLIED: all guards and sites target", out1)

        # Stock cpapp-b.bin reads [r6+0x930..0x931] (assumed 0 in stock A7S III -> (256, 256))
        for fp in (0, 1, 2):
            self.assertEqual(_run_thumb_awb(stock, fp, 0, 0), (256, 256))

        # Patched by compiled O16 ELF: Standard untouched (256), Ambience -1 (254), White +88 (432)
        self.assertEqual(_run_thumb_awb(ram, 0, 0, 0), (256, 256))
        self.assertEqual(_run_thumb_awb(ram, 1, 0, 0), (254, 254))
        self.assertEqual(_run_thumb_awb(ram, 2, 0, 0), (432, 432))
        self.assertEqual(_run_thumb_awb(ram, 1, 12, 34), (254, 254))
        self.assertEqual(_run_thumb_awb(ram, 2, 12, 34), (432, 432))

        # Put back by compiled O17 ELF -> exact stock bytes & behavior restored
        _run_write_elf(O17, ram)
        self.assertEqual(bytes(ram), stock)
        self.assertEqual(_run_thumb_awb(ram, 1, 0, 0), (256, 256))
        self.assertEqual(_run_thumb_awb(ram, 2, 0, 0), (256, 256))


if __name__ == "__main__":
    unittest.main()
