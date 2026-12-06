"""Build the three libraries of bkclamp3_s3_v1 (letter i) with the kit's flags:

  python build_bkw3_s3.py HEADER_DIR OUTPUT_DIR  (needs ziglang)

Output names: libJit_s3_i36.so (check, read-only), libJit_s3_i37.so (apply), libJit_s3_i38.so (put back).
Lower-case 'i' base 5300 in s3_run.py (levels 5336 / 5337 / 5338), zero collision.
"""
import hashlib
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
HELPER = ROOT / "windows/tools/camera_tests/CT6_memory_read_check/helper"
DEFAULT_OUT = ROOT / "windows/tools/camera_tests/CT6_memory_read_check/helper_s3"


def main():
    hdr = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else HELPER
    out = Path(sys.argv[2]).resolve() if len(sys.argv) > 2 else DEFAULT_OUT
    design = "bkclamp3_s3_v1"
    out.mkdir(parents=True, exist_ok=True)
    lines = []
    for lv in (36, 37, 38):
        so = out / ("libJit_s3_i%d.so" % lv)
        cmd = [
            sys.executable, "-m", "ziglang", "cc",
            "-target", "aarch64-linux-gnu", "-std=gnu11", "-O1",
            "-Wall", "-Wextra", "-Werror", "-fPIC", "-shared",
            "-nostdlib", "-ffreestanding", "-fno-stack-protector",
            "-fno-builtin", "-fno-asynchronous-unwind-tables",
            "-Wl,-soname,libJit.so", "-Wl,--no-undefined", "-Wl,-z,now",
            "-g0", "-s", "-Wl,-z,max-page-size=4096",
            "-DLEVEL=%d" % lv,
            '-DPB_H="%s"' % (hdr / ("expected_pb_%s.h" % design)),
            "-I", str(HELPER),
            str(HELPER / "readcheck.c"), "-o", str(so),
        ]
        subprocess.run(cmd, check=True, capture_output=True, text=True)
        lines.append("%s  %d  %s" % (hashlib.sha256(so.read_bytes()).hexdigest(), so.stat().st_size, so.name))
        print(lines[-1])


if __name__ == "__main__":
    main()
