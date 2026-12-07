"""Offline tests & Unicorn emulation for pal25_hevc_422_s3_v1 (A7S III 5.01 PAL 25p HEVC 4:2:2 10-bit).

OFFLINE-EMULATED ONLY — NOT YET RUN ON PHYSICAL HARDWARE.
"""
from __future__ import annotations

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
DESIGN_PATH = DES / "pal25_hevc_422_s3_v1.json"
HEADER_PATH = HLP / "expected_mp_pal25_hevc_422_s3_v1.h"
BUILD_SCRIPT = ROOT / "windows/tools/modding/s3/build_pal25_hevc422_s3.py"

sys.path.insert(0, str(CT6))
import s3_apply  # noqa: E402
import ct1_common as c  # noqa: E402
import s3_run  # noqa: E402

try:
    from elftools.elf.elffile import ELFFile
    from capstone import Cs, CS_ARCH_ARM64, CS_MODE_ARM
    from unicorn import Uc, UC_ARCH_ARM64, UC_HOOK_INTR, UC_MODE_ARM, UC_PROT_EXEC, UC_PROT_READ, UC_PROT_WRITE
    from unicorn import arm64_const as A64

    HAS_EMU = True
except ImportError:
    HAS_EMU = False

EXPECTED_APPFW_SHA256 = "eba89299273542e9de89d64f3bd380114b2b9df67a246a6927cd7a83f2043781"
EXPECTED_HASHES = {
    "l36": ("libJit_s3_palhevc36.so", "71a4b5e5857106b31c0244df58dc7fa9a63f1afafdcba90374a70fcdeac80432"),
    "l37": ("libJit_s3_palhevc37.so", "57b0182f7c58d849604e5eba5f223bd46570b4b9e1a42c41adc661e0fb97a63e"),
    "l38": ("libJit_s3_palhevc38.so", "48c61012e376b2db1570324c9b2c9f46710fa05ace4c648f2332e4c08ff99e07"),
}

CONV_SLICE = (
    0x357FF84,
    0x357FFC8,
    bytes.fromhex(
        "e0008052a00200b908000014a0008052fdffff1760008052fbffff1740008052"
        "f9ffff17bf0200b9f35341a9f55b42a9f76343a9f96b44a9fb7345a9fd7bc9a8c0035fd6"
    ),
)
MPR_SLICE = (
    0x3584630,
    0x35846CC,
    bytes.fromhex(
        "80008052a07304b9802340b9000400511f880071280f0054a1b000b021700391"
        "20486038610000102088208b00001fd6a0018052f4ffff17802740b9e0000034"
        "1f040071e0000054a2b000f0c10f855242201f91e7ffff17a0008052eaffff17"
        "e0008052e8ffff17802740b9e00000341f040071e0000054a2b000f081118552"
        "42201f91dbffff17bf7304b9dfffff1740008052dcffff17802740b9"
    ),
)

AP_BASE = 0x10000000
AP_SPLIT = 0x10001000
AP_END = 0x15030000
ELF_BASE = 0x20000000
STACK_BASE = 0x21000000
STACK_SIZE = 0x20000


def _find_appfw() -> Path | None:
    for var in ("A7S3_APPFW", "S3_APPFW"):
        if os.environ.get(var):
            p = Path(os.environ[var])
            if p.is_file():
                return p
    cand = ROOT / "windows/work/extracted/a7s3_501/0700_part_image/dev/nflasha15/lib/appFw.so"
    return cand if cand.is_file() else None


def _build_sparse_appfw_pages() -> dict[int, bytearray]:
    design = json.loads(DESIGN_PATH.read_text(encoding="utf8"))
    pages: dict[int, bytearray] = {}

    def put_bytes(off: int, data: bytes) -> None:
        for i, b in enumerate(data):
            addr = off + i
            pg = addr & ~0xFFF
            if pg not in pages:
                pages[pg] = bytearray(0x1000)
            pages[pg][addr & 0xFFF] = b

    for g in design["guards"]:
        put_bytes(int(g["va"], 16), bytes.fromhex(g["bytes"]))
    for p in design["patches"]:
        put_bytes(int(p["va"], 16), bytes.fromhex(p["old"]))
    put_bytes(CONV_SLICE[0], CONV_SLICE[2])
    put_bytes(MPR_SLICE[0], MPR_SLICE[2])
    return pages


def _emulate_elf(
    so_path: Path,
    pages: dict[int, bytearray],
    *,
    include_maps: bool = True,
    split_maps: bool = True,
    fail_mprotect_on: int | None = None,
    fail_mprotect_from: int | None = None,
) -> tuple[str, list[tuple[int, int, int]]]:
    mu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    mu.reg_write(A64.UC_ARM64_REG_CPACR_EL1, mu.reg_read(A64.UC_ARM64_REG_CPACR_EL1) | (3 << 20))
    mu.mem_map(ELF_BASE, 0x20000)
    mu.mem_map(STACK_BASE, STACK_SIZE)

    for pg, buf in sorted(pages.items()):
        prot = UC_PROT_READ if pg == 0 else (UC_PROT_READ | UC_PROT_EXEC)
        mu.mem_map(AP_BASE + pg, 0x1000, prot)
        mu.mem_write(AP_BASE + pg, bytes(buf))

    init_arr_sec = None
    with so_path.open("rb") as f:
        elf = ELFFile(f)
        for seg in elf.iter_segments():
            if seg["p_type"] == "PT_LOAD":
                mu.mem_write(ELF_BASE + seg["p_vaddr"], seg.data())
        for sec in elf.iter_sections():
            if sec["sh_type"] == "SHT_RELA":
                for rel in sec.iter_relocations():
                    if rel["r_info_type"] == 1027:
                        mu.mem_write(ELF_BASE + rel["r_offset"], struct.pack("<Q", ELF_BASE + rel["r_addend"]))
        sec = elf.get_section_by_name(".init_array")
        if sec is not None:
            init_arr_sec = (sec["sh_addr"], sec["sh_size"])

    init_arr: list[int] = []
    if init_arr_sec is not None:
        raw_ia = bytes(mu.mem_read(ELF_BASE + init_arr_sec[0], init_arr_sec[1]))
        for off in range(0, len(raw_ia), 8):
            val = struct.unpack_from("<Q", raw_ia, off)[0]
            if val:
                init_arr.append(val)

    if not include_maps:
        maps_bytes = b"7f00000000-7f00010000 r-xp 00000000 00:00 1 /usr/lib/libsencore.so\n"
    elif split_maps:
        maps_bytes = (
            f"{AP_BASE:x}-{AP_SPLIT:x} r--p 00000000 00:00 1 /usr/lib/appFw.so\n"
            f"{AP_SPLIT:x}-{AP_END:x} r-xp 00001000 00:00 1 /usr/lib/appFw.so\n"
        ).encode("ascii")
    else:
        maps_bytes = f"{AP_BASE:x}-{AP_END:x} r-xp 00000000 00:00 1 /usr/lib/appFw.so\n".encode("ascii")

    fds: dict[int, tuple[str, int]] = {}
    next_fd = [10]
    result_buf = bytearray()
    mprotect_calls: list[tuple[int, int, int]] = []

    def read_cstr(addr: int) -> str:
        out = bytearray()
        while True:
            b = bytes(mu.mem_read(addr + len(out), 1))[0]
            if b == 0 or len(out) > 256:
                break
            out.append(b)
        return out.decode("ascii", "replace")

    def on_intr(uc, _intno, _ud):
        nr = uc.reg_read(A64.UC_ARM64_REG_X8)
        x0 = uc.reg_read(A64.UC_ARM64_REG_X0)
        x1 = uc.reg_read(A64.UC_ARM64_REG_X1)
        x2 = uc.reg_read(A64.UC_ARM64_REG_X2)

        if nr == 56:  # openat
            path = read_cstr(x1)
            fd = next_fd[0]
            next_fd[0] += 1
            if path.endswith("/proc/self/maps"):
                fds[fd] = ("maps", 0)
            elif path.endswith("/readcheck_result.txt"):
                fds[fd] = ("out", 0)
            else:
                fd = -2
            uc.reg_write(A64.UC_ARM64_REG_X0, fd & 0xFFFFFFFFFFFFFFFF)
        elif nr == 63:  # read
            kind, pos = fds.get(x0, ("none", 0))
            if kind == "maps":
                chunk = maps_bytes[pos : pos + x2]
                uc.mem_write(x1, chunk)
                fds[x0] = ("maps", pos + len(chunk))
                uc.reg_write(A64.UC_ARM64_REG_X0, len(chunk))
            else:
                uc.reg_write(A64.UC_ARM64_REG_X0, 0)
        elif nr == 64:  # write
            kind, _ = fds.get(x0, ("none", 0))
            if kind == "out":
                result_buf.extend(bytes(uc.mem_read(x1, x2)))
            uc.reg_write(A64.UC_ARM64_REG_X0, x2)
        elif nr == 57:  # close
            fds.pop(x0, None)
            uc.reg_write(A64.UC_ARM64_REG_X0, 0)
        elif nr == 175:  # geteuid
            uc.reg_write(A64.UC_ARM64_REG_X0, 0)
        elif nr == 226:  # mprotect
            mprotect_calls.append((x0 - AP_BASE, x1, x2))
            idx = len(mprotect_calls)
            if (fail_mprotect_on is not None and idx == fail_mprotect_on) or (
                fail_mprotect_from is not None and idx >= fail_mprotect_from
            ):
                uc.reg_write(A64.UC_ARM64_REG_X0, (-13) & 0xFFFFFFFFFFFFFFFF)
            else:
                uc_prot = 0
                if x2 & 1:
                    uc_prot |= UC_PROT_READ
                if x2 & 2:
                    uc_prot |= UC_PROT_WRITE
                if x2 & 4:
                    uc_prot |= UC_PROT_EXEC
                uc.mem_protect(x0, x1, uc_prot)
                uc.reg_write(A64.UC_ARM64_REG_X0, 0)
        else:
            uc.reg_write(A64.UC_ARM64_REG_X0, (-38) & 0xFFFFFFFFFFFFFFFF)

    mu.hook_add(UC_HOOK_INTR, on_intr)
    mu.reg_write(A64.UC_ARM64_REG_SP, STACK_BASE + STACK_SIZE - 0x1000)
    sentinel = ELF_BASE + 0x1F000
    mu.mem_write(sentinel, b"\xd5\x03\x20\x1f")
    for fn in init_arr:
        mu.reg_write(A64.UC_ARM64_REG_X0, 0)
        mu.reg_write(A64.UC_ARM64_REG_X30, sentinel)
        mu.emu_start(fn, sentinel, count=500000)

    for pg, buf in pages.items():
        buf[:] = bytes(mu.mem_read(AP_BASE + pg, 0x1000))

    return result_buf.decode("utf8", "replace"), mprotect_calls


def _exec_conv(pages: dict[int, bytearray], entry_off: int) -> int:
    mu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    pg = CONV_SLICE[0] & ~0xFFF
    mu.mem_map(AP_BASE + pg, 0x1000)
    mu.mem_write(AP_BASE + pg, bytes(pages[pg]))
    mu.mem_map(0x30000000, 0x4000)
    sp = 0x30002000
    x21 = 0x30000100
    ret_addr = 0x30003000
    mu.mem_write(x21, struct.pack("<I", 0xCAFEBABE))
    mu.mem_write(sp + 8, struct.pack("<Q", ret_addr))
    mu.mem_write(ret_addr, b"\xd5\x03\x20\x1f")
    mu.reg_write(A64.UC_ARM64_REG_SP, sp)
    mu.reg_write(A64.UC_ARM64_REG_X21, x21)
    mu.emu_start(AP_BASE + entry_off, ret_addr, count=200)
    return struct.unpack("<I", mu.mem_read(x21, 4))[0]


def _exec_mpr(pages: dict[int, bytearray], entry_off: int, chroma: int) -> int:
    mu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    pg = MPR_SLICE[0] & ~0xFFF
    mu.mem_map(AP_BASE + pg, 0x1000)
    mu.mem_write(AP_BASE + pg, bytes(pages[pg]))
    mu.mem_map(0x30000000, 0x4000)
    x28 = 0x30000100
    x29 = 0x30001000
    mu.mem_write(x28 + 0x24, struct.pack("<I", chroma))
    mu.mem_write(x29 + 0x470, struct.pack("<I", 0xDEADBEEF))
    mu.reg_write(A64.UC_ARM64_REG_X28, x28)
    mu.reg_write(A64.UC_ARM64_REG_X29, x29)
    mu.emu_start(AP_BASE + entry_off, AP_BASE + 0x3584638, count=200)
    return struct.unpack("<I", mu.mem_read(x29 + 0x470, 4))[0]


class Pal25Hevc422S3Tests(unittest.TestCase):
    def tearDown(self):
        s3_run.use("check")

    def test_pins_levels_and_elf_audit(self):
        for step, (fname, sha) in EXPECTED_HASHES.items():
            self.assertIn(step, s3_run.WRITE_STEPS)
            self.assertEqual(s3_run.WRITE_STEPS[step][:2], (fname, sha))
            self.assertEqual(s3_run.PINS[step], (fname, sha))
            p = HS3 / fname
            self.assertTrue(p.is_file(), f"Missing {p}")
            data = p.read_bytes()
            self.assertLess(len(data), 65520)
            self.assertEqual(c.sha256(data), sha)
            self.assertIn(step, s3_run.LEVELS)
            if HAS_EMU:
                md = Cs(CS_ARCH_ARM64, CS_MODE_ARM)
                with p.open("rb") as f:
                    elf = ELFFile(f)
                    needed = [
                        t.needed
                        for s in elf.iter_sections()
                        if s["sh_type"] == "SHT_DYNAMIC"
                        for t in s.iter_tags()
                        if t.entry.d_tag == "DT_NEEDED"
                    ]
                    relocs = [
                        rel["r_info_type"]
                        for s in elf.iter_sections()
                        if s["sh_type"] == "SHT_RELA"
                        for rel in s.iter_relocations()
                    ]
                    text = elf.get_section_by_name(".text")
                    insns = list(md.disasm(text.data(), text["sh_addr"]))
                self.assertEqual(needed, [])
                self.assertEqual(set(relocs), {1027})
                if step == "l36":
                    self.assertFalse(any(i.mnemonic in ("dc", "ic") for i in insns))
                else:
                    self.assertTrue(any(i.mnemonic == "dc" for i in insns))
                    self.assertTrue(any(i.mnemonic == "ic" for i in insns))

        self.assertEqual(len(s3_run.LEVELS), len(set(s3_run.LEVELS.values())))
        step_keys_lower = [k.lower() for k in s3_run.WRITE_STEPS]
        self.assertEqual(len(step_keys_lower), len(set(step_keys_lower)))

    def test_design_header_and_no_overlap(self):
        self.assertTrue(BUILD_SCRIPT.is_file())
        design = json.loads(DESIGN_PATH.read_text(encoding="utf8"))
        self.assertEqual(design["design"], "pal25_hevc_422_s3_v1")
        self.assertFalse(design["persistent_writes"])
        self.assertEqual(design["artifact_sha256"]["appFw.so"], EXPECTED_APPFW_SHA256)
        self.assertEqual(len(design["patches"]), 2)
        self.assertEqual(len(design["guards"]), 5)

        hdr = HEADER_PATH.read_text(encoding="utf8")
        self.assertIn('#define MP_DESIGN "pal25_hevc_422_s3_v1"', hdr)

        our_spans = [
            (int(g["va"], 16), g["length"]) for g in design["guards"]
        ] + [
            (int(p["va"], 16), p["length"]) for p in design["patches"]
        ]
        for g in design["guards"]:
            off = int(g["va"], 16)
            self.assertEqual(off % 16, 0)
            self.assertLessEqual(g["length"], 16)
            for p in design["patches"]:
                poff = int(p["va"], 16)
                self.assertFalse(off < poff + p["length"] and poff < off + g["length"])

        for jf in sorted(DES.glob("*.json")):
            if jf == DESIGN_PATH:
                continue
            other = json.loads(jf.read_text(encoding="utf8"))
            for key in ("patches", "sites", "guards"):
                for item in other.get(key, []):
                    if item.get("binary") == "appFw.so" or other.get("target_library") == "appFw.so":
                        o_off = int(item.get("va") or item.get("file_off") or item.get("off"), 16)
                        o_len = int(item.get("length") or (len(item["old"]) // 2))
                        self.assertFalse(any(o_off < s + n and s < o_off + o_len for s, n in our_spans))

    def test_launchers_kit_options_and_apply_cli(self):
        for rel in (
            "macos/pal25_hevc422_check.command",
            "macos/pal25_hevc422_apply.command",
            "macos/pal25_hevc422_putback.command",
            "windows/pal25_hevc422_check.cmd",
            "windows/pal25_hevc422_apply.cmd",
            "windows/pal25_hevc422_putback.cmd",
        ):
            p = ROOT / rel
            self.assertTrue(p.is_file(), rel)
            if rel.endswith(".command"):
                self.assertTrue(os.access(p, os.X_OK), rel)

        ko = json.loads((ROOT / "desktop/kit_options.json").read_text(encoding="utf8"))
        action_args = [a["args"] for a in ko["actions"]]
        self.assertIn(["pal25-hevc422-check"], action_args)
        self.assertIn(["pal25-hevc422"], action_args)
        self.assertIn(["pal25-hevc422-putback"], action_args)
        self.assertIn(["--pal25-hevc422"], [b["args"] for b in ko["boxes"]])
        self.assertIn("--pal25-hevc422", ko["extra"])

        self.assertEqual(s3_apply.plan_for(s3_apply.STEPS["pal25-hevc422"], True), ("l36", "l37"))
        self.assertEqual(s3_apply.plan_for(s3_apply.STEPS["pal25-hevc422-check"], False), ("l36",))
        self.assertEqual(s3_apply.plan_for(s3_apply.STEPS["pal25-hevc422-putback"], False), ("l38",))

        for args in (
            ["pal25-hevc422-check", "--dry-run"],
            ["pal25-hevc422", "--dry-run"],
            ["pal25-hevc422-putback", "--dry-run"],
            ["pal25-hevc422", "--selftest"],
            ["apply", "--pal25-hevc422", "--dry-run"],
            ["putback", "--pal25-hevc422", "--dry-run"],
            ["apply", "--pal25-hevc422", "--selftest"],
        ):
            res = subprocess.run([sys.executable, str(CT6 / "s3_apply.py"), *args], capture_output=True, text=True)
            self.assertEqual(res.returncode, 0, f"{args}: {res.stdout}\n{res.stderr}")

        for bad in (
            ["pal25-hevc422-check", "--nr-off", "--dry-run"],
            ["pal25-hevc422", "--pal25-hevc422", "--dry-run"],
            ["nr-off", "--pal25-hevc422", "--dry-run"],
        ):
            res = subprocess.run([sys.executable, str(CT6 / "s3_apply.py"), *bad], capture_output=True, text=True)
            self.assertNotEqual(res.returncode, 0, bad)

    @unittest.skipUnless(HAS_EMU, "unicorn/capstone/pyelftools not installed")
    def test_unicorn_elf_lifecycle_refusals_and_rollback(self):
        l36 = HS3 / "libJit_s3_palhevc36.so"
        l37 = HS3 / "libJit_s3_palhevc37.so"
        l38 = HS3 / "libJit_s3_palhevc38.so"

        pages = _build_sparse_appfw_pages()
        snap_stock = {pg: bytes(buf) for pg, buf in pages.items()}

        out, mp = _emulate_elf(l36, pages)
        self.assertEqual(mp, [])
        s3_run.use("l36")
        self.assertEqual(s3_run.check_result(out.encode("utf8"))["s3"]["outcome"], "CHECK READY")

        out, mp = _emulate_elf(l37, pages)
        self.assertEqual(len(mp), 4)
        s3_run.use("l37")
        self.assertEqual(s3_run.check_result(out.encode("utf8"))["s3"]["outcome"], "DONE")
        snap_applied = {pg: bytes(buf) for pg, buf in pages.items()}

        out, mp = _emulate_elf(l36, pages)
        self.assertEqual(mp, [])
        s3_run.use("l36")
        self.assertEqual(s3_run.check_result(out.encode("utf8"))["s3"]["outcome"], "CHECK APPLIED")

        out, mp = _emulate_elf(l37, pages)
        self.assertEqual(mp, [])
        s3_run.use("l37")
        self.assertEqual(s3_run.check_result(out.encode("utf8"))["s3"]["outcome"], "NOTHING TO DO")

        out, mp = _emulate_elf(l38, pages)
        self.assertEqual(len(mp), 4)
        s3_run.use("l38")
        self.assertEqual(s3_run.check_result(out.encode("utf8"))["s3"]["outcome"], "DONE")
        self.assertEqual({pg: bytes(buf) for pg, buf in pages.items()}, snap_stock)

        out, mp = _emulate_elf(l38, pages)
        self.assertEqual(mp, [])
        self.assertEqual(s3_run.check_result(out.encode("utf8"))["s3"]["outcome"], "NOTHING TO DO")

        for step, elf_p, want in (("l36", l36, "CHECK NOT READY"), ("l37", l37, "NOTHING WRITTEN"), ("l38", l38, "NOTHING WRITTEN")):
            out, mp = _emulate_elf(elf_p, pages, include_maps=False)
            self.assertEqual(mp, [])
            s3_run.use(step)
            self.assertEqual(s3_run.check_result(out.encode("utf8"))["s3"]["outcome"], want)

        design = json.loads(DESIGN_PATH.read_text(encoding="utf8"))
        for g in design["guards"]:
            dirty = {pg: bytearray(buf) for pg, buf in snap_stock.items()}
            off = int(g["va"], 16)
            dirty[off & ~0xFFF][off & 0xFFF] ^= 0x01
            out36, ml36 = _emulate_elf(l36, dirty)
            out37, ml37 = _emulate_elf(l37, dirty)
            self.assertEqual(ml36, [])
            self.assertEqual(ml37, [])
            s3_run.use("l36")
            self.assertEqual(s3_run.check_result(out36.encode("utf8"))["s3"]["outcome"], "CHECK NOT READY")
            s3_run.use("l37")
            self.assertEqual(s3_run.check_result(out37.encode("utf8"))["s3"]["outcome"], "NOTHING WRITTEN")

        partial = {pg: bytearray(buf) for pg, buf in snap_stock.items()}
        partial[0x357FFA0 & ~0xFFF][0x357FFA0 & 0xFFF : (0x357FFA0 & 0xFFF) + 4] = bytes.fromhex("e0008052")
        out36, _ = _emulate_elf(l36, partial)
        s3_run.use("l36")
        self.assertEqual(s3_run.check_result(out36.encode("utf8"))["s3"]["outcome"], "CHECK PARTLY APPLIED")

        rb_pages = {pg: bytearray(buf) for pg, buf in snap_stock.items()}
        out37_rb, _ = _emulate_elf(l37, rb_pages, fail_mprotect_on=3)
        s3_run.use("l37")
        self.assertEqual(s3_run.check_result(out37_rb.encode("utf8"))["s3"]["outcome"], "NOT DONE (everything put back)")
        self.assertEqual({pg: bytes(buf) for pg, buf in rb_pages.items()}, snap_stock)

        rb_pages2 = {pg: bytearray(buf) for pg, buf in snap_applied.items()}
        out38_rb, _ = _emulate_elf(l38, rb_pages2, fail_mprotect_on=3)
        s3_run.use("l38")
        self.assertEqual(s3_run.check_result(out38_rb.encode("utf8"))["s3"]["outcome"], "NOT DONE (everything put back)")
        self.assertEqual({pg: bytes(buf) for pg, buf in rb_pages2.items()}, snap_applied)

        rb_pages3 = {pg: bytearray(buf) for pg, buf in snap_stock.items()}
        out_inc, _ = _emulate_elf(l37, rb_pages3, fail_mprotect_from=3)
        self.assertEqual(s3_run.check_result(out_inc.encode("utf8"))["s3"]["outcome"], "UNDO INCOMPLETE")

    @unittest.skipUnless(HAS_EMU, "unicorn/capstone/pyelftools not installed")
    def test_unicorn_firmware_execution_stock_vs_applied(self):
        pages = _build_sparse_appfw_pages()
        self.assertEqual(_exec_conv(pages, 0x357FFA0), 2)
        self.assertEqual(_exec_conv(pages, 0x357FF90), 5)
        self.assertEqual(_exec_conv(pages, 0x357FF98), 3)
        self.assertEqual(_exec_conv(pages, 0x357FFA8), 0)
        self.assertEqual(_exec_mpr(pages, 0x3584698, chroma=1), 2)
        self.assertEqual(_exec_mpr(pages, 0x3584698, chroma=0), 0)
        self.assertEqual(_exec_mpr(pages, 0x3584668, chroma=1), 7)
        self.assertEqual(_exec_mpr(pages, 0x3584668, chroma=0), 5)

        _emulate_elf(HS3 / "libJit_s3_palhevc37.so", pages)
        self.assertEqual(_exec_conv(pages, 0x357FFA0), 7)
        self.assertEqual(_exec_conv(pages, 0x357FF90), 5)
        self.assertEqual(_exec_conv(pages, 0x357FF98), 3)
        self.assertEqual(_exec_conv(pages, 0x357FFA8), 0)
        self.assertEqual(_exec_mpr(pages, 0x3584698, chroma=1), 7)
        self.assertEqual(_exec_mpr(pages, 0x3584698, chroma=0), 0)
        self.assertEqual(_exec_mpr(pages, 0x3584668, chroma=1), 7)
        self.assertEqual(_exec_mpr(pages, 0x3584668, chroma=0), 5)

        _emulate_elf(HS3 / "libJit_s3_palhevc38.so", pages)
        self.assertEqual(_exec_conv(pages, 0x357FFA0), 2)
        self.assertEqual(_exec_mpr(pages, 0x3584698, chroma=1), 2)

    @unittest.skipUnless(HAS_EMU, "unicorn/capstone/pyelftools not installed")
    def test_real_appfw_file_end_to_end_if_present(self):
        appfw = _find_appfw()
        if appfw is None:
            self.skipTest("S3_APPFW not provided")
        raw = appfw.read_bytes()
        self.assertEqual(hashlib.sha256(raw).hexdigest(), EXPECTED_APPFW_SHA256)

        needed_pages = {0, 0x357F000, 0x3584000}
        pages = {pg: bytearray(raw[pg : pg + 0x1000]) for pg in needed_pages}
        self.assertEqual(_exec_conv(pages, 0x357FFA0), 2)
        self.assertEqual(_exec_mpr(pages, 0x3584698, chroma=1), 2)

        out36, _ = _emulate_elf(HS3 / "libJit_s3_palhevc36.so", pages)
        s3_run.use("l36")
        self.assertEqual(s3_run.check_result(out36.encode("utf8"))["s3"]["outcome"], "CHECK READY")

        out37, _ = _emulate_elf(HS3 / "libJit_s3_palhevc37.so", pages)
        s3_run.use("l37")
        self.assertEqual(s3_run.check_result(out37.encode("utf8"))["s3"]["outcome"], "DONE")
        self.assertEqual(_exec_conv(pages, 0x357FFA0), 7)
        self.assertEqual(_exec_mpr(pages, 0x3584698, chroma=1), 7)
        self.assertEqual(_exec_mpr(pages, 0x3584698, chroma=0), 0)

        out38, _ = _emulate_elf(HS3 / "libJit_s3_palhevc38.so", pages)
        s3_run.use("l38")
        self.assertEqual(s3_run.check_result(out38.encode("utf8"))["s3"]["outcome"], "DONE")
        for pg in needed_pages:
            self.assertEqual(bytes(pages[pg]), raw[pg : pg + 0x1000])


if __name__ == "__main__":
    unittest.main()
