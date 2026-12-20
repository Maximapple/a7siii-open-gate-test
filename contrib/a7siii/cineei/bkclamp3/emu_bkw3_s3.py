"""AArch64 Unicorn ELF emulation of bkclamp3_s3_v1 (libJit_s3_i36 / i37 / i38.so).
OFFLINE-EMULATED ONLY — NOT YET RUN ON PHYSICAL HARDWARE.

  python -B emu_bkw3_s3.py [i36.so i37.so i38.so expected_pb_bkclamp3_s3_v1.h]
"""
import re
import struct
import sys
from pathlib import Path

from unicorn import UC_ARCH_ARM64, UC_HOOK_CODE, UC_HOOK_INTR, UC_MODE_ARM, Uc
from unicorn.arm64_const import (
    UC_ARM64_REG_CPACR_EL1,
    UC_ARM64_REG_LR,
    UC_ARM64_REG_SP,
    UC_ARM64_REG_W0,
    UC_ARM64_REG_W1,
    UC_ARM64_REG_X0,
    UC_ARM64_REG_X1,
    UC_ARM64_REG_X2,
    UC_ARM64_REG_X3,
    UC_ARM64_REG_X4,
    UC_ARM64_REG_X5,
    UC_ARM64_REG_X8,
)

BASE = 0x7F60C49000
LIB_BASE = 0x40000000
STACK_TOP = 0x7FF00000
STOP = 0x7FFF0000
PAGE = 0x1000
RESULT = "/tmp_wbshd/readcheck_result.txt"
O_RDONLY, EEXIST, ENOENT, EBADF, EIO = 0, -17, -2, -9, -5

STUB = 0x16D9100
STUB_GOT = 0x59A3E60
WORKER_RET = 0x301EE7C
THREAD_RET = 0x35B5D54
OTHER_RET = 0x35B5EF8
BKID_A = 0x02CF1020
BKID_B = 0x02CF1021
SLOT_A = 0x08EA2000
SLOT_B = 0x08EA2008

S3_MAPS = (
    "7f60c49000-7f65c72000 r-xp 00000000 fc:8f 108743                         /usr/lib/appFw.so\n"
    "7f65c72000-7f65c81000 ---p 05029000 fc:8f 108743                         /usr/lib/appFw.so\n"
    "7f65c81000-7f665ec000 r--p 05028000 fc:8f 108743                         /usr/lib/appFw.so\n"
    "7f665ec000-7f6699a000 rw-p 05993000 fc:8f 108743                         /usr/lib/appFw.so\n"
    "7f6699a000-7f69b17000 rw-p 00000000 00:00 0 \n"
)


def parse_header(text):
    m = re.search(r"static const struct pb_site pb_s0\[(\d+)\] = \{(.*?)\n\};", text, re.S)
    pat = re.compile(r"\{\s*(0x[0-9a-f]+),\s*(\d+),\s*(\d),\s*\{([^}]*)\},\s*\{([^}]*)\}\s*\}")
    rows = []
    for x in pat.finditer(m.group(2)):
        ln = int(x.group(2))
        s = bytes(int(b, 16) for b in x.group(4).split(",") if b.strip())[:ln]
        c = bytes(int(b, 16) for b in x.group(5).split(",") if b.strip())[:ln]
        rows.append((int(x.group(1), 16), ln, int(x.group(3)), s, c))
    return rows


def make_stock_mem(rows):
    mem = {}
    for va, ln, _, s, _ in rows:
        for i in range(ln):
            mem[BASE + va + i] = s[i]
    return mem


def run_elf(so_path, mem, maps_text=S3_MAPS, existing_result=None, fail_write_idx=None, unseen_write_idx=None):
    elf = Path(so_path).read_bytes()
    phoff = struct.unpack_from("<Q", elf, 0x20)[0]
    es, num = struct.unpack_from("<HH", elf, 0x36)
    phs = [struct.unpack_from("<IIQQQQQQ", elf, phoff + i * es) for i in range(num)]
    loads = [p for p in phs if p[0] == 1]
    dyn = next(p for p in phs if p[0] == 2)
    va2off = lambda va: next(p[2] + va - p[3] for p in loads if p[3] <= va < p[3] + p[5])
    dt = {}
    for o in range(dyn[2], dyn[2] + dyn[5], 16):
        t, v = struct.unpack_from("<qQ", elf, o)
        if t == 0:
            break
        dt[t] = v
    uc = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    uc.reg_write(UC_ARM64_REG_CPACR_EL1, 3 << 20)
    hi = max(p[3] + p[6] for p in loads)
    uc.mem_map(LIB_BASE, ((hi + PAGE - 1) // PAGE) * PAGE)
    for p in loads:
        uc.mem_write(LIB_BASE + p[3], elf[p[2]:p[2] + p[5]])
    if 7 in dt and 8 in dt:
        for o in range(va2off(dt[7]), va2off(dt[7]) + dt[8], 24):
            r_off, r_info, r_add = struct.unpack_from("<QQq", elf, o)
            if (r_info & 0xFFFFFFFF) == 0x403:
                uc.mem_write(LIB_BASE + r_off, struct.pack("<Q", LIB_BASE + r_add))
    init_arr = struct.unpack("<%dQ" % (dt[27] // 8), bytes(uc.mem_read(LIB_BASE + dt[25], dt[27])))
    uc.mem_map(STACK_TOP - 0x40000, 0x40000)
    uc.mem_map(STOP, PAGE)

    files = {"/proc/self/maps": {"data": bytearray(maps_text.encode())}, "/proc/self/mem": {"data": None}}
    if existing_result is not None:
        files[RESULT] = {"data": bytearray(existing_result)}
    fds, nfd, pwrites, mem_ro_open, wcount = {}, [10], [], [None], [0]

    def hook_intr(uc_, intno, _):
        if intno != 2:
            uc_.emu_stop()
            return
        nr = uc_.reg_read(UC_ARM64_REG_X8)
        args = [uc_.reg_read(r) for r in (UC_ARM64_REG_X0, UC_ARM64_REG_X1, UC_ARM64_REG_X2, UC_ARM64_REG_X3, UC_ARM64_REG_X4, UC_ARM64_REG_X5)]
        def rs(a):
            out = bytearray()
            while True:
                b = uc_.mem_read(a + len(out), 1)[0]
                if b == 0:
                    return out.decode("utf8", "replace")
                out.append(b)
        ret = 0
        if nr == 175:
            ret = 0
        elif nr == 56:
            path, flags = rs(args[1]), args[2]
            if (flags & 0xC0) == 0xC0:
                if path in files:
                    ret = EEXIST
                else:
                    files[path] = {"data": bytearray()}
                    fd = nfd[0]; nfd[0] += 1
                    fds[fd] = {"path": path, "pos": 0, "flags": flags}
                    ret = fd
            else:
                if path not in files:
                    ret = ENOENT
                else:
                    if path == "/proc/self/mem":
                        mem_ro_open[0] = ((flags & 3) == O_RDONLY)
                    fd = nfd[0]; nfd[0] += 1
                    fds[fd] = {"path": path, "pos": 0, "flags": flags}
                    ret = fd
        elif nr == 57:
            fds.pop(args[0], None)
        elif nr == 63:
            f = fds.get(args[0])
            if not f:
                ret = EBADF
            else:
                d = files[f["path"]]["data"]
                chunk = bytes(d[f["pos"]:f["pos"] + args[2]])
                uc_.mem_write(args[1], chunk)
                f["pos"] += len(chunk)
                ret = len(chunk)
        elif nr == 64:
            f = fds.get(args[0])
            if not f:
                ret = EBADF
            else:
                files[f["path"]]["data"].extend(bytes(uc_.mem_read(args[1], args[2])))
                ret = args[2]
        elif nr == 67:
            f = fds.get(args[0])
            if not f or f["path"] != "/proc/self/mem" or not all((args[3] + i) in mem for i in range(args[2])):
                ret = EIO if f else EBADF
            else:
                uc_.mem_write(args[1], bytes(mem[args[3] + i] for i in range(args[2])))
                ret = args[2]
        elif nr == 68:
            f = fds.get(args[0])
            if not f or f["path"] != "/proc/self/mem" or (f["flags"] & 3) == O_RDONLY:
                ret = EBADF
            else:
                wcount[0] += 1
                data = bytes(uc_.mem_read(args[1], args[2]))
                pwrites.append((args[3], data))
                if fail_write_idx is not None and wcount[0] == fail_write_idx:
                    ret = EIO
                elif unseen_write_idx is not None and wcount[0] == unseen_write_idx:
                    ret = args[2]
                else:
                    for i, b in enumerate(data):
                        mem[args[3] + i] = b
                    ret = args[2]
        uc_.reg_write(UC_ARM64_REG_X0, ret & 0xFFFFFFFFFFFFFFFF)

    uc.hook_add(UC_HOOK_INTR, hook_intr)
    for fn in init_arr:
        if fn in (0, 0xFFFFFFFFFFFFFFFF):
            continue
        uc.reg_write(UC_ARM64_REG_SP, STACK_TOP - 0x100)
        uc.reg_write(UC_ARM64_REG_LR, STOP)
        uc.emu_start(fn if fn >= LIB_BASE else LIB_BASE + fn, STOP, count=2_000_000)

    res = bytes(files[RESULT]["data"]).decode("utf8", "replace") if RESULT in files else None
    return res, pwrites, mem_ro_open[0]


def test_clamp3_island(rows, mem):
    """Run patched PLT stub -> cave 0x016b1000 -> GOT target in ARM64 Unicorn."""
    uc = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    for p in (0x016B1000, 0x016D9000, 0x059A3000, SLOT_A):
        uc.mem_map((BASE + p) & ~0xFFF, 0x2000)
    uc.mem_map(STACK_TOP - 0x4000, 0x4000)
    uc.mem_map(STOP, PAGE)

    cave_va = next(r[0] for r in rows if r[2] == 1 and r[0] != STUB)
    cave_len = sum(r[1] for r in rows if r[2] == 1 and r[0] != STUB)
    uc.mem_write(BASE + cave_va, bytes(mem[BASE + cave_va + i] for i in range(cave_len)))
    uc.mem_write(BASE + STUB, bytes(mem[BASE + STUB + i] for i in range(16)))

    backup_write_target = STOP + 0x100
    uc.mem_write(backup_write_target, struct.pack("<I", 0xD65F03C0))  # ret
    uc.mem_write(BASE + STUB_GOT, struct.pack("<Q", backup_write_target))

    seen = []
    def on_code(uc_, addr, size, _):
        if addr == backup_write_target:
            w0 = uc_.reg_read(UC_ARM64_REG_W0)
            w1 = uc_.reg_read(UC_ARM64_REG_W1)
            x2 = uc_.reg_read(UC_ARM64_REG_X2)
            payload = bytes(uc_.mem_read(x2, 8)) if x2 else b""
            seen.append((w0, w1, x2, payload))
    uc.hook_add(UC_HOOK_CODE, on_code)

    buf = STACK_TOP - 0x80
    def call(bkid, caller_ret, raw_payload):
        seen.clear()
        if raw_payload is not None:
            uc.mem_write(buf, raw_payload)
            x2 = buf
        else:
            x2 = 0
        uc.reg_write(UC_ARM64_REG_W0, bkid >> 16)
        uc.reg_write(UC_ARM64_REG_W1, bkid)
        uc.reg_write(UC_ARM64_REG_X2, x2)
        uc.reg_write(UC_ARM64_REG_LR, BASE + caller_ret)
        uc.emu_start(BASE + STUB, BASE + caller_ret, count=1000)
        if raw_payload is not None:
            assert bytes(uc.mem_read(buf, 8)) == raw_payload, "original caller buffer was mutated!"
        return seen[0]

    # Worker caller + BKID_A + low byte 3 -> SLOT_A with low byte 1
    w0, w1, x2, pl = call(BKID_A, WORKER_RET, b"\x03\x11\x22\x33\x44\x55\x66\x77")
    assert (w1, x2, pl) == (BKID_A, BASE + SLOT_A, b"\x01\x11\x22\x33\x44\x55\x66\x77")

    # Thread caller + BKID_B + low byte 2 -> SLOT_B with low byte 1
    w0, w1, x2, pl = call(BKID_B, THREAD_RET, b"\x02\xaa\xbb\xcc\xdd\xee\xff\x00")
    assert (w1, x2, pl) == (BKID_B, BASE + SLOT_B, b"\x01\xaa\xbb\xcc\xdd\xee\xff\x00")

    # Stock Off (0) / FlexISO (1) pass untouched
    for lb in (0, 1):
        _, _, x2, pl = call(BKID_A, WORKER_RET, bytes([lb, 9, 8, 7, 6, 5, 4, 3]))
        assert x2 == buf and pl[0] == lb

    # Unknown caller or other BKID passes untouched
    _, _, x2, pl = call(BKID_A, OTHER_RET, b"\x03\x01\x02\x03\x04\x05\x06\x07")
    assert x2 == buf and pl[0] == 3
    _, _, x2, pl = call(0x02CF1022, WORKER_RET, b"\x03\x01\x02\x03\x04\x05\x06\x07")
    assert x2 == buf and pl[0] == 3
    # NULL x2 passes safely
    _, _, x2, pl = call(BKID_A, WORKER_RET, None)
    assert x2 == 0 and pl == b""


def run_all(so36, so37, so38, header_path):
    rows = parse_header(Path(header_path).read_text(encoding="utf8"))
    out = ["=== bkclamp3_s3_v1 Unicorn Emulation (OFFLINE-EMULATED ONLY) ==="]
    stock = make_stock_mem(rows)

    r, w, ro = run_elf(so36, dict(stock))
    assert ro is True and not w and "== level 36 verdict: READY:" in r, r
    out.append("1. i36 stock check: PASS (READY, O_RDONLY, 0 writes)")

    mem = dict(stock)
    r, w, ro = run_elf(so37, mem)
    assert ro is False and "DONE: every site holds the target bytes (apply)" in r, r
    out.append("2. i37 apply: PASS (%d writes)" % len(w))

    test_clamp3_island(rows, mem)
    out.append("3. bkclamp3 ARM64 island execution (worker + thread, 0x02cf1020/1): PASS")

    r, w, ro = run_elf(so36, dict(mem))
    assert ro is True and not w and "== level 36 verdict: APPLIED:" in r, r
    out.append("4. i36 post-apply check: PASS (APPLIED)")

    r, w, _ = run_elf(so37, dict(mem))
    assert not w and "NOTHING TO DO:" in r, r
    out.append("5. i37 re-apply idempotency: PASS (0 writes)")

    r, w, _ = run_elf(so38, mem)
    assert "DONE: every site holds the target bytes (put back)" in r and mem == stock, r
    out.append("6. i38 put back: PASS (%d writes, bit-exact restore)" % len(w))

    r, w, _ = run_elf(so38, dict(stock))
    assert not w and "NOTHING TO DO:" in r, r
    out.append("7. i38 stock idempotency: PASS (0 writes)")

    bad = dict(stock)
    bad[BASE + rows[1][0]] ^= 1
    r, w, _ = run_elf(so37, bad)
    assert not w and "refused:" in r
    out.append("8. guard refusal: PASS (0 writes)")

    _, full_w, _ = run_elf(so37, dict(stock))
    for idx in range(1, len(full_w) + 1):
        fm = dict(stock)
        r, _, _ = run_elf(so37, fm, fail_write_idx=idx)
        assert "NOT DONE:" in r and fm == stock, (idx, r)
    um = dict(stock)
    r, _, _ = run_elf(so37, um, unseen_write_idx=len(full_w))
    assert "NOT DONE:" in r and um == stock
    out.append("9. rollback sweep (%d write indices + unseen write): PASS" % len(full_w))

    return "\n".join(out) + "\n"


def main():
    here = Path(__file__).resolve().parent
    root = here.parents[3]
    so36 = sys.argv[1] if len(sys.argv) > 1 else root / "windows/tools/camera_tests/CT6_memory_read_check/helper_s3/libJit_s3_i36.so"
    so37 = sys.argv[2] if len(sys.argv) > 2 else root / "windows/tools/camera_tests/CT6_memory_read_check/helper_s3/libJit_s3_i37.so"
    so38 = sys.argv[3] if len(sys.argv) > 3 else root / "windows/tools/camera_tests/CT6_memory_read_check/helper_s3/libJit_s3_i38.so"
    hdr = sys.argv[4] if len(sys.argv) > 4 else root / "windows/tools/camera_tests/CT6_memory_read_check/helper/expected_pb_bkclamp3_s3_v1.h"
    res = run_all(so36, so37, so38, hdr)
    (here / "emulation_result_bkclamp3_s3.txt").write_text(res, encoding="utf8")
    print(res, end="")


if __name__ == "__main__":
    main()
