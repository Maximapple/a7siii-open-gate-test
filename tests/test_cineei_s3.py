"""Offline tests and AArch64 Unicorn ELF emulation for Cine EI suite (ILCE-7SM3 / A7S III 5.01).

OFFLINE-EMULATED ONLY — NOT YET RUN ON PHYSICAL HARDWARE.

Covers:
  - Pin, SHA-256, LEVELS, DT_NEEDED, case-safe filename checks for o40-42, t40-42, i36-38
  - Header and design JSON parity (cineei2_s3_v1, ceiiso_s3_v1, bkclamp3_s3_v1) + zero-overlap with existing features
  - s3_run / s3_apply / desktop/kit_options.json / launcher wiring + --dry-run / --selftest CLI checks
  - Full AArch64 Unicorn ELF emulation + ARM64 island execution (bk4 cave & bkclamp3 Backup_write funnel)
  - S3 backup_guard.py parser checks
  - Zero-leak scan across all new/modified Cine EI files
"""
import hashlib
import json
import os
import re
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CT6 = ROOT / "windows/tools/camera_tests/CT6_memory_read_check"
DES = ROOT / "windows/tools/modding/designs"
HLP = CT6 / "helper"
HS3 = CT6 / "helper_s3"
CONTRIB = ROOT / "contrib/a7siii/cineei"

sys.path.insert(0, str(CT6))
sys.path.insert(0, str(CONTRIB / "cineei2"))
sys.path.insert(0, str(CONTRIB / "ceiiso"))
sys.path.insert(0, str(CONTRIB / "bkclamp3"))
import s3_apply  # noqa: E402
import ct1_common as c  # noqa: E402
import s3_run  # noqa: E402
import backup_guard  # noqa: E402
import emu_cineei2_s3  # noqa: E402
import emu_ceiiso_s3  # noqa: E402
import emu_bkw3_s3  # noqa: E402

STEPS = ("o40", "o41", "o42", "t40", "t41", "t42", "i36", "i37", "i38")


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
        end = elf.index(b"\0", strtab + v)
        out.append(elf[strtab + v:end].decode("ascii"))
    return out


class CineEiS3Tests(unittest.TestCase):
    def test_pins_levels_dt_needed_and_case_safe(self):
        self.assertEqual(len(set(k.lower() for k in s3_run.PINS)), len(s3_run.PINS))
        self.assertEqual(len(set(s3_run.LEVELS.values())), len(s3_run.LEVELS))
        names_lower = set()
        for k, (fn, sha) in s3_run.PINS.items():
            self.assertNotIn(fn.lower(), names_lower, fn)
            names_lower.add(fn.lower())
        for k in STEPS:
            fn, sha, _ = s3_run.WRITE_STEPS[k]
            p = HS3 / fn
            self.assertTrue(p.is_file(), fn)
            self.assertEqual(c.sha256(p.read_bytes()), sha, k)
            self.assertEqual(_elf_needed(p), [], fn)
        self.assertEqual((s3_run.LEVELS["o40"], s3_run.LEVELS["o41"], s3_run.LEVELS["o42"]), (5140, 5141, 5142))
        self.assertEqual((s3_run.LEVELS["t40"], s3_run.LEVELS["t41"], s3_run.LEVELS["t42"]), (5240, 5241, 5242))
        self.assertEqual((s3_run.LEVELS["i36"], s3_run.LEVELS["i37"], s3_run.LEVELS["i38"]), (5336, 5337, 5338))

    def test_headers_designs_and_cave_separation(self):
        ci_h = (HLP / "expected_ci_cineei2_s3_v1.h").read_text(encoding="ascii")
        ce_h = (HLP / "expected_ce_ceiiso_s3_v1.h").read_text(encoding="ascii")
        pb_h = (HLP / "expected_pb_bkclamp3_s3_v1.h").read_text(encoding="ascii")
        self.assertIn('#define CI_DESIGN "cineei2_s3_v1"', ci_h)
        self.assertIn('#define CE_DESIGN "ceiiso_s3_v1"', ce_h)
        self.assertIn('#define PB_DESIGN "bkclamp3_s3_v1"', pb_h)

        ci_j = json.loads((DES / "cineei2_s3_v1.json").read_text(encoding="utf8"))
        ce_j = json.loads((DES / "ceiiso_s3_v1.json").read_text(encoding="utf8"))
        pb_j = json.loads((DES / "bkclamp3_s3_v1.json").read_text(encoding="utf8"))
        for j in (ci_j, ce_j, pb_j):
            self.assertIn("OFFLINE-EMULATED ONLY", j["status"])

        self.assertEqual(ci_j["ui_count"], 60)
        self.assertEqual(len(ci_j["counters"]), 76)
        self.assertEqual(len(ci_j["preds"]), 6)
        self.assertEqual(len(ci_j["hooks"]), 2)
        self.assertEqual(sum(s["len"] for s in ci_j["cell_spans"]), 113)
        self.assertEqual(ce_j["dst_va"], "0x5ac2cd8")
        self.assertEqual(ce_j["src_va"], "0x5ac2c80")
        self.assertEqual(pb_j["bkids"], ["0x2cf1020", "0x2cf1021"])
        self.assertEqual(pb_j["slots"], ["0x8ea2000", "0x8ea2008"])
        # Non-overlapping .rela.dyn caves (disjoint from each other and from shutterangle3 0x01696000..0x01696c00)
        c1_lo = int(ci_j["cave"]["va"], 16)
        c1_hi = c1_lo + ci_j["cave"]["size"]
        c2_lo, c2_hi = (int(x, 16) for x in pb_j["window"])
        self.assertFalse(c1_lo < c2_hi and c2_lo < c1_hi)
        self.assertGreater(c1_lo, 0x01696C00)
        # Non-overlapping .bss (undo 0x08ea1000 vs bkclamp3 0x08ea2000, above shutterangle3 0x08ea0000)
        u_lo = int(ci_j["undo"]["va"], 16)
        u_hi = u_lo + ci_j["undo"]["size"]
        r_lo, r_hi = (int(x, 16) for x in pb_j["ram"])
        self.assertFalse(u_lo < r_hi and r_lo < u_hi)
        self.assertGreater(u_lo, 0x08EA0100)

    def test_s3_apply_kit_options_launchers_and_dry_run_selftest(self):
        self.assertEqual(s3_apply.STEPS["cineei-check"], ("o40", "t40", "i36"))
        self.assertEqual(s3_apply.STEPS["cineei"], ("o40", "t40", "i36", "o41", "t41", "i37"))
        self.assertEqual(s3_apply.STEPS["cineei-putback"], ("i38", "t42", "o42"))
        self.assertEqual(s3_apply.plan_for(s3_apply.STEPS["cineei"], True), ("o40", "t40", "i36", "o41", "t41", "i37"))
        self.assertEqual(s3_apply.plan_for(s3_apply.STEPS["cineei-putback"], False), ("i38", "t42", "o42"))
        self.assertEqual(s3_apply.plan_for(s3_apply.STEPS["apply"] + s3_apply.STEPS["cineei"], True)[0], "check")

        ko = json.loads((ROOT / "desktop/kit_options.json").read_text(encoding="utf8"))
        action_args = [tuple(a["args"]) for a in ko["actions"]]
        for want in (("cineei-check",), ("cineei",), ("cineei-putback",)):
            self.assertIn(want, action_args)
        self.assertIn("--cineei", ko["extra"])
        self.assertTrue(any(b["args"] == ["--cineei"] for b in ko["boxes"]))

        for nm in ("cineei_check", "cineei_apply", "cineei_putback"):
            mac = ROOT / "macos" / (nm + ".command")
            win = ROOT / "windows" / (nm + ".cmd")
            self.assertTrue(mac.is_file(), mac)
            self.assertTrue(os.access(mac, os.X_OK), mac)
            self.assertTrue(win.is_file(), win)

        for args in (["cineei-check", "--dry-run"], ["cineei", "--selftest"], ["cineei-putback", "--selftest"]):
            r = subprocess.run([sys.executable, "-B", str(CT6 / "s3_apply.py"), *args], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr + r.stdout)

        # Combining --cineei with cineei-check or non-state forms must be refused
        for bad in (["cineei-check", "--cineei"], ["ddxbase", "--cineei"]):
            r = subprocess.run([sys.executable, "-B", str(CT6 / "s3_apply.py"), *bad, "--dry-run"], capture_output=True, text=True)
            self.assertNotEqual(r.returncode, 0)

    def test_unicorn_emulation_all_9_binaries_and_islands(self):
        r_ci = emu_cineei2_s3.run_all(HS3 / "libJit_s3_o40.so", HS3 / "libJit_s3_o41.so", HS3 / "libJit_s3_o42.so", HLP / "expected_ci_cineei2_s3_v1.h")
        self.assertIn("9. Fault-injection rollback", r_ci)
        r_ce = emu_ceiiso_s3.run_all(HS3 / "libJit_s3_t40.so", HS3 / "libJit_s3_t41.so", HS3 / "libJit_s3_t42.so", HLP / "expected_ce_ceiiso_s3_v1.h")
        self.assertIn("9. unseen-write rollback: PASS", r_ce)
        r_bk = emu_bkw3_s3.run_all(HS3 / "libJit_s3_i36.so", HS3 / "libJit_s3_i37.so", HS3 / "libJit_s3_i38.so", HLP / "expected_pb_bkclamp3_s3_v1.h")
        self.assertIn("9. rollback sweep", r_bk)

    def test_backup_guard(self):
        self.assertEqual(backup_guard.parse_log_shooting("0x02cf1020 BKID_APP_SETTING_LOG_SHOOTING  00\n"), 0)
        self.assertEqual(backup_guard.parse_log_shooting("0x02cf1020 BKID_APP_SETTING_LOG_SHOOTING  01\n"), 1)
        self.assertIsNone(backup_guard.parse_log_shooting("0x02cf1018 BKID_APP_SETTING_LOG_SHOOTING  00\n"))
        self.assertIsNone(backup_guard.parse_log_shooting("BKID_APP_SETTING_LOG_SHOOTING  !! error\n"))
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "read.txt"
            p.write_text("0x02cf1020 BKID_APP_SETTING_LOG_SHOOTING  00\n", encoding="utf8")
            self.assertEqual(backup_guard.verdict_for_file(p)[0], backup_guard.EXIT_OK)
            p.write_text("0x02cf1020 BKID_APP_SETTING_LOG_SHOOTING  03\n", encoding="utf8")
            self.assertEqual(backup_guard.verdict_for_file(p)[0], backup_guard.EXIT_NOT_OFF)

    def test_zero_leaks_and_offline_labels(self):
        targets = [
            *CONTRIB.rglob("*.py"),
            *CONTRIB.rglob("*.c"),
            *CONTRIB.rglob("*.md"),
            *CONTRIB.rglob("*.txt"),
            HLP / "expected_ci_cineei2_s3_v1.h",
            HLP / "expected_ce_ceiiso_s3_v1.h",
            HLP / "expected_pb_bkclamp3_s3_v1.h",
            DES / "cineei2_s3_v1.json",
            DES / "ceiiso_s3_v1.json",
            DES / "bkclamp3_s3_v1.json",
            ROOT / "macos/cineei_check.command",
            ROOT / "macos/cineei_apply.command",
            ROOT / "macos/cineei_putback.command",
            ROOT / "windows/cineei_check.cmd",
            ROOT / "windows/cineei_apply.cmd",
            ROOT / "windows/cineei_putback.cmd",
        ]
        bad_serial = "D08D601F" + "53D9"
        bad_users = "/Users" + "/"
        for p in targets:
            txt = p.read_text(encoding="utf8")
            self.assertNotIn(bad_users, txt, p)
            self.assertNotIn(bad_serial, txt, p)
            self.assertNotIn("/private/tmp", txt, p)
            for m in re.finditer(r"/tmp(?![_/]?wbshd|/jbusy|/jiritsu)", txt):
                self.fail("unexpected /tmp path %r in %s" % (m.group(0), p))


if __name__ == "__main__":
    unittest.main()
