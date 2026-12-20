import hashlib, json, struct, unittest
from pathlib import Path
import sys
ROOT = Path(__file__).resolve().parents[1]
CT6 = ROOT / 'windows/tools/camera_tests/CT6_memory_read_check'
sys.path.insert(0, str(CT6))
import s3_run as R
import s3_apply as A

class LutCustomKeysTests(unittest.TestCase):
    def test_libs_pinned_size_arch_dt_needed_and_clean(self):
        entries = [('q16', 'libJit_s3_lutck_apply.so', '6e65b3fd7e06a35a5609c0d334e2e79ea6eb266d1fe68450360097794f2a591a', 'lutck_s3_v1'), ('q17', 'libJit_s3_lutck_putback.so', 'f5e190729c71fb006c35366a6be41a75a32a0df1a05b3b30fe53c14421f13ef3', 'lutck_s3_v1')]
        for step_key, fn, want_sha, design in entries:
            p = CT6 / 'helper_s3' / fn
            self.assertTrue(p.is_file(), str(p))
            b = p.read_bytes()
            self.assertLessEqual(len(b), 65520)
            self.assertEqual(hashlib.sha256(b).hexdigest(), want_sha)
            self.assertEqual(struct.unpack_from('<H', b, 18)[0], 183)
            e_phoff = struct.unpack_from('<Q', b, 0x20)[0]
            e_phentsize, e_phnum = struct.unpack_from('<HH', b, 0x36)
            needed = 0
            for i in range(e_phnum):
                pt, _, po, _, _, fs, _, _ = struct.unpack_from('<IIQQQQQQ', b, e_phoff + i * e_phentsize)
                if pt == 2:
                    for off in range(po, po + fs, 16):
                        tag, _ = struct.unpack_from('<qQ', b, off)
                        if tag == 0: break
                        if tag == 1: needed += 1
            self.assertEqual(needed, 0)
            for tok in (b'/Users/', b'.paradev', b'D08D601F53D9'):
                self.assertNotIn(tok, b)
            self.assertIn(step_key, R.WRITE_STEPS)
            self.assertEqual(R.PINS[step_key], (fn, want_sha))
            self.assertIn(step_key, R.LEVELS)
            d = json.loads((ROOT / 'windows/tools/modding/designs' / f'{design}.json').read_text())
            self.assertTrue(d['ram_only'])
            self.assertTrue(d['still_flags_zero'])
            self.assertIn('OFFLINE-EMULATED ONLY', d['status'])

    def test_cli_steps_registered(self):
        for cli, want_steps in [('lut-custom-keys', ['q16']), ('lut-custom-keys-putback', ['q17'])]:
            self.assertIn(cli, A.STEPS)
            self.assertEqual(A.STEPS[cli], tuple(want_steps))

    def test_no_level_collisions(self):
        vals = list(R.LEVELS.values())
        self.assertEqual(len(vals), len(set(vals)), 'duplicate level number in LEVELS')

if __name__ == '__main__':
    unittest.main()
