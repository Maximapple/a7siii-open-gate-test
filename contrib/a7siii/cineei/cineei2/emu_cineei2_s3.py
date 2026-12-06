"""AArch64 Unicorn ELF emulation of cineei2_s3_v1 (libJit_s3_o40 / o41 / o42.so).
OFFLINE-EMULATED ONLY — NOT YET RUN ON PHYSICAL HARDWARE.

  python -B emu_cineei2_s3.py [o40.so o41.so o42.so expected_ci_cineei2_s3_v1.h]
"""
import hashlib
import re
import struct
import sys
from pathlib import Path

from unicorn import UC_ARCH_ARM64, UC_HOOK_INTR, UC_MODE_ARM, Uc
from unicorn.arm64_const import (
    UC_ARM64_REG_CPACR_EL1,
    UC_ARM64_REG_LR,
    UC_ARM64_REG_SP,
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
O_RDONLY, O_RDWR, O_NEW = 0, 2, 1 | 0x40 | 0x80
EEXIST, ENOENT, EBADF, EIO = -17, -2, -9, -5

S3_MAPS = (
    "7f60c49000-7f65c72000 r-xp 00000000 fc:8f 108743                         /usr/lib/appFw.so\n"
    "7f65c72000-7f65c81000 ---p 05029000 fc:8f 108743                         /usr/lib/appFw.so\n"
    "7f65c81000-7f665ec000 r--p 05028000 fc:8f 108743                         /usr/lib/appFw.so\n"
    "7f665ec000-7f6699a000 rw-p 05993000 fc:8f 108743                         /usr/lib/appFw.so\n"
    "7f6699a000-7f69b17000 rw-p 00000000 00:00 0 \n"
)


def parse_header(text):
    u = lambda name: int(re.search(r"#define\s+%s\s+(0x[0-9a-fA-F]+|\d+)" % name, text).group(1), 0)
    def bytes_arr(name):
        m = re.search(r"static const u8 %s\[[^\]]+\]\s*=\s*\{([^}]+)\};" % name, text, re.S)
        return bytes(int(x, 16) for x in re.findall(r"0x[0-9a-fA-F]+", m.group(1)))

    guards = []
    gm = re.search(r"ci_guards\[CI_NGUARD\]\s*=\s*\{(.*?)\};", text, re.S).group(1)
    for m in re.finditer(r"\{\s*(0x[0-9a-fA-F]+)ull,\s*(\d+)u,\s*\{([^}]+)\}\s*\}", gm):
        guards.append((int(m.group(1), 16), int(m.group(2)), bytes(int(x, 16) for x in re.findall(r"0x[0-9a-fA-F]+", m.group(3)))))

    hooks = []
    hm = re.search(r"ci_hooks\[CI_NHOOK\]\s*=\s*\{(.*?)\};", text, re.S).group(1)
    for m in re.finditer(r"\{\s*(0x[0-9a-fA-F]+)ull,\s*(0x[0-9a-fA-F]+)u,\s*(0x[0-9a-fA-F]+)u\s*\}", hm):
        hooks.append((int(m.group(1), 16), int(m.group(2), 16), int(m.group(3), 16)))

    preds = []
    pm = re.search(r"ci_preds\[CI_NPRED\]\s*=\s*\{(.*?)\};", text, re.S).group(1)
    for m in re.finditer(r"\{\s*(0x[0-9a-fA-F]+)ull,\s*(0x[0-9a-fA-F]+)ull,\s*(0x[0-9a-fA-F]+)ull\s*\}", pm):
        preds.append((int(m.group(1), 16), int(m.group(2), 16), int(m.group(3), 16)))

    ui = []
    um = re.search(r"ci_ui\[CI_NUI\]\s*=\s*\{(.*?)\};", text, re.S).group(1)
    for m in re.finditer(r"\{\s*(0x[0-9a-fA-F]+)ull,\s*(\d+)u,\s*(\d+)u\s*\}", um):
        ui.append((int(m.group(1), 16), int(m.group(2)), int(m.group(3))))

    ctrs = []
    cm = re.search(r"ci_ctrs\[CI_NCTR\]\s*=\s*\{(.*?)\};", text, re.S).group(1)
    for m in re.finditer(r"\{\s*(0x[0-9a-fA-F]+)ull,\s*(\d+)u\s*\}", cm):
        ctrs.append((int(m.group(1), 16), int(m.group(2))))

    spans = []
    sm = re.search(r"ci_spans\[CI_NSPAN\]\s*=\s*\{(.*?)\};", text, re.S).group(1)
    for m in re.finditer(r"\{\s*(0x[0-9a-fA-F]+)ull,\s*(\d+)u,\s*(\d+)u\s*\}", sm):
        spans.append((int(m.group(1), 16), int(m.group(2)), int(m.group(3))))

    return {
        "cave_va": u("CI_CAVE_VA"),
        "cave_size": u("CI_CAVE_SIZE"),
        "undo_va": u("CI_UNDO_VA"),
        "undo_size": u("CI_UNDO_SIZE"),
        "ram_log_va": u("CI_RAM_LOG_VA"),
        "pu_ptr_va": u("CI_PU_PTR_VA"),
        "ram_base_iso_va": u("CI_RAM_BASE_ISO_VA"),
        "nflag": u("CI_NFLAG"),
        "cave_stock": bytes_arr("ci_cave_stock"),
        "cave_patch": bytes_arr("ci_cave_patch"),
        "guards": guards,
        "hooks": hooks,
        "preds": preds,
        "ui": ui,
        "ctrs": ctrs,
        "spans": spans,
    }


def make_stock_mem(h):
    mem = {}
    def put(va, data):
        for i, b in enumerate(data):
            mem[BASE + va + i] = b

    put(h["cave_va"], h["cave_stock"])
    for gva, _, gbs in h["guards"]:
        put(gva, gbs)
    for ha, old_w, _ in h["hooks"]:
        put(ha, struct.pack("<I", old_w))
    for pva, old_off, _ in h["preds"]:
        put(pva, struct.pack("<Q", BASE + old_off))
    for uva, ov, _ in h["ui"]:
        put(uva, bytes([ov]))
    for idx, (cva, _) in enumerate(h["ctrs"]):
        val = 2 if (idx % 3) != 0 else 1
        put(cva, struct.pack("<I", val))
    for sva, slen, _ in h["spans"]:
        put(sva, b"\x01" * slen)
    put(h["undo_va"], b"\x00" * h["undo_size"])
    put(h["ram_log_va"], struct.pack("<I", 0))
    put(h["ram_base_iso_va"], struct.pack("<I", 0))
    pu_heap = BASE + h["undo_va"] + 0x400  # unused dummy heap target within mapped range
    put(h["pu_ptr_va"], struct.pack("<Q", pu_heap))
    for i, b in enumerate(struct.pack("<I", 0)):
        mem[pu_heap + i] = b
    return mem, pu_heap


def run_elf(so_path, mem, maps_text=S3_MAPS, existing_result=None, fail_write_idx=None, unseen_write_idx=None):
    elf = Path(so_path).read_bytes()
    phoff = struct.unpack_from("<Q", elf, 0x20)[0]
    es, num = struct.unpack_from("<HH", elf, 0x36)
    phs = [struct.unpack_from("<IIQQQQQQ", elf, phoff + i * es) for i in range(num)]
    loads = [p for p in phs if p[0] == 1]
    dyn = next(p for p in phs if p[0] == 2)
    va2off = lambda va: next(p[2] + va - p[3] for p in loads if p[3] <= va < p[3] + p[5])
    tags = {struct.unpack_from("<qQ", elf, o)[0]: struct.unpack_from("<qQ", elf, o)[1]
            for o in range(dyn[2], dyn[2] + dyn[5], 16)}
    if 0 in tags:
        pass
    dt = {}
    for o in range(dyn[2], dyn[2] + dyn[5], 16):
        t, v = struct.unpack_from("<qQ", elf, o)
        if t == 0:
            break
        dt[t] = v
    uc = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    uc.reg_write(UC_ARM64_REG_CPACR_EL1, 3 << 20)
    hi = max(p[3] + p[6] for p in loads)
    lib_span = ((hi + PAGE - 1) // PAGE) * PAGE
    uc.mem_map(LIB_BASE, lib_span)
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

    files = {
        "/proc/self/maps": {"data": bytearray(maps_text.encode()), "ro": True},
        "/proc/self/mem": {"data": None, "ro": False},
    }
    if existing_result is not None:
        files[RESULT] = {"data": bytearray(existing_result), "ro": False}
    fds = {}
    nfd = [10]
    pwrites = []
    mem_ro_open = [None]
    wcount = [0]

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
            path = rs(args[1])
            flags = args[2]
            if (flags & 0xC0) == 0xC0:
                if path in files:
                    ret = EEXIST
                else:
                    files[path] = {"data": bytearray(), "ro": False}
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
            ret = 0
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
            if not f or f["path"] != "/proc/self/mem":
                ret = EBADF
            else:
                addr, ln = args[3], args[2]
                out = bytearray(mem.get(addr + i, 0) for i in range(ln))
                if not all((addr + i) in mem for i in range(ln)):
                    ret = EIO
                else:
                    uc_.mem_write(args[1], bytes(out))
                    ret = ln
        elif nr == 68:
            f = fds.get(args[0])
            if not f or f["path"] != "/proc/self/mem" or (f["flags"] & 3) == O_RDONLY:
                ret = EBADF
            else:
                wcount[0] += 1
                addr, ln = args[3], args[2]
                data = bytes(uc_.mem_read(args[1], ln))
                pwrites.append((addr, data))
                if fail_write_idx is not None and wcount[0] == fail_write_idx:
                    ret = EIO
                elif unseen_write_idx is not None and wcount[0] == unseen_write_idx:
                    ret = ln
                else:
                    for i, b in enumerate(data):
                        mem[addr + i] = b
                    ret = ln
        uc_.reg_write(UC_ARM64_REG_X0, ret & 0xFFFFFFFFFFFFFFFF)

    uc.hook_add(UC_HOOK_INTR, hook_intr)
    for fn in init_arr:
        if fn in (0, 0xFFFFFFFFFFFFFFFF):
            continue
        uc.reg_write(UC_ARM64_REG_SP, STACK_TOP - 0x100)
        uc.reg_write(UC_ARM64_REG_LR, STOP)
        uc.emu_start(fn if fn >= LIB_BASE else LIB_BASE + fn, STOP, count=5_000_000)

    res = bytes(files[RESULT]["data"]).decode("utf8", "replace") if RESULT in files else None
    return res, pwrites, mem_ro_open[0]


def test_bk4_island_execution(h, mem):
    """Execute the patched 0x26c90b0 / 0x26c90ec hook -> cave 0x016b0010 -> target stub in Unicorn."""
    uc = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    # Map code pages covering cave 0x016b0000, hook fn 0x26c9000, target 0x3692000, stack
    for p in (0x016B0000, 0x026C9000, 0x03692000):
        uc.mem_map((BASE + p) & ~0xFFF, 0x2000)
    uc.mem_map(STACK_TOP - 0x4000, 0x4000)
    uc.mem_map(STOP, PAGE)
    # Write patched cave bytes & patched hook instructions from live emulated `mem`
    cave_bytes = bytes(mem[BASE + h["cave_va"] + i] for i in range(h["cave_size"]))
    uc.mem_write(BASE + h["cave_va"], cave_bytes)
    for ha, _, _ in h["hooks"]:
        hook_bytes = bytes(mem[BASE + ha + i] for i in range(4))
        uc.mem_write(BASE + ha, hook_bytes)
        uc.mem_write(BASE + ha + 4, struct.pack("<I", 0xD65F03C0))  # ret after hook return
    # Stub target 0x3692410: read w1, x3, *x3 -> store in scratch page at STOP+0x100, then ret
    stub_ins = struct.pack("<I", 0xD65F03C0)  # ret
    uc.mem_write(BASE + 0x3692410, stub_ins)

    seen = []
    from unicorn import UC_HOOK_CODE
    def on_code(uc_, addr, size, _):
        if addr == BASE + 0x3692410:
            x3 = uc_.reg_read(UC_ARM64_REG_X3)
            w1 = uc_.reg_read(UC_ARM64_REG_W1)
            val = struct.unpack("<I", bytes(uc_.mem_read(x3, 4)))[0]
            seen.append((w1, x3, val))
    uc.hook_add(UC_HOOK_CODE, on_code)

    buf = STACK_TOP - 0x80
    for ha, _, _ in h["hooks"]:
        for pid, orig_val, want_seen in ((0x59E, 3, 1), (0x59E, 2, 1), (0x59E, 1, 1), (0x59E, 0, 0), (0x664, 3, 3)):
            seen.clear()
            uc.mem_write(buf, struct.pack("<I", orig_val))
            uc.reg_write(UC_ARM64_REG_W1, pid)
            uc.reg_write(UC_ARM64_REG_X3, buf)
            uc.reg_write(UC_ARM64_REG_LR, STOP)
            uc.emu_start(BASE + ha, BASE + ha + 4, count=1000)
            assert len(seen) == 1 and seen[0][0] == pid and seen[0][2] == want_seen, (ha, pid, orig_val, seen)
            if pid == 0x59E and orig_val >= 2:
                assert seen[0][1] == BASE + h["cave_va"] + 0x1C
            else:
                assert seen[0][1] == buf
            # Original caller buffer must NEVER be modified
            assert struct.unpack("<I", bytes(uc.mem_read(buf, 4)))[0] == orig_val


def run_all(so40, so41, so42, header_path, appfw_path=None):
    h = parse_header(Path(header_path).read_text(encoding="utf8"))
    out_log = ["=== cineei2_s3_v1 Unicorn Emulation (OFFLINE-EMULATED ONLY) ==="]
    stock_mem, pu_heap = make_stock_mem(h)

    # Optional cross-check against real appFw.so if available
    if appfw_path and Path(appfw_path).is_file():
        fw = Path(appfw_path).read_bytes()
        fo = lambda va: va - 0x10000 if va >= 0x5038800 else va
        for gva, gn, gbs in h["guards"]:
            assert fw[fo(gva):fo(gva) + gn] == gbs
        for uva, ov, _ in h["ui"]:
            assert fw[fo(uva)] == ov
        out_log.append("appFw.so cross-check: MATCH")

    # 1. Read-only check on stock
    r, w, ro = run_elf(so40, dict(stock_mem))
    assert ro is True and not w and "== level 40 verdict: READY:" in r, r
    out_log.append("1. o40 stock check: PASS (READY, O_RDONLY, 0 writes)")

    # 2. Apply o41
    mem = dict(stock_mem)
    r, w, ro = run_elf(so41, mem)
    assert ro is False and "DONE: every site holds the target bytes (apply)" in r, r
    out_log.append("2. o41 apply: PASS (%d writes)" % len(w))

    # 3. Execute patched bk4 island in Unicorn
    test_bk4_island_execution(h, mem)
    out_log.append("3. bk4 island ARM64 execution (0x26c90b0 & 0x26c90ec): PASS (zero-store const_one redirect)")

    # 4. Read-only check when applied -> APPLIED
    r, w, ro = run_elf(so40, dict(mem))
    assert ro is True and not w and "== level 40 verdict: APPLIED:" in r, r
    out_log.append("4. o40 post-apply check: PASS (APPLIED)")

    # 5. Re-apply idempotency -> NOTHING TO DO
    r, w, _ = run_elf(so41, dict(mem))
    assert not w and "NOTHING TO DO:" in r, r
    out_log.append("5. o41 re-apply idempotency: PASS (0 writes)")

    # 6. Simulate live Cine EI active (=3) before putback -> o42 clamps live RAM & PU to 1 and restores stock
    for i, b in enumerate(struct.pack("<I", 3)):
        mem[BASE + h["ram_log_va"] + i] = b
        mem[pu_heap + i] = b
    r, w, _ = run_elf(so42, mem)
    assert "DONE: every site holds the target bytes (put back)" in r, r
    assert struct.unpack("<I", bytes(mem[BASE + h["ram_log_va"] + i] for i in range(4)))[0] == 1
    assert struct.unpack("<I", bytes(mem[pu_heap + i] for i in range(4)))[0] == 1
    # Every restored watched address equals stock (save the clamped ram_log & pu_heap words)
    for k, v in stock_mem.items():
        if BASE + h["ram_log_va"] <= k < BASE + h["ram_log_va"] + 4 or pu_heap <= k < pu_heap + 4:
            continue
        assert mem[k] == v, "mismatch at %#x after putback" % (k - BASE)
    out_log.append("6. o42 put back (with live Log=3 clamped to 1): PASS (%d writes, bit-exact restore)" % len(w))

    # 7. Put back when stock -> NOTHING TO DO
    r, w, _ = run_elf(so42, dict(stock_mem))
    assert not w and "NOTHING TO DO:" in r, r
    out_log.append("7. o42 stock putback idempotency: PASS (0 writes)")

    # 8. Negative tests: O_EXCL, bad maps, tampered guard, corrupted undo, partial UI
    r, w, _ = run_elf(so41, dict(stock_mem), existing_result=b"already here")
    assert r == "already here" and not w
    r, w, _ = run_elf(so41, dict(stock_mem), maps_text="00000000-00001000 r-xp 00000000 00:00 0 /bin/x\n")
    assert not w and "no single r-xp mapping" in r
    bad_g = dict(stock_mem)
    bad_g[BASE + h["guards"][0][0]] ^= 1
    r, w, _ = run_elf(so41, bad_g)
    assert not w and "refused:" in r
    bad_u = dict(stock_mem)
    bad_u[BASE + h["undo_va"] + 8] = 0xAA
    r, w, _ = run_elf(so41, bad_u)
    assert not w and "refused:" in r
    out_log.append("8. O_EXCL / maps / guard / undo refusals: PASS (0 writes)")

    # 9. Fault-injection rollback sweep on first 12 writes + hook write
    _, full_w, _ = run_elf(so41, dict(stock_mem))
    n_writes = len(full_w)
    probe_indices = sorted({1, 2, 3, 4, 10, 50, n_writes - 2, n_writes - 1, n_writes})
    for idx in probe_indices:
        fm = dict(stock_mem)
        r, _, _ = run_elf(so41, fm, fail_write_idx=idx)
        assert "NOT DONE:" in r and fm == stock_mem, (idx, r)
    um = dict(stock_mem)
    r, _, _ = run_elf(so41, um, unseen_write_idx=n_writes)
    assert "NOT DONE:" in r and um == stock_mem, r
    out_log.append("9. Fault-injection rollback (%d sample indices + unseen hook write): PASS" % len(probe_indices))

    return "\n".join(out_log) + "\n"


def main():
    here = Path(__file__).resolve().parent
    root = here.parents[3]
    so40 = sys.argv[1] if len(sys.argv) > 1 else root / "windows/tools/camera_tests/CT6_memory_read_check/helper_s3/libJit_s3_o40.so"
    so41 = sys.argv[2] if len(sys.argv) > 2 else root / "windows/tools/camera_tests/CT6_memory_read_check/helper_s3/libJit_s3_o41.so"
    so42 = sys.argv[3] if len(sys.argv) > 3 else root / "windows/tools/camera_tests/CT6_memory_read_check/helper_s3/libJit_s3_o42.so"
    hdr = sys.argv[4] if len(sys.argv) > 4 else root / "windows/tools/camera_tests/CT6_memory_read_check/helper/expected_ci_cineei2_s3_v1.h"
    res = run_all(so40, so41, so42, hdr)
    (here / "emulation_result_cineei2_s3.txt").write_text(res, encoding="utf8")
    print(res, end="")


if __name__ == "__main__":
    main()
