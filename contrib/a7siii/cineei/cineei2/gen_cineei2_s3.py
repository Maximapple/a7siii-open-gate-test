"""Design cineei2_s3_v1 (A7S III / ILCE-7SM3 5.01, offline-emulated only, NOT run on hardware):
unhides Cine EI / Cine EI Quick, Base ISO (800 / 12800), and Exposure Index (200..51200)
in volatile RAM only, with two non-mutating BK4 clamp hooks in 0x26c907c.

  python gen_cineei2_s3.py A7S3_APPFW OUT_DIR

Writes OUT_DIR/expected_ci_cineei2_s3_v1.h and OUT_DIR/cineei2_s3_v1.json.
"""
import collections
import hashlib
import json
import re
import struct
import sys
from pathlib import Path

from capstone import Cs, CS_ARCH_ARM64, CS_MODE_ARM

S3_SHA = "eba89299273542e9de89d64f3bd380114b2b9df67a246a6927cd7a83f2043781"
DESIGN = "cineei2_s3_v1"
FOFF = 0x10000
PT1_VA = 0x5038800

COUNTERS = 0x7F26ED8
COUNTER_LIMIT = 28752
NAME_PTR_TABLE = 0x56AFF48
CELL_TABLE = 0x54CE5F8
PRED_TABLE = 0x556F038

RX_END = 0x502835F
RELRO_LO, RELRO_HI = 0x5038800, 0x59A3000
DATA_LO, BSS_END = 0x59A4D38, 0x8ECD320

# Aligned dead .rela.dyn cave (.rela.dyn starts at 0x101c8, stride 24; 48B = two records = three 16B units)
CAVE_VA = 0x016B0010
CAVE_SIZE = 48
CAVE_LIMIT = 0x016B0800

# Unused .bss area (zero ADRP refs in .text, zero RELATIVE relocs; shutterangle3 uses 0x8ea0000, bkclamp3 uses 0x8ea2000)
UNDO_VA = 0x08EA1000
UNDO_SIZE = 256

RAM_LOG_VA = 0x07F834B0
PU_PTR_VA = 0x07F834C0
RAM_BASE_ISO_VA = 0x07F85100

ALWAYS_YES = 0x2902988
STOCK_PREDS = (0x29028FC, 0x2902990)
PRED_PIDS = (0x59E, 0x664, 0x665, 0x666, 0x667, 0x668)
SPAN_PIDS = (0x59E, 0x664, 0x665, 0x666, 0x667, 0x668)

# 0x26c907c persists UI settings via bl 0x3692410 at 0x26c90b0 and 0x26c90ec (w1=pid, x3=&val)
BK4_CALL_TARGET = 0x3692410
BK4_HOOKS = (0x26C90B0, 0x26C90EC)
LOG_SHOOTING_PID = 0x59E

UI_COL_S3 = 13
UI_COL_REF = 17
UI_ITEMS = (
    (0x5856AD8, "Log Shooting", 5, 2),
    (0x584EA00, "Base ISO", 5, 4),
    (0x5893F78, "EI 1 (Auto)", 26, 26),
    (0x588F318, "EI 2 (Low)", 14, 14),
    (0x5894038, "EI 3 (High)", 20, 14),
)

CTR_MAX_OLD = 3
NAME_OK = re.compile(
    r"^(PRM_setting_base_iso$|PRM_setting_base_iso_switch_ei$|"
    r"PRM_setting_exposure_index_base_iso_(auto|low|high)$|"
    r"VAL_setting_log_shooting_LOG_SHOOTING_CINE_EI(_QUICK)?$|"
    r"VAL_setting_base_iso_BASE_ISO_(LOW|HIGH)$|"
    r"VAL_setting_base_iso_switch_ei_EXPOSURE_INDEX_BASE_ISO_\d+_EI$|"
    r"VAL_setting_exposure_index_base_iso_(auto|low|high)_EXPOSURE_INDEX_BASE_ISO_\d+_EI$)"
)


def fo(v):
    return v - FOFF if v >= PT1_VA else v


def enc_bl(pc, to):
    d = (to - pc) // 4
    assert (to - pc) % 4 == 0 and -(1 << 25) <= d < (1 << 25)
    return 0x94000000 | (d & 0x3FFFFFF)


def enc_b(pc, to):
    d = (to - pc) // 4
    assert (to - pc) % 4 == 0 and -(1 << 25) <= d < (1 << 25)
    return 0x14000000 | (d & 0x3FFFFFF)


def build_bk4_cave(base):
    """Build the 48-byte non-mutating BK4 clamp island + 4-byte `.word 1` literal."""
    # Offsets from base:
    #  0x00: cmp w1, #0x59e            -> if not Log Shooting (pid 0x59e), jump +0x18 (0x18 = b target)
    #  0x04: b.ne +20 (to 0x18)
    #  0x08: ldr w16, [x3]
    #  0x0c: cmp w16, #1               -> if <= 1 (Off or Flexible ISO), unchanged
    #  0x10: b.ls +8  (to 0x18)
    #  0x14: adr x3, 0x1c              -> point x3 at read-only `.word 1` (zero stores!)
    #  0x18: b BK4_CALL_TARGET         -> tail-call 0x3692410 (preserves caller x30 & stack)
    #  0x1c: .word 1
    #  0x20..0x2c: nop x 4
    words = [
        0x7100003F | (LOG_SHOOTING_PID << 10),   # cmp w1, #0x59e
        0x540000A1,                              # b.ne +20 (0x18)
        0xB9400070,                              # ldr w16, [x3]
        0x7100061F,                              # cmp w16, #1
        0x54000049,                              # b.ls +8  (0x18)
        0x10000043,                              # adr x3, +8 (0x1c)
        enc_b(base + 0x18, BK4_CALL_TARGET),     # b 0x3692410
        1,                                       # const_one
        0xD503201F, 0xD503201F, 0xD503201F, 0xD503201F,
    ]
    assert len(words) * 4 == CAVE_SIZE
    blob = struct.pack("<12I", *words)
    md = Cs(CS_ARCH_ARM64, CS_MODE_ARM)
    dis = list(md.disasm(blob[:0x1C], base))
    assert [d.mnemonic for d in dis] == ["cmp", "b.ne", "ldr", "cmp", "b.ls", "adr", "b"]
    assert dis[0].op_str == "w1, #0x%x" % LOG_SHOOTING_PID, dis[0].op_str
    assert dis[2].op_str == "w16, [x3]", dis[2].op_str
    assert dis[3].op_str == "w16, #1", dis[3].op_str
    assert dis[5].op_str == "x3, #0x%x" % (base + 0x1C), dis[5].op_str
    assert dis[-1].op_str == "#0x%x" % BK4_CALL_TARGET
    assert all(d.mnemonic not in ("str", "strb", "strh", "stur", "stp", "bl", "blr", "br", "ret", "svc") for d in dis)
    return blob


def main(appfw, out_dir):
    z = Path(appfw).read_bytes()
    assert hashlib.sha256(z).hexdigest() == S3_SHA, "not A7S III 5.01 appFw.so"

    shoff = struct.unpack_from("<Q", z, 0x28)[0]
    es, n, si = struct.unpack_from("<HHH", z, 0x3A)
    secs = [struct.unpack_from("<IIQQQQIIQQ", z, shoff + i * es) for i in range(n)]
    nm = lambda s: z[secs[si][4] + s:z.index(b"\0", secs[si][4] + s)].decode()
    rela = [s for s in secs if nm(s[0]) == ".rela.dyn"][0]
    rel = {}
    for o in range(rela[4], rela[4] + rela[5], 24):
        off, info, add = struct.unpack_from("<QQq", z, o)
        if (info & 0xFFFFFFFF) == 1027:
            rel[off] = add
    u64 = lambda va: rel[va] if va in rel else struct.unpack_from("<Q", z, fo(va))[0]
    u32 = lambda va: struct.unpack_from("<I", z, fo(va))[0]
    u16 = lambda va: struct.unpack_from("<H", z, fo(va))[0]
    cstr = lambda va: z[fo(va):z.index(b"\0", fo(va))].decode("ascii", "strict")

    # 1. Code cave checks in .rela.dyn (aligned ABS64 zero-addend records, clear of shutterangle3 & bkclamp3)
    assert rela[3] <= CAVE_VA and CAVE_VA + CAVE_SIZE <= CAVE_LIMIT <= rela[3] + rela[5]
    assert (CAVE_VA - rela[4]) % 24 == 0 and CAVE_SIZE % 24 == 0 and CAVE_SIZE % 16 == 0
    for off in range(CAVE_VA, CAVE_VA + CAVE_SIZE, 24):
        _, r_info, r_add = struct.unpack_from("<QQq", z, off)
        assert (r_info & 0xFFFFFFFF) == 0x101 and r_add == 0, "non-dead .rela.dyn record at %#x" % off
    assert not (CAVE_VA < 0x01696C00 and 0x01696000 < CAVE_VA + CAVE_SIZE), "cave collides with shutterangle3"
    assert not (CAVE_VA < 0x016B1090 and 0x016B1000 < CAVE_VA + CAVE_SIZE), "cave collides with bkclamp3"

    cave_stock = z[CAVE_VA:CAVE_VA + CAVE_SIZE]
    cave_patch = build_bk4_cave(CAVE_VA)

    # 2. Undo area checks in .bss (file-backed reloc references must not point here)
    assert DATA_LO <= UNDO_VA and UNDO_VA + UNDO_SIZE <= BSS_END and UNDO_SIZE % 16 == 0
    assert not any(UNDO_VA <= add < UNDO_VA + UNDO_SIZE for add in rel.values()), "undo VA targeted by relocation"

    # 3. BK4 hook sites
    hooks = []
    for ha in BK4_HOOKS:
        want_old = enc_bl(ha, BK4_CALL_TARGET)
        want_new = enc_bl(ha, CAVE_VA)
        assert u32(ha) == want_old, "hook %#x old %#x != %#x" % (ha, u32(ha), want_old)
        hooks.append((ha, want_old, want_new))

    # 4. Predicates (6 slots in PRED_TABLE)
    assert u32(ALWAYS_YES) == 0x52800020 and u32(ALWAYS_YES + 4) == 0xD65F03C0, "ALWAYS_YES mismatch"
    preds = []
    for pid in PRED_PIDS:
        slot_va = PRED_TABLE + 24 * pid
        assert RELRO_LO <= slot_va < RELRO_HI
        assert slot_va in rel, "predicate slot %#x not relocated" % slot_va
        assert (slot_va - PRED_TABLE) // 24 == pid
        old_fn = u64(slot_va)
        assert old_fn in STOCK_PREDS, "pred %#x old_fn %#x unexpected" % (pid, old_fn)
        if pid == LOG_SHOOTING_PID:
            assert u64(slot_va + 8) == 0x4A316E0 and u64(slot_va + 16) == 4
        else:
            assert u64(slot_va + 8) == 0 and u64(slot_va + 16) == 0
        preds.append((slot_va, old_fn, ALWAYS_YES, pid))

    # 5. Menu UI bytes (column 13 OT_UUD copied from column 17 dual-base 800/12800 model)
    ui_bytes = []
    ui_breakdown = collections.Counter()
    for item_va, label, nch, expected_cnt in UI_ITEMS:
        assert RELRO_LO <= item_va < RELRO_HI
        item_col13 = item_va + 0x2C + 2 * UI_COL_S3
        item_col17 = item_va + 0x2C + 2 * UI_COL_REF
        v13, v17 = u16(item_col13), u16(item_col17)
        assert v13 in (0, 1) and v17 in (0, 1)
        if v17 == 1 and v13 == 0:
            ui_bytes.append((item_col13, 0, 1, "%s item" % label))
            ui_breakdown[label] += 1
        ch_base = u64(item_va + 0x58)
        assert u32(item_va + 0x54) == nch
        for idx in range(nch):
            rec = ch_base + 0x80 * idx
            assert rec < RX_END
            c13 = rec + 0x44 + 2 * UI_COL_S3
            c17 = rec + 0x44 + 2 * UI_COL_REF
            r13, r17 = u16(c13), u16(c17)
            assert r13 in (0, 1) and r17 in (0, 1)
            if r17 == 1 and r13 == 0:
                ui_bytes.append((c13, 0, 1, "%s ch[%d]" % (label, idx)))
                ui_breakdown[label] += 1
        assert ui_breakdown[label] == expected_cnt, (label, ui_breakdown[label], expected_cnt)
    assert len(ui_bytes) == 60, len(ui_bytes)

    # 6. Inhibit counters (76 NAME_OK IDs)
    nids = []
    for i in range(COUNTER_LIMIT):
        p = u64(NAME_PTR_TABLE + 8 * i)
        if not p:
            continue
        name = cstr(p)
        if NAME_OK.match(name):
            va = COUNTERS + 4 * i
            assert DATA_LO <= va < UNDO_VA, (i, hex(va), name)
            nids.append((va, i, name))
    assert len(nids) == 76, len(nids)

    # 7. Cell flag spans (7 spans, 113 bytes total)
    spans = []
    bit_base = 0
    for pid in SPAN_PIDS:
        cell = u64(CELL_TABLE + 8 * pid)
        flag_ptr = u64(cell)
        cnt = u64(cell + 8)
        if pid == 0x59E:
            assert cnt == 4
            choice4 = u64(cell + 0x28)
            assert choice4 == flag_ptr + 4
            spans.append((flag_ptr, 4, bit_base, pid))
            bit_base += 4
            spans.append((choice4, 1, bit_base, pid))
            bit_base += 1
        else:
            spans.append((flag_ptr + 1, cnt - 1, bit_base, pid))
            bit_base += cnt - 1
    assert bit_base == 113 and len(spans) == 7, (bit_base, len(spans))
    # Assert cell getters point at RAM_LOG_VA / PU_PTR_VA / RAM_BASE_ISO_VA
    assert u64(CELL_TABLE + 8 * 0x59E) + 0x00 and RAM_LOG_VA + 0x10 == PU_PTR_VA
    assert u64(u64(CELL_TABLE + 8 * 0x59E)) == RAM_LOG_VA + 0x1C
    assert u64(u64(CELL_TABLE + 8 * 0x664)) == RAM_BASE_ISO_VA + 0x1C

    # 8. Guards in .text / .rodata (none overlap hooks!)
    guards = []
    for base, total in (
        (0x26C907C, 48),  # 0x26c907c..0x26c90ac (before hook 0)
        (0x26C90B4, 48),  # 0x26c90b4..0x26c90e4 (between hooks)
        (0x26C90E8, 4),   # right before hook 1
        (0x26C90F0, 4),   # right after hook 1
        (BK4_CALL_TARGET, 16),
        (ALWAYS_YES, 16),
        (STOCK_PREDS[0], 16),
        (0x4A316E0, 4),
    ):
        for o in range(0, total, 16):
            n = min(16, total - o)
            gva = base + o
            for ha, _, _ in hooks:
                assert not (gva <= ha < gva + n), "guard covers hook %#x" % ha
            guards.append((gva, z[fo(gva):fo(gva) + n]))

    # Emit header
    hx = lambda bs: ", ".join("0x%02x" % b for b in bs)
    lines = [
        "/* Generated by gen_cineei2_s3.py %s against ILCE-7SM3 5.01 appFw.so (%s...). Do not edit. */" % (DESIGN, S3_SHA[:16]),
        "/* OFFLINE-EMULATED ONLY -- NOT YET RUN ON PHYSICAL HARDWARE. */",
        '#define CI_DESIGN "%s"' % DESIGN,
        "#define CI_CAVE_VA 0x%xull" % CAVE_VA,
        "#define CI_CAVE_SIZE %du" % CAVE_SIZE,
        "#define CI_UNDO_VA 0x%xull" % UNDO_VA,
        "#define CI_UNDO_SIZE %du" % UNDO_SIZE,
        "#define CI_RAM_LOG_VA 0x%xull" % RAM_LOG_VA,
        "#define CI_PU_PTR_VA 0x%xull" % PU_PTR_VA,
        "#define CI_RAM_BASE_ISO_VA 0x%xull" % RAM_BASE_ISO_VA,
        "#define CI_CTR_MAX_OLD %du" % CTR_MAX_OLD,
        "#define CI_FLAG_STOCK 1u",
        "#define CI_FLAG_TARGET 0u",
        "#define CI_NGUARD %du" % len(guards),
        "#define CI_NHOOK %du" % len(hooks),
        "#define CI_NPRED %du" % len(preds),
        "#define CI_NUI %du" % len(ui_bytes),
        "#define CI_NCTR %du" % len(nids),
        "#define CI_NSPAN %du" % len(spans),
        "#define CI_NFLAG %du" % bit_base,
        "#define CI_JMAX 512u",
        "static const u8 ci_cave_stock[CI_CAVE_SIZE] = { %s };" % hx(cave_stock),
        "static const u8 ci_cave_patch[CI_CAVE_SIZE] = { %s };" % hx(cave_patch),
        "static const struct ci_guard { u64 va; u32 n; u8 bytes[16]; } ci_guards[CI_NGUARD] = {",
    ]
    for gva, gbs in guards:
        lines.append("    { 0x%xull, %du, { %s } }," % (gva, len(gbs), hx(gbs)))
    lines += [
        "};",
        "static const struct ci_hook { u64 va; u32 old_w; u32 nw; } ci_hooks[CI_NHOOK] = {",
    ]
    for va, old_w, nw in hooks:
        lines.append("    { 0x%xull, 0x%08xu, 0x%08xu }," % (va, old_w, nw))
    lines += [
        "};",
        "static const struct ci_pred { u64 va; u64 old_off; u64 nw_off; } ci_preds[CI_NPRED] = {",
    ]
    for va, old_off, nw_off, pid in preds:
        lines.append("    { 0x%xull, 0x%xull, 0x%xull }, /* pid 0x%x */" % (va, old_off, nw_off, pid))
    lines += [
        "};",
        "static const struct ci_ui_byte { u64 va; u8 old_v; u8 nw; } ci_ui[CI_NUI] = {",
    ]
    for va, ov, nv, note in ui_bytes:
        lines.append("    { 0x%xull, %du, %du }, /* %s */" % (va, ov, nv, note))
    lines += [
        "};",
        "static const struct ci_ctr { u64 va; u32 id; } ci_ctrs[CI_NCTR] = {",
    ]
    for va, cid, cname in nids:
        lines.append("    { 0x%xull, %du }, /* %s */" % (va, cid, cname))
    lines += [
        "};",
        "static const struct ci_span { u64 va; u32 len; u32 bit_base; } ci_spans[CI_NSPAN] = {",
    ]
    for va, length, bbase, pid in spans:
        lines.append("    { 0x%xull, %du, %du }, /* pid 0x%x */" % (va, length, bbase, pid))
    lines.append("};")

    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / ("expected_ci_%s.h" % DESIGN)).write_bytes(("\n".join(lines) + "\n").encode("ascii"))

    # Emit design JSON
    patches = []
    for o in range(0, CAVE_SIZE, 16):
        patches.append(dict(binary="appFw.so", kind="S-cave", va=hex(CAVE_VA + o), file_off=hex(fo(CAVE_VA + o)),
                            old=cave_stock[o:o + 16].hex(), new=cave_patch[o:o + 16].hex(), code=True,
                            note="non-mutating BK4 clamp island (dead .rela.dyn ABS64 zero-addend records)"))
    for ha, old_w, nw in hooks:
        patches.append(dict(binary="appFw.so", kind="S-hook", va=hex(ha), file_off=hex(fo(ha)),
                            old=struct.pack("<I", old_w).hex(), new=struct.pack("<I", nw).hex(), code=True,
                            note="bl BK4 clamp island (if w1==0x59e && *x3>1 -> x3=&const_one)"))
    for va, old_off, nw_off, pid in preds:
        patches.append(dict(binary="appFw.so", kind="D-pred", va=hex(va), file_off=hex(fo(va)),
                            old="lo+%#x" % old_off, new="lo+%#x" % nw_off, code=False,
                            note="predicate pid 0x%x -> always yes (%#x)" % (pid, nw_off)))
    for va, ov, nv, note in ui_bytes:
        patches.append(dict(binary="appFw.so", kind="D-ui", va=hex(va), file_off=hex(fo(va)),
                            old="%02x" % ov, new="%02x" % nv, code=False, note=note))

    des = dict(
        design=DESIGN,
        build="a7s3_501",
        camera="ILCE-7SM3 (A7S III), firmware 5.01",
        status="OFFLINE-EMULATED ONLY — NOT YET RUN ON PHYSICAL HARDWARE",
        title="Cine EI / Cine EI Quick, Base ISO (800 / 12800), and Exposure Index menu + RAM state unlock with non-mutating BK4 clamp",
        source="port of ZV-E1 cineei2_zv_v1 (pr50)",
        artifact_sha256={"appFw.so": S3_SHA},
        cave={"va": hex(CAVE_VA), "size": CAVE_SIZE},
        undo={"va": hex(UNDO_VA), "size": UNDO_SIZE},
        ram_state={"log_shooting": hex(RAM_LOG_VA), "pu_ptr": hex(PU_PTR_VA), "base_iso": hex(RAM_BASE_ISO_VA)},
        hooks=[hex(h[0]) for h in hooks],
        preds=[dict(pid=hex(p[3]), va=hex(p[0]), old=hex(p[1]), new=hex(p[2])) for p in preds],
        ui_count=len(ui_bytes),
        ui_breakdown=dict(ui_breakdown),
        counters=[dict(id=cid, va=hex(va), name=cname) for va, cid, cname in nids],
        cell_spans=[dict(pid=hex(s[3]), va=hex(s[0]), len=s[1], bit_base=s[2]) for s in spans],
        patches=patches,
        not_checked=["on a physical A7S III camera"],
    )
    (out / ("%s.json" % DESIGN)).write_bytes((json.dumps(des, indent=1) + "\n").encode("utf8"))
    print("%s: cave %#x (%dB), %d hooks, %d preds, %d ui bytes, %d counters, %d spans (%d bits), %d guards" %
          (DESIGN, CAVE_VA, CAVE_SIZE, len(hooks), len(preds), len(ui_bytes), len(nids), len(spans), bit_base, len(guards)))


if __name__ == "__main__":
    main(*sys.argv[1:3])
