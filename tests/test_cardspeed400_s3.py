"""Offline tests and Unicorn emulation for cardspeed400_s3_v1 (A7S III 5.01 tiered V30/V60 cap <= 400 Mbps).

Always runs (no firmware files required):
  - Design JSONs, generated C header, SHA-256 library pins, ELF architecture / zero DT_NEEDED / single R_AARCH64_RELATIVE
  - LEVELS / WRITE_STEPS disjointness, s3_apply plans, s3_run.write_result parsing
  - Launchers (macOS / Windows), desktop/kit_options.json, --selftest and --dry-run
  - Full AArch64 Unicorn ELF emulation (with UC_PROT_READ on .rodata): check, apply, idempotency, putback,
    1,848 single-byte guard refusals, full-bypass cardspeed conflict refusals,
    60 write-failure rollbacks, 10 partial states, environment refusals

Runs additionally when A7S III 5.01 libmpr.so is provided via S3_LIBMPR (or windows/work/extracted/...):
  - End-to-end RateCheck::GetMediaTransferRateInh Unicorn execution across Class 10 / V30 / V60 / V90 / CFexpress
    directly on the libmpr.so pages modified by c37 and restored by c38.
"""
import importlib.util
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

from elftools.elf.elffile import ELFFile

ROOT = Path(__file__).resolve().parents[1]
CT6 = ROOT / "windows/tools/camera_tests/CT6_memory_read_check"
sys.path.insert(0, str(CT6))
import s3_apply  # noqa: E402
import ct1_common as c  # noqa: E402
import s3_run  # noqa: E402

DESIGN = ROOT / "windows/tools/modding/designs/cardspeed400_s3_v1.json"
CONTRIB_DESIGN = ROOT / "contrib/a7siii/cardspeed400/cardspeed400_s3_v1.json"
HEADER = CT6 / "helper/expected_cardspeed400_s3_v1.h"
HAS_UNICORN = importlib.util.find_spec("unicorn") is not None


def _find_libmpr():
    candidates = []
    if os.environ.get("S3_LIBMPR"):
        candidates.append(Path(os.environ["S3_LIBMPR"]))
    candidates.append(ROOT / "windows/work/extracted/a7s3_501/0700_part_image/dev/nflasha15/lib/libmpr.so")
    candidates.append(ROOT / "windows/work/extracted/a7s3_501/0700_part_image/dev/nflasha15_unpacked/lib/libmpr.so")
    for p in candidates:
        if p.is_file():
            return p
    return None


class CardSpeed400S3Tests(unittest.TestCase):
    def test_libraries_are_present_pinned_and_valid_aarch64_elfs(self):
        for step in ("c36", "c37", "c38"):
            name, sha, _ = s3_run.WRITE_STEPS[step]
            so_path = s3_run.S3 / name
            self.assertEqual(c.sha256(so_path.read_bytes()), sha, step)
            elf = ELFFile(so_path.open("rb"))
            self.assertEqual(elf["e_machine"], "EM_AARCH64")
            self.assertEqual(elf["e_type"], "ET_DYN")
            dyn = elf.get_section_by_name(".dynamic")
            needed = [t.needed for t in dyn.iter_tags() if t.entry.d_tag == "DT_NEEDED"]
            self.assertEqual(needed, [], f"{name} must have zero DT_NEEDED")
            rela = elf.get_section_by_name(".rela.dyn")
            relocs = list(rela.iter_relocations())
            self.assertEqual(len(relocs), 1)
            self.assertEqual(relocs[0]["r_info_type"], 1027)

    def test_level_letters_and_numbers_do_not_collide(self):
        levels = s3_run.LEVELS
        write_keys = [k for k in levels if k in s3_run.WRITE_STEPS]
        self.assertEqual(len({levels[k] for k in write_keys}), len(write_keys))
        self.assertEqual(levels["c36"], 3836)
        self.assertEqual(levels["c37"], 3837)
        self.assertEqual(levels["c38"], 3838)
        for step in ("c36", "c37", "c38"):
            self.assertNotIn(levels[step], [levels[k] for k in write_keys if k != step])
        other_letters = {k[0] for k in s3_run.WRITE_STEPS if k not in ("c36", "c37", "c38")}
        self.assertNotIn("c", other_letters)

    def test_design_header_and_disjoint_from_full_bypass(self):
        self.assertEqual(DESIGN.read_text(encoding="utf8"), CONTRIB_DESIGN.read_text(encoding="utf8"))
        d = json.loads(DESIGN.read_text(encoding="utf8"))
        self.assertEqual(d["design"], "cardspeed400_s3_v1")
        self.assertEqual(d["build"], "a7siii_501")
        self.assertTrue(HEADER.is_file())
        hdr = HEADER.read_text(encoding="utf8")
        self.assertIn(d["design"], hdr)
        self.assertIn(d["artifact_sha256"]["libmpr.so"][:16], hdr)

        g = int(d["guard"]["va"], 16)
        stock = bytes.fromhex(d["guard"]["stock"])
        self.assertEqual(len(stock), d["guard"]["len"])
        self.assertEqual(len(d["sites"]), 2)
        for s in d["sites"]:
            va = int(s["va"], 16)
            self.assertTrue(g <= va and va + 4 <= g + len(stock))
            self.assertEqual(stock[va - g:va - g + 4].hex(), s["stock"])
            # Disjoint from full-bypass cardspeed sites (0x105fc8, 0x106068)
            self.assertNotIn(va, (0x105FC8, 0x106068))
        for cs_va in (0x105FC8, 0x106068):
            self.assertTrue(g <= cs_va and cs_va + 4 <= g + len(stock))
            self.assertEqual(stock[cs_va - g:cs_va - g + 4].hex(), "600200b9")

        dguards = [(int(dg["va"], 16), bytes.fromhex(dg["stock"])) for dg in d["data_guards"]]
        self.assertEqual(len(d["data_sites"]), 8)
        for s in d["data_sites"]:
            va = int(s["va"], 16)
            self.assertEqual(s["stock"], "04")
            self.assertEqual(s["new"], "03")
            matched = [dg for dg in dguards if dg[0] <= va < dg[0] + len(dg[1])]
            self.assertEqual(len(matched), 1)
            gva, gbytes = matched[0]
            self.assertEqual(gbytes[va - gva:va - gva + 1].hex(), s["stock"])
        # 500M (0x3108d9) and 600M (0x3108c1) in Normal_AVC_Intra_4K remain untouched at rateClass 4
        g4k_va, g4k_bytes = dguards[0]
        self.assertEqual(g4k_bytes[0x3108C1 - g4k_va], 4)
        self.assertEqual(g4k_bytes[0x3108D9 - g4k_va], 4)

    def test_plan_and_verdict_parsing(self):
        self.assertEqual(s3_apply.STEPS["cardspeed400-check"], ("c36",))
        self.assertEqual(s3_apply.STEPS["cardspeed400"], ("c36", "c37"))
        self.assertEqual(s3_apply.STEPS["cardspeed400-putback"], ("c38",))
        self.assertEqual(s3_apply.plan_for(s3_apply.STEPS["cardspeed400"], True), ("c36", "c37"))
        self.assertEqual(s3_apply.plan_for(s3_apply.STEPS["apply"], True)[0], "check")
        prev = s3_run.WHICH
        try:
            s3_run.WHICH = "c36"
            f = s3_run.write_result(
                b"readcheck 1 level 36\neuid 0\n== level 36 verdict: READY: ok\n== done\n"
            )
            self.assertTrue(f["header_ok"] and f["complete"] and f["s3"]["ok"])
            self.assertEqual(f["s3"]["outcome"], "CHECK READY")
            s3_run.WHICH = "c37"
            u = s3_run.write_result(
                b"readcheck 1 level 37\neuid 0\nUNDO INCOMPLETE: cold boot\n== done\n"
            )
            self.assertEqual(u["s3"]["outcome"], "UNDO INCOMPLETE")
            self.assertFalse(u["s3"]["ok"])
        finally:
            s3_run.WHICH = prev

    def test_launchers_and_desktop_options(self):
        for name in ("cardspeed400_apply", "cardspeed400_putback"):
            self.assertTrue((ROOT / "macos" / (name + ".command")).is_file())
            self.assertTrue((ROOT / "windows" / (name + ".cmd")).is_file())
        d = json.loads((ROOT / "desktop/kit_options.json").read_text(encoding="utf8"))
        args = [tuple(a["args"]) for a in d["actions"]]
        self.assertIn(("cardspeed400",), args)
        self.assertIn(("cardspeed400-putback",), args)

    def test_cli_selftest_and_dry_run(self):
        script = str(CT6 / "s3_apply.py")
        for form in ("cardspeed400-check", "cardspeed400", "cardspeed400-putback"):
            for flag in ("--selftest", "--dry-run"):
                r = subprocess.run(
                    [sys.executable, "-I", "-B", script, form, flag],
                    capture_output=True, text=True, encoding="utf8", errors="replace",
                )
                self.assertEqual(r.returncode, 0, (form, flag, r.stdout[-400:], r.stderr[-400:]))

    @unittest.skipUnless(HAS_UNICORN, "unicorn not installed")
    def test_unicorn_elf_emulation_and_real_firmware(self):
        sys.path.insert(0, str(ROOT / "contrib/a7siii/cardspeed400"))
        import emu_cs400_s3  # noqa: E402

        design = json.loads(DESIGN.read_text(encoding="utf8"))
        libs = {
            36: str(s3_run.S3 / s3_run.WRITE_STEPS["c36"][0]),
            37: str(s3_run.S3 / s3_run.WRITE_STEPS["c37"][0]),
            38: str(s3_run.S3 / s3_run.WRITE_STEPS["c38"][0]),
        }
        mpr_path = _find_libmpr()
        mpr_bytes = mpr_path.read_bytes() if mpr_path else emu_cs400_s3.sparse_libmpr_from_design(design)
        n_checks, fails, _ = emu_cs400_s3.run_elf_suite(design, libs, mpr_bytes)
        self.assertEqual(fails, [], fails)
        self.assertEqual(n_checks, 32)
        if mpr_path:
            emu_cs400_s3.verify_applied_process_in_unicorn(mpr_path, libs)


if __name__ == "__main__":
    unittest.main()
