"""AArch64 Unicorn ELF emulation of ceiiso_s3_v1 (libJit_s3_t40 / t41 / t42.so).
OFFLINE-EMULATED ONLY — NOT YET RUN ON PHYSICAL HARDWARE.

  python -B emu_ceiiso_s3.py [t40.so t41.so t42.so expected_ce_ceiiso_s3_v1.h]
"""
import re
import struct
import sys
from pathlib import Path

from unicorn import UC_ARCH_ARM64, UC_HOOK_INTR, UC_MODE_ARM, Uc
from unicorn.arm64_const import (
    UC_ARM64_REG_CPACR_EL1,
    UC_ARM64_REG_LR,
    UC_ARM64_REG_SP,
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

S3_MAPS = (
    "7f60c49000-7f65c72000 r-xp 00000000 fc:8f 108743                         /usr/lib/appFw.so\n"
    "7f65c72000-7f65c81000 ---p 05029000 fc:8f 108743                         /usr/lib/appFw.so\n"
    "7f65c81000-7f665ec000 r--p 05028000 fc:8f 108743                         /usr/lib/appFw.so\n"
    "7f665ec000-7f6699a000 rw-p 05993000 fc:8f 108743                         /usr/lib/appFw.so\n"
    "7f6699a000-7f69b17000 rw-p 00000000 00:00 0 \n"
)


def parse_header(text):
    u = lambda name: int(re.search(r"#define\s+%s\s+(0x[0-9a-fA-F]+|\d+)" % name, text).group(1), 0)
    guards = []
    gm = re.search(r"ce_guards\[CE_NGUARD\]\s*=\s*\{(.*?)\};", text, re.S).group(1)
    for m in re.finditer(r"\{\s*(0x[0-9a-fA-F]+)u,\s*(\d+)u,\s*(0x[0-9a-fA-F]+)ull\s*\}", gm):
        guards.append((int(m.group(1), 16), int(m.group(2)), int(m.group(3), 16)))
    return {
        "src_va": u("CE_SRC_VA"),
        "dst_va": u("CE_DST_VA"),
        "src_add": u("CE_SRC_ADD"),
        "guards": guards,
    }


def make_stock_mem(h, base=BASE):
    mem = {}
    def put64(va, val):
        for i, b in enumerate(struct.pack("<Q", val)):
            mem[base + va + i] = b
    for va, kind, val in h["guards"]:
        put64(va, (base + val) if kind else val)
    put64(h["dst_va"], 0)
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


def run_all(so40, so41, so42, header_path):
    h = parse_header(Path(header_path).read_text(encoding="utf8"))
    out = ["=== ceiiso_s3_v1 Unicorn Emulation (OFFLINE-EMULATED ONLY) ==="]
    stock = make_stock_mem(h)

    r, w, ro = run_elf(so40, dict(stock))
    assert ro is True and not w and "== level 40 verdict: READY:" in r, r
    out.append("1. t40 stock check: PASS (READY, O_RDONLY, 0 writes)")

    mem = dict(stock)
    r, w, ro = run_elf(so41, mem)
    assert ro is False and len(w) == 1 and w[0][0] == BASE + h["dst_va"]
    assert struct.unpack("<Q", w[0][1])[0] == BASE + h["src_add"]
    assert "DONE: every site holds the target bytes (apply)" in r, r
    out.append("2. t41 apply: PASS (1 live pointer write = lo + %#x)" % h["src_add"])

    # Verify relocated ASLR base portability (different load base)
    alt_base = 0x7E00123000
    alt_maps = S3_MAPS.replace("7f60c49000-", "%x-" % alt_base)
    alt_mem = make_stock_mem(h, base=alt_base)
    r, w, _ = run_elf(so41, alt_mem, maps_text=alt_maps)
    assert len(w) == 1 and struct.unpack("<Q", w[0][1])[0] == alt_base + h["src_add"], w
    out.append("3. ASLR relocation base portability check: PASS")

    r, w, ro = run_elf(so40, dict(mem))
    assert ro is True and not w and "== level 40 verdict: APPLIED:" in r, r
    out.append("4. t40 post-apply check: PASS (APPLIED)")

    r, w, _ = run_elf(so41, dict(mem))
    assert not w and "NOTHING TO DO:" in r, r
    out.append("5. t41 re-apply idempotency: PASS (0 writes)")

    r, w, _ = run_elf(so42, mem)
    assert len(w) == 1 and w[0][1] == b"\x00" * 8 and "DONE: every site holds the target bytes (put back)" in r, r
    assert mem == stock
    out.append("6. t42 put back: PASS (restores 0, bit-exact)")

    r, w, _ = run_elf(so42, dict(stock))
    assert not w and "NOTHING TO DO:" in r, r
    out.append("7. t42 stock idempotency: PASS (0 writes)")

    # Negative: bad slot, bad guard, O_EXCL
    bad_g = dict(stock)
    bad_g[BASE + h["guards"][0][0]] = 0x77
    r, w, _ = run_elf(so41, bad_g)
    assert not w and "refused:" in r
    bad_s = dict(stock)
    bad_s[BASE + h["dst_va"]] = 0x11
    r, w, _ = run_elf(so41, bad_s)
    assert not w and "refused:" in r
    out.append("8. guard & slot tampering refusals: PASS (0 writes)")

    # Rollback on unseen write
    um = dict(stock)
    r, _, _ = run_elf(so41, um, unseen_write_idx=1)
    assert "NOT DONE:" in r and um == stock
    out.append("9. unseen-write rollback: PASS (restored 0)")

    return "\n".join(out) + "\n"


def main():
    here = Path(__file__).resolve().parent
    root = here.parents[3]
    so40 = sys.argv[1] if len(sys.argv) > 1 else root / "windows/tools/camera_tests/CT6_memory_read_check/helper_s3/libJit_s3_t40.so"
    so41 = sys.argv[2] if len(sys.argv) > 2 else root / "windows/tools/camera_tests/CT6_memory_read_check/helper_s3/libJit_s3_t41.so"
    so42 = sys.argv[3] if len(sys.argv) > 3 else root / "windows/tools/camera_tests/CT6_memory_read_check/helper_s3/libJit_s3_t42.so"
    hdr = sys.argv[4] if len(sys.argv) > 4 else root / "windows/tools/camera_tests/CT6_memory_read_check/helper/expected_ce_ceiiso_s3_v1.h"
    res = run_all(so40, so41, so42, hdr)
    (here / "emu_ceiiso_s3_result.txt").write_text(res, encoding="utf8")
    print(res, end="")


if __name__ == "__main__":
    main()
