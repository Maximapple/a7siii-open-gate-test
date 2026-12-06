"""Compile libJit_s3_camid18.so (check), libJit_s3_camid19.so (apply), and libJit_s3_camid20.so (put back).

  python -B contrib/a7siii/camid/build_camid_s3.py [OUTPUT_DIR]
"""
import hashlib
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
HELPER = ROOT / "windows/tools/camera_tests/CT6_memory_read_check/helper"
DEFAULT_OUT = ROOT / "windows/tools/camera_tests/CT6_memory_read_check/helper_s3"


def main():
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_OUT
    out.mkdir(parents=True, exist_ok=True)
    for lv in (18, 19, 20):
        so = out / ("libJit_s3_camid%d.so" % lv)
        cmd = [
            sys.executable, "-m", "ziglang", "cc",
            "-target", "aarch64-linux-gnu", "-std=gnu11", "-O1",
            "-Wall", "-Wextra", "-Werror", "-fPIC", "-shared",
            "-nostdlib", "-ffreestanding", "-fno-stack-protector",
            "-fno-builtin", "-fno-asynchronous-unwind-tables",
            "-Wl,-soname,libJit.so", "-Wl,--no-undefined", "-Wl,-z,now",
            "-g0", "-s", "-Wl,-z,max-page-size=4096",
            "-DLEVEL=%d" % lv, '-DMP_H="expected_mp_camid_s3_v1.h"',
            "-DAVCAM_PHYS=0x401000000UL", "-I", str(HELPER),
            str(HERE / "s3_camid.c"), "-o", str(so),
        ]
        subprocess.run(cmd, check=True, capture_output=True)
        print("%s  %d  %s" % (hashlib.sha256(so.read_bytes()).hexdigest(), so.stat().st_size, so.name))


if __name__ == "__main__":
    main()
