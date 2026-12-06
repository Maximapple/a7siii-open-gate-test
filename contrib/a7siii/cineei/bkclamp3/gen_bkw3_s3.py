"""Design bkclamp3_s3_v1 (A7S III / ILCE-7SM3 5.01, offline-emulated only, NOT run on hardware):
Backup-only clamp for BKID_APP_SETTING_LOG_SHOOTING (0x02cf1020 / 0x02cf1021).

  python gen_bkw3_s3.py A7S3_APPFW OUT_DIR

Writes OUT_DIR/expected_pb_bkclamp3_s3_v1.h and OUT_DIR/bkclamp3_s3_v1.json.

BEHAVIOUR: hooks the first instruction of Backup_write PLT stub 0x16d9100 (writes x14..x17 + NZCV, no stack,
no call). When w1 is 0x02cf1020 / 0x02cf1021, x2 is non-null, the low byte of the payload is 2 (Cine EI Quick)
or 3 (Cine EI), AND LR matches one of the two Log Shooting Backup callers (appFw.so + 0x301ee7c worker via
wrapper 0x35b5d90; appFw.so + 0x35b5d54 Backup thread), copies the 8-byte payload into a private 8-byte slot in
unused .bss (0x08ea2000 / 0x08ea2008) with the low byte replaced by 1 (Flexible ISO) and redirects x2 to that
slot. The caller buffer and live Cine EI RAM state are never written.
"""
import hashlib
import json
import struct
import sys
from pathlib import Path

from capstone import Cs, CS_ARCH_ARM64, CS_MODE_ARM

S3_SHA = "eba89299273542e9de89d64f3bd380114b2b9df67a246a6927cd7a83f2043781"
DESIGN = "bkclamp3_s3_v1"

STUB = 0x16D9100
STUB_GOT = 0x59A3E60
STUB_PAGE = 0x59A3000
GOT_LO12 = 0xE60

THREAD_COPY = 0x35B5D04
THREAD_TAIL = 0x35B5D40
THREAD_CALL = 0x35B5D50
THREAD_RET = 0x35B5D54
WRAPPER = 0x35B5D90
WRAPPER_TAIL = 0x35B5D9C
WORKER_RET = 0x301EE7C

BKID_A = 0x02CF1020
BKID_B = 0x02CF1021
DIRECT_SITES = (
    0x35B5EF8, 0x35B603C, 0x35B6050, 0x35B60AC, 0x35B6108,
    0x35B653C, 0x35B65F4, 0x35B6CF4, 0x35B6D08, 0x35B6D1C,
    0x35B6D64, 0x35B6D78, 0x35B79F0, 0x35B7D18,
)

# Clean dead .rela.dyn ABS64 cave (aligned to .rela.dyn start 0x101c8, size 144 = 6 records; clear of shutterangle3 & cineei2)
CAVE_START = 0x016B1000
CAVE_SIZE = 144

# Private 16-byte slot pair in clean unused .bss page 0x08ea2000 (shutterangle3 uses 0x08ea0000, cineei2 undo 0x08ea1000)
PAGE = 0x08EA2000
SLOT_A = 0x000
SLOT_B = 0x008

CC_EQ, CC_NE, CC_HS = 0, 1, 2
MOVZ_W15 = 0x52800000 | (0x1020 << 5) | 15         # mov w15, #0x1020
MOVK_W15 = 0x72A00000 | (0x2CF << 5) | 15          # movk w15, #0x2cf, lsl #16 -> 0x02cf1020
SUB_W14 = 0x4B000000 | (15 << 16) | (1 << 5) | 14  # sub w14, w1, w15
CMP_W14_2 = 0x71000800 | (14 << 5) | 31            # cmp w14, #2
SUB_W14_2 = 0x51000800 | (14 << 5) | 14            # sub w14, w14, #2

WANT_MNEM = [
    "mov", "movk", "sub", "cmp", "b.hs", "cbz", "ldrb", "sub", "cmp", "b.hs",
    "adr", "mov", "movk", "sub", "sub", "mov", "movk", "cmp", "b.eq",
    "mov", "movk", "cmp", "b.ne", "adrp", "add", "b", "adrp", "add",
    "ldr", "lsr", "lsl", "orr", "str", "mov", "adrp", "b",
]


def u32(z, a):
    return struct.unpack_from("<I", z, a)[0]


def hx(b):
    return ", ".join("0x%02x" % x for x in b)


def adrp(rd, pc, page):
    assert page % 0x1000 == 0
    imm = (page >> 12) - (pc >> 12)
    assert -(1 << 20) <= imm < (1 << 20)
    return 0x90000000 | ((imm & 3) << 29) | (((imm >> 2) & 0x7FFFF) << 5) | rd


def adr(rd, pc, to):
    d = to - pc
    assert -(1 << 20) <= d < (1 << 20)
    return 0x10000000 | ((d & 3) << 29) | (((d >> 2) & 0x7FFFF) << 5) | rd


def b(pc, to):
    d = (to - pc) // 4
    assert (to - pc) % 4 == 0 and -(1 << 25) <= d < (1 << 25)
    return 0x14000000 | (d & 0x3FFFFFF)


def bcond(pc, to, cond):
    d = (to - pc) // 4
    assert (to - pc) % 4 == 0 and -(1 << 18) <= d < (1 << 18)
    return 0x54000000 | ((d & 0x7FFFF) << 5) | cond


def cbz(rt, pc, to):
    d = (to - pc) // 4
    assert (to - pc) % 4 == 0 and -(1 << 18) <= d < (1 << 18)
    return 0xB4000000 | ((d & 0x7FFFF) << 5) | rt


def ldr_x(rt, rn, off):
    assert off % 8 == 0 and 0 <= off < 0x8000
    return 0xF9400000 | ((off // 8) << 10) | (rn << 5) | rt


def str_x(rt, rn, off):
    assert off % 8 == 0 and 0 <= off < 0x8000
    return 0xF9000000 | ((off // 8) << 10) | (rn << 5) | rt


def ldrb_w(rt, rn):
    return 0x39400000 | (rn << 5) | rt


def movz_w(rd, imm):
    assert 0 <= imm < 0x10000
    return 0x52800000 | (imm << 5) | rd


def movk_w16(rd, imm):
    assert 0 <= imm < 0x10000
    return 0x72A00000 | (imm << 5) | rd


def island_clamp3(base):
    w, fix = [], {}
    pc = lambda: base + 4 * len(w)

    def br(name, cond, rt=None):
        fix[len(w)] = (name, cond, rt)
        w.append(0)

    w.append(MOVZ_W15)
    w.append(MOVK_W15)
    w.append(SUB_W14)
    w.append(CMP_W14_2)
    br("END", CC_HS)
    br("END", None, 2)
    w.append(ldrb_w(14, 2))
    w.append(SUB_W14_2)
    w.append(CMP_W14_2)
    br("END", CC_HS)
    link = base + 4 * len(w)
    w.append(adr(15, pc(), pc()))
    w.append(movz_w(17, link & 0xFFFF))
    w.append(movk_w16(17, link >> 16))
    w.append(0xCB000000 | (17 << 16) | (15 << 5) | 15)    # sub x15, x15, x17 (= appFw.so lo)
    w.append(0xCB000000 | (15 << 16) | (30 << 5) | 14)    # sub x14, x30, x15 (= lr - lo)
    w.append(movz_w(17, WORKER_RET & 0xFFFF))
    w.append(movk_w16(17, WORKER_RET >> 16))
    w.append(0xEB00001F | (17 << 16) | (14 << 5))         # cmp x14, x17
    br("SLOTA", CC_EQ)
    w.append(movz_w(17, THREAD_RET & 0xFFFF))
    w.append(movk_w16(17, THREAD_RET >> 16))
    w.append(0xEB00001F | (17 << 16) | (14 << 5))
    br("END", CC_NE)
    w.append(adrp(16, pc(), PAGE))
    w.append(0x91000000 | (SLOT_B << 10) | (16 << 5) | 16)
    br("COPY", None)
    lab = {"SLOTA": len(w)}
    w.append(adrp(16, pc(), PAGE))
    w.append(0x91000000 | (SLOT_A << 10) | (16 << 5) | 16)
    lab["COPY"] = len(w)
    w.append(ldr_x(14, 2, 0))
    w.append(0xD340FC00 | (8 << 16) | (14 << 5) | 14)     # lsr x14, x14, #8
    w.append(0xD3400000 | (56 << 16) | (55 << 10) | (14 << 5) | 14)  # lsl x14, x14, #8
    w.append(0xB2400000 | (14 << 5) | 14)                 # orr x14, x14, #1
    w.append(str_x(14, 16, 0))
    w.append(0xAA1003E2)                                  # mov x2, x16
    lab["END"] = len(w)
    w.append(adrp(16, pc(), STUB_PAGE))
    w.append(b(pc(), STUB + 4))
    for k, (name, cond, rt) in fix.items():
        to = base + 4 * lab[name]
        if name == "COPY" and cond is None and rt is None:
            w[k] = b(base + 4 * k, to)
        elif rt is not None:
            w[k] = cbz(rt, base + 4 * k, to)
        else:
            w[k] = bcond(base + 4 * k, to, cond)
    assert len(w) == 36
    return w


def check_funnel(z):
    W = lambda a: u32(z, a)
    assert W(STUB) == adrp(16, STUB, STUB_PAGE), "stub word 0 mismatch: %#x" % W(STUB)
    assert W(STUB + 4) == (0xF9400000 | ((GOT_LO12 // 8) << 10) | (16 << 5) | 17)
    assert W(STUB + 8) == (0x91000000 | (GOT_LO12 << 10) | (16 << 5) | 16)
    assert W(STUB + 12) == 0xD61F0220

    shoff = struct.unpack_from("<Q", z, 0x28)[0]
    es, n, si = struct.unpack_from("<HHH", z, 0x3A)
    secs = [struct.unpack_from("<IIQQQQIIQQ", z, shoff + i * es) for i in range(n)]
    nm = lambda s: z[secs[si][4] + s:z.index(b"\0", secs[si][4] + s)].decode()
    by = {nm(s[0]): s for s in secs}
    dsym, dstr = by[".dynsym"], by[".dynstr"]
    slot_sym = None
    for rn in (".rela.plt", ".rela.dyn"):
        r = by[rn]
        for k in range(r[5] // 24):
            off, info, add = struct.unpack_from("<QQq", z, r[4] + 24 * k)
            if off == STUB_GOT and (info & 0xFFFFFFFF) in (0x402, 0x401):
                p = dstr[4] + struct.unpack_from("<I", z, dsym[4] + (info >> 32) * 24)[0]
                slot_sym = z[p:z.index(b"\0", p)].decode()
    assert slot_sym == "Backup_write", "GOT %#x resolves to %r" % (STUB_GOT, slot_sym)

    text = by[".text"]
    calls, tails = [], []
    for off in range(text[3], text[3] + text[5], 4):
        w = W(off)
        if w >> 26 in (0b100101, 0b000101) and off + ((((w & 0x3FFFFFF) ^ 0x2000000) - 0x2000000) * 4) == STUB:
            (calls if w >> 26 == 0b100101 else tails).append(off)
    assert calls == sorted((THREAD_CALL,) + DIRECT_SITES), [hex(a) for a in calls]
    assert tails == [WRAPPER_TAIL], [hex(a) for a in tails]
    assert [W(WRAPPER + 4 * k) for k in range(4)] == [0xAA0103E2, 0x2A0003E1, 0x53107C00, b(WRAPPER_TAIL, STUB)]
    tail = [W(THREAD_TAIL + 4 * k) for k in range(5)]
    assert tail == [0x910143A2, 0xB85E0C41, 0x91002042, 0x53107C20, b(THREAD_CALL, STUB) | 0x80000000]
    assert [W(THREAD_COPY + 4 * k) for k in range(3)] == [0xA9401424, 0xD1004042, 0xA90317A4]
    for site in DIRECT_SITES:
        vals = {}
        for a in range(site - 44, site, 4):
            w = W(a)
            for reg in (1, 20):
                if (w & 0xFFE0001F) == 0x52800000 | reg:
                    vals[reg] = (w >> 5) & 0xFFFF
                elif (w & 0xFFE0001F) == 0x72A00000 | reg and reg in vals:
                    vals[reg] = vals[reg] | (((w >> 5) & 0xFFFF) << 16)
        ids = [v for v in vals.values() if v > 0xFFFF]
        assert not any(v in (BKID_A, BKID_B) for v in ids), "direct site %#x passes Log Shooting BKID" % site
    return len(calls), len(tails), by[".rela.dyn"]


def main(appfw, out_dir):
    z = Path(appfw).read_bytes()
    assert hashlib.sha256(z).hexdigest() == S3_SHA, "not A7S III 5.01 appFw.so"
    ncalls, ntails, rela = check_funnel(z)

    cave = next(a for a in range(CAVE_START, CAVE_START + 0x100, 4) if (a - rela[4]) % 24 == 0)
    assert rela[3] <= cave and cave + CAVE_SIZE <= rela[3] + rela[5]
    assert (cave - rela[4]) % 24 == 0 and CAVE_SIZE % 24 == 0
    assert all(u32(z, cave + 8 + 24 * k) == 0x101 and struct.unpack_from("<q", z, cave + 16 + 24 * k)[0] == 0 for k in range(CAVE_SIZE // 24))
    assert not (cave < 0x016B0030 and 0x016B0010 < cave + CAVE_SIZE), "cave overlaps cineei2"
    assert not (cave < 0x01696C00 and 0x01696000 < cave + CAVE_SIZE), "cave overlaps shutterangle3"

    words = island_clamp3(cave)
    old = z[cave:cave + CAVE_SIZE]
    area = bytearray(old)
    for i, x in enumerate(words):
        area[4 * i:4 * i + 4] = struct.pack("<I", x)

    md = Cs(CS_ARCH_ARM64, CS_MODE_ARM)
    dis = list(md.disasm(bytes(area), cave))
    assert [d.mnemonic for d in dis] == WANT_MNEM
    assert dis[-1].op_str == "#0x%x" % (STUB + 4)
    assert dis[-2].op_str == "x16, #0x%x" % STUB_PAGE
    for d in dis:
        if d.mnemonic not in ("str", "b", "b.hs", "b.eq", "b.ne", "cbz", "cmp"):
            allowed = ("x14", "w14", "x15", "w15", "x16", "w16", "x17", "w17") + (("x2",) if (d.mnemonic == "mov" and d.op_str == "x2, x16") else ())
            assert d.op_str.split(",")[0].strip() in allowed, "%#x %s %s" % (d.address, d.mnemonic, d.op_str)
        assert d.mnemonic not in ("bl", "blr", "br", "ret", "svc", "msr", "mrs", "stp", "ldp")
    stores = [d for d in dis if d.mnemonic == "str"]
    assert len(stores) == 1 and stores[0].op_str == "x14, [x16]"

    sites, patches = [], []
    for o in range(0, CAVE_SIZE, 16):
        n = min(16, CAVE_SIZE - o)
        s, cn = old[o:o + n], bytes(area[o:o + n])
        sites.append((cave + o, n, 1 if s != cn else 0, s, cn if s != cn else b""))
        if s != cn:
            patches.append(dict(binary="appFw.so", kind="S-cave", file_off=hex(cave + o), va=hex(cave + o),
                                old=s.hex(), new=cn.hex(), code=True, note="clamp3 chunk (dead .rela.dyn ABS64 zero-addend records)"))
    hook_new = b(STUB, cave)
    so, sn = z[STUB:STUB + 4], struct.pack("<I", hook_new)
    sites.append((STUB, 4, 1, so, sn))
    patches.append(dict(binary="appFw.so", kind="S-hook", file_off=hex(STUB), va=hex(STUB),
                        old=so.hex(), new=sn.hex(), code=True, note="hook_bkclamp3_backup_write_stub"))

    guards = [
        (0, 16, 0, z[0:16], b""),
        (STUB + 4, 12, 0, z[STUB + 4:STUB + 16], b""),
        (STUB + 16, 16, 0, z[STUB + 16:STUB + 32], b""),
        (THREAD_COPY, 12, 0, z[THREAD_COPY:THREAD_COPY + 12], b""),
        (THREAD_TAIL, 16, 0, z[THREAD_TAIL:THREAD_TAIL + 16], b""),
        (THREAD_CALL, 4, 0, z[THREAD_CALL:THREAD_CALL + 4], b""),
        (WRAPPER, 16, 0, z[WRAPPER:WRAPPER + 16], b""),
    ]
    for gva, gn, _, _, _ in guards:
        assert not (gva <= STUB < gva + gn)
    allsites = guards + sites
    assert len(allsites) <= 256

    h = [
        "/* Generated by gen_bkw3_s3.py %s against ILCE-7SM3 5.01 appFw.so (%s...). Do not edit. */" % (DESIGN, S3_SHA[:16]),
        "/* OFFLINE-EMULATED ONLY -- NOT YET RUN ON PHYSICAL HARDWARE. */",
        '#define PB_DESIGN "%s"' % DESIGN,
        '#define PB_LIB "appFw.so"',
        "#define PB_N_S0 %d" % len(allsites),
        "#define PB_N_DS 0",
        "#define PB_N_PTR 0",
        "#define PB_N_TREE 0",
        "#define PB_MAX 256",
        "static const struct pb_site pb_s0[%d] = {" % len(allsites),
    ]
    h += ["    { 0x%x, %d, %d, { %s }, { %s } }," % (v, n, k, hx(s), hx(cn)) for v, n, k, s, cn in allsites]
    h += [
        "};",
        "static const struct pb_site pb_ds[1] = { { 0, 0, 0, { 0 }, { 0 } } };",
        "static const volatile u32 pb_ds_foff[1] = { 0 };",
        "static const struct pb_ptr pb_ptr[1] = { { 0, 0, 0, 0 } };",
        "static const volatile struct pb_treev pb_trees[1] = { { 0, 0, 0, 0 } };",
        "#define PB_BLOCK_BYTES 8UL",
        "static const u8 pb_block[8] = { 0 };",
    ]
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / ("expected_pb_%s.h" % DESIGN)).write_bytes(("\n".join(h) + "\n").encode("ascii"))

    ram = (PAGE + SLOT_A, PAGE + SLOT_A + 16)
    des = dict(
        design=DESIGN,
        build="a7s3_501",
        camera="ILCE-7SM3 (A7S III), firmware 5.01",
        status="OFFLINE-EMULATED ONLY — NOT YET RUN ON PHYSICAL HARDWARE",
        title="Backup-only clamp for Log Shooting (0x02cf1020/1 -> 1 in private .bss slots 0x08ea2000..0x08ea2010)",
        source="port of ZV-E1 bkclamp3_zv_v1 (pr50)",
        artifact_sha256={"appFw.so": S3_SHA},
        hooks=[hex(STUB)],
        callers=[hex(WORKER_RET), hex(THREAD_RET)],
        slots=[hex(PAGE + SLOT_A), hex(PAGE + SLOT_B)],
        ram=[hex(ram[0]), hex(ram[1])],
        window=[hex(cave), hex(cave + CAVE_SIZE)],
        bkids=[hex(BKID_A), hex(BKID_B)],
        patches=patches,
        not_checked=["on a physical A7S III camera"],
    )
    (out / ("%s.json" % DESIGN)).write_bytes((json.dumps(des, indent=1) + "\n").encode("utf8"))
    print("%s: funnel %d bl + %d b; cave %#x..%#x (%d entries); slots %#x..%#x" %
          (DESIGN, ncalls, ntails, cave, cave + CAVE_SIZE, len(allsites), ram[0], ram[1]))


if __name__ == "__main__":
    main(*sys.argv[1:3])
