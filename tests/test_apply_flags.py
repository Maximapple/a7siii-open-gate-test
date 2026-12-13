import io
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "windows/tools/camera_tests/CT6_memory_read_check"))
import s3_apply  # noqa: E402


class S3ApplyFlagsTests(unittest.TestCase):
    def test_firmware_shown_flag_and_interactive(self):
        buf = io.StringIO()
        with mock.patch("builtins.input", side_effect=AssertionError("unexpected input")), redirect_stdout(buf):
            self.assertEqual(s3_apply.firmware_shown(s3_apply.FIRMWARE), s3_apply.FIRMWARE)
        self.assertIn("--firmware", buf.getvalue())

        with mock.patch("builtins.input", side_effect=AssertionError("unexpected input")), redirect_stdout(io.StringIO()):
            with self.assertRaises(SystemExit) as cm:
                s3_apply.firmware_shown("9.99")
        self.assertIn("Nothing was sent", str(cm.exception))

        with mock.patch("builtins.input", return_value=f" {s3_apply.FIRMWARE} "):
            self.assertEqual(s3_apply.firmware_shown(None), s3_apply.FIRMWARE)

    def test_confirmed_flag_and_interactive(self):
        with mock.patch("builtins.input", side_effect=AssertionError("unexpected input")), redirect_stdout(io.StringIO()):
            self.assertTrue(s3_apply.confirmed(True))
        with mock.patch("builtins.input", return_value="YES"):
            self.assertTrue(s3_apply.confirmed(False))
        with mock.patch("builtins.input", return_value="no"):
            self.assertFalse(s3_apply.confirmed(False))

    def test_main_accepts_firmware_and_yes_without_prompting(self):
        called = []
        with mock.patch.object(sys, "argv", ["s3_apply.py", "apply", "--no-movie-check", "--firmware", s3_apply.FIRMWARE, "-y"]), \
                mock.patch("builtins.input", side_effect=AssertionError("unexpected input")), \
                mock.patch.object(s3_apply, "one_session_apply", side_effect=lambda *a: called.append(a)), \
                mock.patch.object(s3_apply, "movie_session", side_effect=AssertionError("unexpected movie_session")), \
                redirect_stdout(io.StringIO()):
            s3_apply.main()
        self.assertEqual(len(called), 1)
        self.assertEqual(called[0][0], "apply")


if __name__ == "__main__":
    unittest.main()
