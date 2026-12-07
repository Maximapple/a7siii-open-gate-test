import hashlib
import json
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CT6 = ROOT / "windows/tools/camera_tests/CT6_memory_read_check"
HELPER_S3 = CT6 / "helper_s3"
HELPER = CT6 / "helper"
DESIGNS = ROOT / "windows/tools/modding/designs"

sys.path.insert(0, str(CT6))
sys.path.insert(0, str(HELPER_S3))
import s3_apply  # noqa: E402
import s3_run  # noqa: E402

try:
    import unicorn  # noqa: F401
    import emu_s3_playback  # noqa: E402

    HAS_UNICORN = True
except ImportError:
    HAS_UNICORN = False


class S3PlaybackAspectTests(unittest.TestCase):
    def test_avdec32_s3_v2_design_layout_and_no_overlap(self):
        d = json.loads((DESIGNS / "avdec32_s3_v2.json").read_text(encoding="utf8"))
        self.assertEqual(d["design"], "avdec32_s3_v2")
        self.assertEqual(d["build"], "a7s3_501")
        self.assertEqual(d["artifact_sha256"], "27b7ab03f0b7a3ad93329e19a9d6c873cc3b22253edc7b18b2821dca3675666b")
        self.assertEqual(
            d["code_pages"],
            ["0x1c4000", "0x214000", "0x231000", "0x232000", "0x235000", "0x237000", "0x239000"],
        )
        self.assertEqual(len(d["code_sites"]), 10)
        self.assertEqual(len(d["data_sites"]), 0)
        self.assertEqual(len(d["data_guards"]), 5)
        self.assertEqual(
            [(s["file_off"], s["old"], s["new"]) for s in d["code_sites"][-3:]],
            [
                ("0x239908", "081c8252", "08408152"),
                ("0x239918", "e90f1732", "09e08152"),
                ("0x239924", "e9031f32", "29008052"),
            ],
        )

        # Must not overlap any other design's av-cam.bin patches or code pages
        ad_pages = {int(p, 16) for p in d["code_pages"]} | {int(d["data_page"], 16)}
        ad_spans = [(int(s["file_off"], 16), 4) for s in d["code_sites"]] + [
            (int(g["file_off"], 16), len(bytes.fromhex(g["bytes"]))) for g in d["data_guards"]
        ]
        for path in sorted(DESIGNS.glob("*.json")):
            if path.name == "avdec32_s3_v2.json":
                continue
            other = json.loads(path.read_text(encoding="utf8"))
            for p in other.get("patches", []):
                if p.get("binary") == "av-cam.bin":
                    off = int(p["file_off"], 16)
                    ln = len(p["old"]) // 2
                    self.assertNotIn(off & ~0xFFF, ad_pages, f"{path.name} shares av-cam.bin page {off & ~0xFFF:#x}")
                    self.assertFalse(
                        any(off < s + m and s < off + ln for s, m in ad_spans),
                        f"{path.name} overlaps avdec32_s3_v2 at {off:#x}",
                    )

    def test_p29_p30_pins_and_levels(self):
        for step in ("a29", "a30"):
            self.assertIn(step, s3_run.WRITE_STEPS)
            name, pin_sha = s3_run.PINS[step]
            actual = hashlib.sha256((HELPER_S3 / name).read_bytes()).hexdigest()
            self.assertEqual(actual, pin_sha, f"{name} SHA-256 mismatch")
        # Ensure LEVELS has no numeric collisions and step letters do not collide case-insensitively
        self.assertEqual(len(s3_run.LEVELS), len(set(s3_run.LEVELS.values())))
        step_keys_lower = [k.lower() for k in s3_run.WRITE_STEPS]
        self.assertEqual(len(step_keys_lower), len(set(step_keys_lower)))
        # All other pinned write libraries must match disk too
        for step, (name, pin_sha, _) in s3_run.WRITE_STEPS.items():
            actual = hashlib.sha256((HELPER_S3 / name).read_bytes()).hexdigest()
            self.assertEqual(actual, pin_sha, f"step {step} ({name}) SHA-256 mismatch")

    def test_header_has_7_pages_and_10_sites(self):
        hdr_path = HELPER / "expected_ad_avdec32_s3_v2.h"
        hdr = hdr_path.read_text(encoding="utf8")
        self.assertIn('#define AD_DESIGN "avdec32_s3_v2"', hdr)
        self.assertIn("#define AD_NPAGES 7U", hdr)
        for row in (
            "{ 0x1c4000, 0, 1 }",
            "{ 0x214000, 1, 1 }",
            "{ 0x231000, 2, 2 }",
            "{ 0x232000, 4, 1 }",
            "{ 0x235000, 5, 1 }",
            "{ 0x237000, 6, 1 }",
            "{ 0x239000, 7, 3 }",
        ):
            self.assertIn(row, hdr)

    def test_s3_apply_forms_flags_launchers_and_desktop_options(self):
        self.assertEqual(s3_apply.STEPS["playback"], ("a29",))
        self.assertEqual(s3_apply.STEPS["playback-putback"], ("a30",))
        self.assertEqual(s3_apply.plan_for(s3_apply.STEPS["playback"], True), ("check", "a29"))
        self.assertEqual(s3_apply.plan_for(s3_apply.STEPS["playback-putback"], False), ("a30",))

        for rel in (
            "macos/playback_32_apply.command",
            "macos/playback_32_putback.command",
            "windows/playback_32_apply.cmd",
            "windows/playback_32_putback.cmd",
        ):
            self.assertTrue((ROOT / rel).is_file(), f"missing launcher {rel}")

        opts = json.loads((ROOT / "desktop/kit_options.json").read_text(encoding="utf8"))
        action_args = [tuple(a["args"]) for a in opts["actions"]]
        self.assertIn(("playback",), action_args)
        self.assertIn(("playback-putback",), action_args)
        box_args = [tuple(b["args"]) for b in opts["boxes"]]
        self.assertIn(("--playback",), box_args)
        self.assertIn("--playback", opts["extra"])

        for cli_args in (
            ["playback", "--selftest"],
            ["playback-putback", "--selftest"],
            ["apply", "--playback", "--selftest"],
            ["putback", "--playback", "--selftest"],
        ):
            proc = subprocess.run(
                [sys.executable, "-I", "-B", str(CT6 / "s3_apply.py"), *cli_args],
                capture_output=True,
                text=True,
                encoding="utf8",
                errors="replace",
            )
            self.assertEqual(proc.returncode, 0, f"s3_apply {' '.join(cli_args)} failed:\n{proc.stdout}\n{proc.stderr}")

    @unittest.skipUnless(HAS_UNICORN, "unicorn not installed")
    def test_unicorn_p29_p30_elf_and_decoder_pages(self):
        failures = []

        def ok(cond, msg):
            if not cond:
                failures.append(msg)

        emu_s3_playback.cases(ok)
        self.assertEqual(failures, [], "Unicorn failures:\n" + "\n".join(failures))

        # Verify real ELF result text parses cleanly through s3_run.write_result
        d = emu_s3_playback.design()
        av = bytes(emu_s3_playback.build_synthetic_avcam(d, HELPER / "expected_ad_avdec32_s3_v2.h"))
        lib29 = (HELPER_S3 / "libJit_s3_avdec29.so").read_bytes()
        lib30 = (HELPER_S3 / "libJit_s3_avdec30.so").read_bytes()

        r29 = emu_s3_playback.MultiPagePRun(lib29, av, ctr=emu_s3_playback.VIPT).go()
        s3_run.WHICH = "a29"
        res29 = s3_run.write_result(bytes(r29.writes[emu_s3_playback.RESULT_PATH]))
        self.assertTrue(res29["header_ok"])
        self.assertTrue(res29["complete"])
        self.assertEqual(res29["problems"], 0)
        self.assertEqual(res29["s3"]["outcome"], "DONE")
        self.assertTrue(res29["s3"]["ok"])

        r30 = emu_s3_playback.MultiPagePRun(lib30, bytes(r29.av), ctr=emu_s3_playback.VIPT).go()
        s3_run.WHICH = "a30"
        res30 = s3_run.write_result(bytes(r30.writes[emu_s3_playback.RESULT_PATH]))
        self.assertTrue(res30["header_ok"])
        self.assertTrue(res30["complete"])
        self.assertEqual(res30["problems"], 0)
        self.assertEqual(res30["s3"]["outcome"], "DONE")
        self.assertTrue(res30["s3"]["ok"])


if __name__ == "__main__":
    unittest.main()
