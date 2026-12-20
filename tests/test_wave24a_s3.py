import hashlib, json, struct, subprocess, sys, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CT6 = ROOT / "windows/tools/camera_tests/CT6_memory_read_check"
sys.path.insert(0, str(CT6))
import s3_run as R
import s3_apply as A


class Wave24AS3Tests(unittest.TestCase):
    def test_libs_pinned_size_arch_dt_needed_and_clean(self):
        entries = [('HL16', 'libJit_s3_histlvl_apply.so', '12162922dca7eeabf95972dce05506cd9051a2d0a3b9900dfa5c1aa4f740fb94', 'histlvl_s3_v1', 0), ('HL17', 'libJit_s3_histlvl_putback.so', '283211a5bed0d5b381baddf62798f20916284db057ab8d9cacf1c6cbf5343ebf', 'histlvl_s3_v1', 0), ('DC16', 'libJit_s3_dcal_apply.so', '7c8f89e9e749b78161e283312e35ca28ab32e4911fe355d021e75e8d815b727a', 'dcal_warm_s3_v1', 1), ('DC17', 'libJit_s3_dcal_putback.so', '1b6f22ff81a5a36573d0d8dd44a8d2aa5b8a5721a812e5839d7a3159c4bcc903', 'dcal_warm_s3_v1', 1), ('DP16', 'libJit_s3_dsqpp_apply.so', 'bab1bb4c8e02d810a691420bbfcf544d986769829ee35b0e79af238c3d0d51e5', 'dsqpp_s3_v1', 1), ('DP17', 'libJit_s3_dsqpp_putback.so', 'ac459144c1f21c5c10c0a783feb2c1474f0a6f95ba68cf8d05a38df34c804fb0', 'dsqpp_s3_v1', 1), ('VN16', 'libJit_s3_vnroff_apply.so', '7f68b8f32ce3c65affac478bb6d2f7c4f3e20a2d98c63d800d9b6dd464e4e88a', 'vnroff_s3_v1', 1), ('VN17', 'libJit_s3_vnroff_putback.so', 'd879f6ed87c1e3e35c531b0c47b2b7a30a8810007e89f5c61c6ba0ccf1a66388', 'vnroff_s3_v1', 1)]
        for step, fn, want_sha, design, want_needed in entries:
            b = (CT6 / "helper_s3" / fn).read_bytes()
            self.assertLessEqual(len(b), 65520)
            self.assertEqual(hashlib.sha256(b).hexdigest(), want_sha)
            self.assertEqual(struct.unpack_from("<H", b, 18)[0], 183)
            e_phoff = struct.unpack_from("<Q", b, 0x20)[0]
            e_phentsize, e_phnum = struct.unpack_from("<HH", b, 0x36)
            needed = 0
            for i in range(e_phnum):
                pt, _, po, _, _, fs, _, _ = struct.unpack_from("<IIQQQQQQ", b, e_phoff + i * e_phentsize)
                if pt == 2:
                    for off in range(po, po + fs, 16):
                        tag, _ = struct.unpack_from("<qQ", b, off)
                        if tag == 0:
                            break
                        if tag == 1:
                            needed += 1
            self.assertEqual(needed, want_needed, fn)
            for tok in (b"/Users/", b".paradev", b"D08D601F53D9"):
                self.assertNotIn(tok, b, fn)
            self.assertEqual(R.PINS[step], (fn, want_sha))
            self.assertIn(step, R.LEVELS)
            self.assertIn(step, R.WRITE_STEPS)
            d = json.loads((ROOT / "windows/tools/modding/designs" / f"{design}.json").read_text())
            self.assertTrue(d["ram_only"])
            self.assertIn("OFFLINE-EMULATED ONLY", d["status"])
        vals = list(R.LEVELS.values())
        self.assertEqual(len(vals), len(set(vals)))
        keys = [k.lower() for k in R.WRITE_STEPS]
        self.assertEqual(len(keys), len(set(keys)))

    def test_cli_opt_in_dry_run(self):
        for cmd, step in (
            ("histogram-level-overlay", "HL16"),
            ("histogram-level-overlay-putback", "HL17"),
            ("lcd-display-cal", "DC16"),
            ("lcd-display-cal-putback", "DC17"),
            ("desqueeze-photo-protect", "DP16"),
            ("desqueeze-photo-protect-putback", "DP17"),
            ("video-nr-off", "VN16"),
            ("video-nr-off-putback", "VN17"),
        ):
            self.assertEqual(A.STEPS[cmd], (step,))
            r = subprocess.run(
                [sys.executable, "-I", "-B", str(CT6 / "s3_apply.py"), cmd, "--dry-run"],
                capture_output=True, text=True, check=True,
            )
            self.assertIn(step, r.stdout)
            self.assertIn("OFFLINE-EMULATED ONLY", r.stdout)


if __name__ == "__main__":
    unittest.main()
