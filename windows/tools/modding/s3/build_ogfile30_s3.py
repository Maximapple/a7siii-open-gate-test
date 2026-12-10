#!/usr/bin/env python3
"""Build A7S III 5.01 union encoder designs adding 29.97p (coding-rate code 2) to 23.98p and 25p.

Generates:
  windows/tools/modding/designs/ogfile2560_hs_s_s3_v3.json     (3840x2560, 23.98p/25p/29.97p, --meta)
  windows/tools/modding/designs/ogfile2560_hs_s_s3_v3nm.json   (3840x2560, 23.98p/25p/29.97p, --no-meta)
  windows/tools/modding/designs/ogfilesi2560_s3_v2.json        (3840x2560 XAVC S-I 4K, 23.98p/25p/29.97p)
  windows/tools/modding/designs/ogfile4224_s3_v2.json          (4224x2816, 23.98p/25p/29.97p, --meta)
  windows/tools/modding/designs/ogfile4224nm_s3_v2.json        (4224x2816, 23.98p/25p/29.97p, --no-meta)
  windows/tools/modding/designs/ogfile4224r300_s3_v2.json      (4224x2816, 23.98p/25p/29.97p, --meta --rate300)

Also self-checks that restricting RATES to {5, 3} reproduces the existing v1/v2 designs'
patches bit-for-bit before emitting the 30p union JSONs.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import struct
from pathlib import Path

HERE = Path(__file__).resolve().parent
MOD = HERE.parent
DES = MOD / "designs"
ROOT = HERE.parents[3]
HELPER = ROOT / "windows/tools/camera_tests/CT6_memory_read_check/helper"

# A7S III 5.01 av-cam.bin & libmpr.so table coordinates (verified against firmware binaries)
AVB = 0xFFFFFFC001000000
COMB = 0x2D4408
UNIT_TABLE = 0x38D8C8
DESC = 0x38D968
NDESC = 689
DSIZE = 0x90
PROFILES = ((0x3A5CF8, 373), (0x3BD2F8, 316))
PROFILE_END = 0x3BD2F8 + 316 * 0x100
CLIP = 0x38BBDC
CLIP_8K, CLIP_4K = 3, 23
hx = lambda b: ", ".join(f"0x{x:02x}" for x in b)

W0, H0 = 3840, 2160
UNIT_ROW_2560 = (0x486, 0x474, 0x477, 0x47A)
UNIT_ROW_4224 = (0x477, 0x486, 0x474, 0x47A)

FAMILIES = {
    "hs": {
        "title": "XAVC HS 4K (HEVC)",
        "codec": 0xE,
        "comb_codec": 1,
        "level6": 180,
        "level61": 183,
        "rate_off": 0xAC,
        "level_off": 0x9E,
        "block_rows": 32,
        "raster3": 0x8A,
        "combs": {5: "HEVC 4:2:0 10-bit", 7: "HEVC 4:2:2 10-bit"},
        "groups": {(0, 1): "4:2:0 10-bit", (1, 1): "4:2:2 10-bit"},
        "reference_raster": (5760, 3240),
    },
    "s": {
        "title": "XAVC S 4K (AVC)",
        "codec": 4,
        "comb_codec": 0,
        "level6": 60,
        "level61": 61,
        "rate_off": 0xB0,
        "level_off": 0xA7,
        "block_rows": 16,
        "raster3": 0x8E,
        "combs": {0: "AVC 4:2:0 8-bit", 2: "AVC 4:2:2 10-bit"},
        "groups": {(0, 0): "4:2:0 8-bit", (1, 1): "4:2:2 10-bit"},
        "reference_raster": (7680, 4320),
    },
}

RATES_2 = {5: "23.98p", 3: "25p"}
RATES_3 = {5: "23.98p", 3: "25p", 2: "29.97p"}

# libmpr.so MP4 metadata sites (verified in ogfile2560_hs_s_s3_v2.json & ogfile4224_s3_v1.json)
META_2560 = (
    (0x223CC4, bytes.fromhex("060e8152"), bytes.fromhex("06408152"),
     "MP4 track height, XAVC S 4K / S-I 4K (AVC, sample entry avc1): 2160 -> 2560 (`mov w6, #0x870` -> `mov w6, #0xa00`)"),
    (0x223D10, bytes.fromhex("060e8152"), bytes.fromhex("06408152"),
     "MP4 track height, XAVC HS 4K (HEVC, sample entry hvc1): 2160 -> 2560 (`mov w6, #0x870` -> `mov w6, #0xa00`)"),
)

META_4224 = (
    (0x223CC4, bytes.fromhex("060e8152"), bytes.fromhex("06608152"),
     "MP4 track height, XAVC S 4K (AVC, combs 0, 2): 2160 -> 2816 (`mov w6, #0x870` -> `mov w6, #0xb00`)"),
    (0x223CC8, bytes.fromhex("07e08152"), bytes.fromhex("07108252"),
     "MP4 track width, XAVC S 4K (AVC, combs 0, 2): 3840 -> 4224 (`mov w7, #0xf00` -> `mov w7, #0x1080`)"),
    (0x223D10, bytes.fromhex("060e8152"), bytes.fromhex("06608152"),
     "MP4 track height, XAVC HS 4K (HEVC, combs 5, 7): 2160 -> 2816 (`mov w6, #0x870` -> `mov w6, #0xb00`)"),
    (0x223D14, bytes.fromhex("07e08152"), bytes.fromhex("07108252"),
     "MP4 track width, XAVC HS 4K (HEVC, combs 5, 7): 3840 -> 4224 (`mov w7, #0xf00` -> `mov w7, #0x1080`)"),
    (0x2252A8, bytes.fromhex("01c08352"), bytes.fromhex("01108252"),
     "stsd entry set-up 0x2240cc: its 7680 compare -> 5760, so a 4224/5760-wide entry takes the 8-byte layout"),
    (0x22685C, bytes.fromhex("23544079"), bytes.fromhex("03e08152"),
     "PROF profile id 0x2256fc, AVC: width read -> constant 3840 (UHD profile id kept)"),
    (0x226C98, bytes.fromhex("20544079"), bytes.fromhex("00e08152"),
     "PROF profile id 0x2256fc, HEVC chroma 2: width read -> constant 3840 (UHD profile id kept)"),
    (0x226CDC, bytes.fromhex("20544079"), bytes.fromhex("00e08152"),
     "PROF profile id 0x2256fc, HEVC chroma 1: width read -> constant 3840 (UHD profile id kept)"),
    (0x226EBC, bytes.fromhex("00c08352"), bytes.fromhex("00108252"),
     "PROF pixel aspect 0x225d30: its 7680 compare -> 5760 (1:1 PAR kept)"),
)


def find_fw(explicit_dev: str | None) -> tuple[Path, Path]:
    roots: list[Path] = []
    if explicit_dev:
        roots.append(Path(explicit_dev))
    if os.environ.get("A7S3_FW_DEV"):
        roots.append(Path(os.environ["A7S3_FW_DEV"]))
    roots.extend([
        ROOT / "work/extracted/a7s3_501/0700_part_image/dev",
        ROOT / "work/extracted/k2/0700_part_image/dev",
    ])
    for r in roots:
        for av_sub in ("nflasha3_unpacked/av-cam.bin", "nflasha3/av-cam.bin"):
            for lm_sub in ("nflasha15_unpacked/lib/libmpr.so", "nflasha15/lib/libmpr.so"):
                avp, lmp = r / av_sub, r / lm_sub
                if avp.is_file() and lmp.is_file():
                    return avp, lmp
    raise FileNotFoundError("A7S III 5.01 av-cam.bin and libmpr.so not found; pass --fw-dev PATH or set A7S3_FW_DEV")


def rate_figures(six: tuple[int, ...]) -> list[int]:
    s0, v0, s1, v1, s2, v2 = six
    return [v0 << (6 + s0), v1 << (6 + s1), v2 << (4 + s2)]


def read_tables(av: bytes) -> tuple[list[dict], dict[int, int]]:
    rows = []
    for k in range(NDESC):
        o = DESC + k * DSIZE
        f = struct.unpack_from("<7I", av, o)
        rows.append({
            "k": k, "o": o, "codec": f[0], "infr": f[1], "codfr": f[2], "f0c": f[3],
            "cls": f[4], "chroma": f[5], "bitl": f[6],
            "key": struct.unpack_from("<I", av, o + 0x28)[0],
            "wh": struct.unpack_from("<HH", av, o + 0x7E),
            "core": av[o + 0x78],
            "w38": struct.unpack_from("<II", av, o + 0x38),
        })
    prof_off: dict[int, list[int]] = {}
    for base, n in PROFILES:
        for k in range(n):
            key = struct.unpack_from("<I", av, base + k * 0x100 + 0x20)[0]
            prof_off.setdefault(key, []).append(base + k * 0x100)
    assert all(len(v) == 1 for k, v in prof_off.items()
               if any(r["key"] == k and r["codec"] in (4, 0xE, 0x18) for r in rows))
    return rows, {k: v[0] for k, v in prof_off.items()}


def add_patch(patches: list[dict], binary: str, data: bytes, kind: str, off: int, new: bytes,
              note: str, code: bool = False) -> None:
    old = data[off : off + len(new)]
    assert old != new and len(new) <= 16
    patches.append({
        "binary": binary,
        "kind": kind,
        "file_off": hex(off),
        "va": hex((AVB + off) if binary == "av-cam.bin" else off),
        "old": old.hex(),
        "new": new.hex(),
        "note": note,
        "code": code,
    })


def build_2560(name: str, av: bytes, lm: bytes, sha: dict, rates: dict[int, str], meta: bool) -> dict:
    rows, prof_off = read_tables(av)
    W1, H1 = 3840, 2560
    patches: list[dict] = []

    for fam, f in FAMILIES.items():
        for row, rname in f["combs"].items():
            o = COMB + 0x18 * row
            codec, w, h = struct.unpack_from("<IHH", lm, o)
            assert (codec, w, h) == (f["comb_codec"], W0, H0)
            add_patch(patches, "libmpr.so", lm, "L1-comb", o + 6, struct.pack("<H", H1),
                      f"g_videoParamComb row {row} ({rname}): height {H0} -> {H1}")

    urows = [struct.unpack_from("<4I", av, UNIT_TABLE + 0x10 * k) for k in range(5)]
    assert urows[2] == UNIT_ROW_2560 and urows[3] == (0, 0x473, 0x476, 0x479)
    add_patch(patches, "av-cam.bin", av, "A0-unit", UNIT_TABLE + 0x30, struct.pack("<4I", *UNIT_ROW_2560),
              "unit-type table row 3 (above 8,847,360 pixels) := row 2 (CD 0x486, LD 0x474, multi 0x477, ES 0x47a)")

    key_users: dict[int, list[dict]] = {}
    for r in rows:
        key_users.setdefault(r["key"], []).append(r)

    picked, done = [], set()
    for fam, f in FAMILIES.items():
        mine = [r for r in rows if r["wh"] == (W0, H0) and r["codec"] == f["codec"]
                and (r["chroma"], r["bitl"]) in f["groups"] and r["codfr"] in rates and not r["infr"]]
        assert mine and {f["groups"][(r["chroma"], r["bitl"])] for r in mine} == set(f["groups"].values())
        for r in mine:
            assert r["core"] == 0 and r["w38"] == (0, 1), r
            po = prof_off[r["key"]]
            o = r["o"]
            fmt = f["groups"][(r["chroma"], r["bitl"])]
            what = f"descriptor #{r['k']} ({f['title']}, {fmt}, {rates[r['codfr']]}, cls {r['cls']}, key {r['key']})"
            assert struct.unpack_from("<H", av, o + 0x80)[0] == H0
            add_patch(patches, "av-cam.bin", av, "A1-desc", o + 0x80, struct.pack("<H", H1),
                      f"{what}: raster height -> {H1}")
            picked.append({
                "descriptor": r["k"], "family": fam, "format": fmt, "rate": rates[r["codfr"]],
                "coding_rate_code": r["codfr"], "input_rate": r["infr"], "quality_class": r["cls"],
                "f0c": r["f0c"], "profile_key": r["key"], "pred_mode": av[o + 0x85],
                "use_core": r["core"], "level_byte": av[po + f["level_off"]],
            })
            if r["key"] in done:
                continue
            done.add(r["key"])
            assert not [x["k"] for x in key_users[r["key"]] if x not in mine], r["key"]
            assert struct.unpack_from("<H", av, po + 6)[0] == H0 and struct.unpack_from("<I", av, po + 0x38)[0] == H0
            add_patch(patches, "av-cam.bin", av, "A2-profile", po + 6, struct.pack("<H", H1),
                      f"profile key {r['key']}: raster height +0x06 -> {H1}")
            add_patch(patches, "av-cam.bin", av, "A2-profile", po + 0x38, struct.pack("<I", H1),
                      f"profile key {r['key']}: raster height +0x38 -> {H1}")
            if struct.unpack_from("<HH", av, po + 0x8A) == (W0, H0):
                add_patch(patches, "av-cam.bin", av, "A2-profile", po + 0x8C, struct.pack("<H", H1),
                          f"profile key {r['key']}: raster height +0x8c -> {H1}")
            assert struct.unpack_from("<H", av, po + 0x56)[0] == 0

    assert struct.unpack_from("<4I", av, CLIP + 0x10) == (1, 8192, 4320, CLIP_8K)
    assert struct.unpack_from("<4I", av, CLIP + 0x50) == (1, W0, H0, CLIP_4K)
    add_patch(patches, "av-cam.bin", av, "A3-clip", CLIP + 0x14, struct.pack("<3I", W1, H1, CLIP_4K),
              f"clip-format row 1 -> {W1}x{H1}, code {CLIP_4K}")

    if meta:
        for off, stock, new, note in META_2560:
            assert lm[off : off + len(stock)] == stock, f"stock mismatch at libmpr.so+{off:#x}"
            add_patch(patches, "libmpr.so", lm, "L4-mp4size", off, new, note, code=True)

    return _finalize(
        name,
        f"A {W1} by {H1} file in XAVC HS 4K and XAVC S 4K at {', '.join(sorted(rates.values()))}"
        + (" (MP4 height metadata)" if meta else " (no MP4 header changes)"),
        "hs_s", "XAVC HS 4K (HEVC) and XAVC S 4K (AVC)",
        [W1, H1], rates, sha, patches, picked,
        "ogsq_s3_30_v1 + outsz2560_s3_v1 (+ dmmwb_s3_v1)"
    )


def build_si2560(name: str, av: bytes, lm: bytes, sha: dict, rates: dict[int, str]) -> dict:
    """Build XAVC S-I 4K (AVC intra 4:2:2 10-bit) 3840x2560 union design (#112..#117, keys 105204..105209)."""
    rows, prof_off = read_tables(av)
    W1, H1 = 3840, 2560
    patches: list[dict] = []

    o_comb = COMB + 0x18 * 9
    codec_c, w_c, h_c = struct.unpack_from("<IHH", lm, o_comb)
    assert (codec_c, w_c, h_c) == (0, W0, H0)
    add_patch(patches, "libmpr.so", lm, "L1-comb", o_comb + 6, struct.pack("<H", H1),
              f"g_videoParamComb row 9 (XAVC S-I 4K, AVC intra 4:2:2 10-bit): height {H0} -> {H1}")

    key_users: dict[int, list[dict]] = {}
    for r in rows:
        key_users.setdefault(r["key"], []).append(r)

    mine = [r for r in rows if r["wh"] == (W0, H0) and r["codec"] == 0x18 and r["core"] == 2
            and (r["chroma"], r["bitl"]) == (1, 1) and r["codfr"] in rates and not r["infr"]]
    assert [r["k"] for r in mine] == [112, 113, 114, 115, 116, 117], mine

    rows_first = H1 // 2  # 1280 macroblock rows for first encoder core (multiple of 16)
    assert rows_first == 1280 and rows_first % 16 == 0

    picked, done = [], set()
    for r in mine:
        assert r["core"] == 2 and r["w38"] in ((2, 8), (2, 7)), r["w38"]
        o = r["o"]
        po = prof_off[r["key"]]
        what = f"descriptor #{r['k']} (XAVC S-I 4K, 4:2:2 10-bit, {rates[r['codfr']]}, cls {r['cls']}, key {r['key']}, UseCore 2)"
        assert struct.unpack_from("<H", av, o + 0x80)[0] == H0
        add_patch(patches, "av-cam.bin", av, "A1-desc", o + 0x80, struct.pack("<H", H1),
                  f"{what}: height -> {H1}")
        picked.append({
            "descriptor": r["k"], "family": "si", "format": "4:2:2 10-bit intra",
            "rate": rates[r["codfr"]], "coding_rate_code": r["codfr"], "input_rate": r["infr"],
            "quality_class": r["cls"], "f0c": r["f0c"], "profile_key": r["key"],
            "pred_mode": av[o + 0x85], "use_core": r["core"], "level_byte": av[po + 0xA7],
        })
        assert r["key"] not in done
        done.add(r["key"])
        assert not [x["k"] for x in key_users[r["key"]] if x not in mine], r["key"]
        assert struct.unpack_from("<H", av, po + 6)[0] == H0
        assert struct.unpack_from("<I", av, po + 0x38)[0] == H0
        assert struct.unpack_from("<H", av, po + 0x56)[0] == 1072
        add_patch(patches, "av-cam.bin", av, "A2-profile", po + 6, struct.pack("<H", H1),
                  f"profile key {r['key']}: raster height +0x06 -> {H1}")
        add_patch(patches, "av-cam.bin", av, "A2-profile", po + 0x38, struct.pack("<I", H1),
                  f"profile key {r['key']}: raster height +0x38 -> {H1}")
        add_patch(patches, "av-cam.bin", av, "A2-profile", po + 0x56, struct.pack("<H", rows_first),
                  f"profile key {r['key']}: rows for first core +0x56: 1072 -> {rows_first}")

    out = _finalize(
        name,
        f"A {W1} by {H1} file in XAVC S-I 4K (AVC All-Intra 4:2:2 10-bit) at {', '.join(sorted(rates.values()))}",
        "si", "XAVC S-I 4K (AVC Intra)",
        [W1, H1], rates, sha, patches, picked,
        "ogfile2560_hs_s_s3_v3 (CLIP + UNIT_TABLE + MP4 avc1/hvc1 size) + ogsq_s3_30_v1 + outsz2560_s3_v1 (+ dmmwb_s3_v1)"
    )
    out["memory"] = "stock unit type 4 for intra > 8,847,360 px already resolves to (0x486, 0x474, 0x477, 0x47a)"
    return out


def build_4224(name: str, av: bytes, lm: bytes, sha: dict, rates: dict[int, str],
               meta: bool, rate300: bool) -> dict:
    rows, prof_off = read_tables(av)
    W1, H1 = 4224, 2816
    patches: list[dict] = []

    ref = [r for r in rows if r["codec"] == 0xE and r["wh"] == (5760, 3240) and r["cls"] == 15 and not r["infr"]]
    figs = {av[prof_off[r["key"]] + 0xAC : prof_off[r["key"]] + 0xC4] for r in ref}
    assert len(ref) >= 3 and len(figs) == 1
    fast = figs.pop()
    assert struct.unpack("<6I", fast) == (2, 1171874, 9, 10374, 7, 166014)

    for fam, f in FAMILIES.items():
        for row, rname in f["combs"].items():
            o = COMB + 0x18 * row
            codec, w, h = struct.unpack_from("<IHH", lm, o)
            assert (codec, w, h) == (f["comb_codec"], W0, H0)
            add_patch(patches, "libmpr.so", lm, "L1-comb", o + 4, struct.pack("<HH", W1, H1),
                      f"g_videoParamComb row {row} ({rname}): {W0}x{H0} -> {W1}x{H1}")

    urows = [struct.unpack_from("<4I", av, UNIT_TABLE + 0x10 * k) for k in range(5)]
    assert urows[2] == UNIT_ROW_2560 and urows[3] == (0, 0x473, 0x476, 0x479)
    add_patch(patches, "av-cam.bin", av, "A0-unit", UNIT_TABLE + 0x30, struct.pack("<4I", *UNIT_ROW_4224),
              "unit-type table row 3 := (0x477, 0x486, 0x474, 0x47a) for two-core 4224x2816")

    key_users: dict[int, list[dict]] = {}
    for r in rows:
        key_users.setdefault(r["key"], []).append(r)

    picked, done, rate_rows = [], set(), []
    for fam, f in FAMILIES.items():
        mine = [r for r in rows if r["wh"] == (W0, H0) and r["codec"] == f["codec"]
                and (r["chroma"], r["bitl"]) in f["groups"] and r["codfr"] in rates and not r["infr"]]
        assert mine and {f["groups"][(r["chroma"], r["bitl"])] for r in mine} == set(f["groups"].values())
        rows_first = (-(-H1 // f["block_rows"]) // 2) * f["block_rows"]
        assert rows_first == 1408

        for r in mine:
            assert r["core"] == 0 and r["w38"] == (0, 1)
            o, fmt = r["o"], f["groups"][(r["chroma"], r["bitl"])]
            what = f"descriptor #{r['k']} ({f['title']}, {fmt}, {rates[r['codfr']]}, cls {r['cls']}, key {r['key']})"
            add_patch(patches, "av-cam.bin", av, "A1-desc", o + 0x38, struct.pack("<II", 2, 6),
                      f"{what}: +0x38/+0x3c 0,1 -> 2,6")
            old_tail = av[o + 0x78 : o + 0x82]
            assert old_tail[0] == 0 and struct.unpack_from("<HH", old_tail, 6) == (W0, H0)
            add_patch(patches, "av-cam.bin", av, "A1-desc", o + 0x78,
                      b"\x02" + old_tail[1:6] + struct.pack("<HH", W1, H1),
                      f"{what}: UseCore 0->2, raster {W0}x{H0}->{W1}x{H1}")
            po = prof_off[r["key"]]
            picked.append({
                "descriptor": r["k"], "family": fam, "format": fmt, "rate": rates[r["codfr"]],
                "coding_rate_code": r["codfr"], "input_rate": r["infr"], "quality_class": r["cls"],
                "f0c": r["f0c"], "profile_key": r["key"], "pred_mode": av[o + 0x85],
                "use_core": r["core"], "level_byte": av[po + f["level_off"]],
            })
            if r["key"] in done:
                continue
            done.add(r["key"])
            assert not [x["k"] for x in key_users[r["key"]] if x not in mine], r["key"]
            pk = f"profile key {r['key']}"
            assert struct.unpack_from("<HH", av, po + 4) == (W0, H0) and struct.unpack_from("<II", av, po + 0x34) == (W0, H0)
            add_patch(patches, "av-cam.bin", av, "A2-profile", po + 4, struct.pack("<HH", W1, H1), f"{pk}: +0x04 -> {W1}x{H1}")
            add_patch(patches, "av-cam.bin", av, "A2-profile", po + 0x34, struct.pack("<II", W1, H1), f"{pk}: +0x34 -> {W1}x{H1}")
            assert struct.unpack_from("<HH", av, po + f["raster3"]) == (W0, H0)
            add_patch(patches, "av-cam.bin", av, "A2-profile", po + f["raster3"], struct.pack("<HH", W1, H1),
                      f"{pk}: +{f['raster3']:#x} -> {W1}x{H1}")
            old_split = av[po + 0x4C : po + 0x58]
            assert struct.unpack_from("<H", old_split, 0)[0] == W0 * 3 // 2 and struct.unpack_from("<H", old_split, 10)[0] == 0
            add_patch(patches, "av-cam.bin", av, "A2-profile", po + 0x4C,
                      struct.pack("<H", W1 * 3 // 2) + old_split[2:10] + struct.pack("<H", rows_first),
                      f"{pk}: +0x4c -> {W1 * 3 // 2}, +0x56 rows_first -> {rows_first}")

            ro = f["rate_off"]
            cur = struct.unpack_from("<6I", av, po + ro)
            assert all(s < 16 for s in cur[0::2]) and 5_000_000 < rate_figures(cur)[0] <= rate_figures(cur)[1] < 450_000_000
            if rate300 and rate_figures(cur)[0] >= 96_000_000:
                now = rate_figures(cur)
                for j, nm in enumerate(("bit rate", "highest bit rate", "stream buffer")):
                    add_patch(patches, "av-cam.bin", av, "A2-rate", po + ro + 8 * j, fast[8 * j : 8 * j + 8],
                              f"{pk}: {nm} -> 300/340 Mbps")
                add_patch(patches, "av-cam.bin", av, "A2-level", po + f["level_off"], bytes([f["level61"]]),
                          f"{pk}: level -> {f['level61']} (Level 6.1)")
                rate_rows.append({"profile_key": r["key"], "family": fam, "format": fmt,
                                  "rate": rates[r["codfr"]], "quality_class": r["cls"],
                                  "stock_millions": [round(x / 1e6, 1) for x in now]})
            else:
                add_patch(patches, "av-cam.bin", av, "A2-level", po + f["level_off"], bytes([f["level6"]]),
                          f"{pk}: level -> {f['level6']} (Level 6)")

    assert struct.unpack_from("<4I", av, CLIP + 0x10) == (1, 8192, 4320, CLIP_8K)
    assert struct.unpack_from("<4I", av, CLIP + 0x50) == (1, W0, H0, CLIP_4K)
    add_patch(patches, "av-cam.bin", av, "A3-clip", CLIP + 0x14, struct.pack("<3I", W1, H1, CLIP_4K),
              f"clip-format row 1 -> {W1}x{H1}, code {CLIP_4K}")

    if meta:
        for off, stock, new, note in META_4224:
            assert lm[off : off + len(stock)] == stock, f"stock mismatch at libmpr.so+{off:#x}"
            add_patch(patches, "libmpr.so", lm, "L4-mp4size", off, new, note, code=True)

    title = (f"A {W1} by {H1} file in XAVC HS 4K and XAVC S 4K at {', '.join(sorted(rates.values()))}: "
             f"two cores, row 3 = (0x477,0x486,0x474,0x47a), descriptors, profiles"
             + (", 300 Mbps on >=100M" if rate300 else "")
             + (", MP4 metadata" if meta else ", no MP4 metadata"))
    out = _finalize(name, title, "hs_s", "XAVC HS 4K (HEVC) and XAVC S 4K (AVC)",
                    [W1, H1], rates, sha, patches, picked,
                    "ogh2816_s3_30_v1 + dmm7slot_s3_v2 + outsz4224_s3_v1 (+ dmmwb_s3_v1)")
    if rate300:
        out["bit_rate_300"] = {"profiles": rate_rows}
    return out


def _finalize(name: str, title: str, family: str, fmt_str: str, raster: list[int],
              rates: dict[int, str], sha: dict, patches: list[dict], picked: list[dict], goes_with: str) -> dict:
    spans = sorted((p["binary"], int(p["file_off"], 16), len(p["new"]) // 2) for p in patches)
    assert all(a[0] != b[0] or a[1] + a[2] <= b[1] for a, b in zip(spans, spans[1:])), "patches overlap"
    by: dict[str, list[dict]] = {}
    kinds: dict[str, int] = {}
    for p in patches:
        by.setdefault(p["binary"], []).append(p)
        kinds[p["kind"]] = kinds.get(p["kind"], 0) + 1
    return {
        "design": name,
        "title": title,
        "status": "OFFLINE-EMULATED ONLY — not yet tested on physical A7S III hardware",
        "generated_by": "windows/tools/modding/s3/build_ogfile30_s3.py",
        "family": family,
        "build": "a7s3_501",
        "format": fmt_str,
        "raster": raster,
        "rates": sorted(rates.values()),
        "goes_with": goes_with,
        "artifact_sha256": sha,
        "summary": {b: {"sites": len(ps), "bytes": sum(len(p["new"]) // 2 for p in ps),
                        "code_sites": sum(p["code"] for p in ps)} for b, ps in by.items()},
        "sites_by_kind": kinds,
        "descriptors": picked,
        "patches": patches,
    }


def verify_subset_matches(generated: dict, reference_name: str) -> None:
    ref = json.loads((DES / f"{reference_name}.json").read_text(encoding="utf8"))
    key_fn = lambda d: sorted((p["binary"], int(p["file_off"], 16), p["old"], p["new"], bool(p["code"])) for p in d["patches"])
    gp, rp = key_fn(generated), key_fn(ref)
    assert gp == rp, f"subset mismatch against {reference_name}: gen={len(gp)} ref={len(rp)}"


def emit_mp_header(name: str, av: bytes, lm: bytes) -> tuple[dict, str, str]:
    d = json.loads((DES / f"{name}.json").read_text(encoding="utf8"))
    assert d.get("build") == "a7s3_501"
    assert d["artifact_sha256"] == {
        "libmpr.so": hashlib.sha256(lm).hexdigest(),
        "av-cam.bin": hashlib.sha256(av).hexdigest(),
    }
    code = {int(p["file_off"], 16) for p in d["patches"] if p["code"]}
    assert all(p["binary"] == "libmpr.so" and len(p["old"]) == 8 and int(p["file_off"], 16) % 4 == 0
               for p in d["patches"] if p["code"])
    tabs: dict[str, list] = {"av-cam.bin": [], "libmpr.so": []}
    for p in d["patches"]:
        off, old, new = int(p["file_off"], 16), bytes.fromhex(p["old"]), bytes.fromhex(p["new"])
        data = av if p["binary"] == "av-cam.bin" else lm
        assert len(old) == len(new) <= 16 and old != new and data[off : off + len(old)] == old
        tabs[p["binary"]].append((off, 1, old, new))

    g_av = [(UNIT_TABLE + 0x20, av[UNIT_TABLE + 0x20 : UNIT_TABLE + 0x30]),
            (CLIP + 0x50, av[CLIP + 0x50 : CLIP + 0x60])]
    assert struct.unpack("<4I", g_av[0][1]) == (0x486, 0x474, 0x477, 0x47A)
    assert struct.unpack("<4I", g_av[1][1]) == (1, 3840, 2160, 23)
    for x in d["descriptors"]:
        o = DESC + x["descriptor"] * DSIZE + 0x28
        assert struct.unpack_from("<I", av, o)[0] == x["profile_key"]
        g_av.append((o, av[o : o + 4]))

    g_lm = [(0, lm[:16])]
    for off, _, old, _ in tabs["libmpr.so"]:
        if off in code:
            for k in (-8, -4, 4, 8):
                g = (off + k, lm[off + k : off + k + 4])
                if off + k not in code and g not in g_lm:
                    g_lm.append(g)
            continue
        if len(old) == 4:
            assert (off - 4 - COMB) % 0x18 == 0 and struct.unpack("<HH", old) == (3840, 2160)
            g_lm.append((off - 4, lm[off - 4 : off]))
            continue
        assert (off - 6 - COMB) % 0x18 == 0 and struct.unpack_from("<H", lm, off - 2)[0] == 3840
        g_lm.append((off - 6, lm[off - 6 : off]))

    for binary, guards in (("av-cam.bin", g_av), ("libmpr.so", g_lm)):
        sites = tabs[binary]
        assert not any(a < s + len(o) and s < a + len(b) for a, b in guards for s, _, o, _ in sites), "guard overlaps site"
        tabs[binary] = sorted(sites + [(a, 0, b, b"") for a, b in guards])
        assert all(tabs[binary][k][0] + len(tabs[binary][k][2]) <= tabs[binary][k + 1][0]
                   for k in range(len(tabs[binary]) - 1)), "entries overlap"

    first = tabs["av-cam.bin"][0][0] & ~0xFFF
    last = max(a + len(o) for a, _, o, _ in tabs["av-cam.bin"])
    span = ((last - first) + 0xFFF) & ~0xFFF
    assert (CLIP & ~0xFFF) <= first and first + span <= ((PROFILE_END + 0xFFF) & ~0xFFF)

    phoff, phentsize, phnum = struct.unpack_from("<Q", lm, 0x20)[0], *struct.unpack_from("<HH", lm, 0x36)
    load0 = next(struct.unpack_from("<IIQQQQQQ", lm, phoff + k * phentsize)
                 for k in range(phnum) if struct.unpack_from("<I", lm, phoff + k * phentsize)[0] == 1)
    assert load0[2] == 0 and load0[3] == 0
    assert max(a + len(o) for a, _, o, _ in tabs["libmpr.so"]) <= load0[5]

    h16 = lambda b: hx(b.ljust(16, b"\0"))
    out = [
        f"/* Generated by windows/tools/modding/s3/build_ogfile30_s3.py from modding/designs/{name}.json (A7S III 5.01). Do not edit. */",
        f"/* av-cam.bin {d['artifact_sha256']['av-cam.bin'][:16]}..., libmpr.so {d['artifact_sha256']['libmpr.so'][:16]}... kind 1: site; kind 0: guard. */",
        f'#define MP_DESIGN "{name}"',
        f"#define MP_AV_FIRST 0x{first:x}UL                 /* file offset of the first page read of av-cam.bin */",
        f"#define MP_AV_BYTES 0x{span:x}UL                  /* whole pages: every entry of mp_av lies inside */",
        "struct mp_site { u32 off; u8 len; u8 kind; u8 stock[16]; u8 changed[16]; };",
    ]
    longest = max(len(tabs["av-cam.bin"]), len(tabs["libmpr.so"]))
    if longest > 96:
        out.insert(-1, f"#define MP_MAX {(longest + 31) & ~31}                          /* room for the entries of the longer table */")
    for binary, var in (("av-cam.bin", "mp_av"), ("libmpr.so", "mp_lm")):
        out.append(f"static const struct mp_site {var}[] = {{      /* {binary}: file offsets */")
        out += [f"    {{ 0x{a:x}, {len(o)}, {kind}, {{ {h16(o)} }}, {{ {h16(n)} }} }}," for a, kind, o, n in tabs[binary]]
        out.append("};")
    (HELPER / f"expected_mp_{name}.h").write_bytes(("\n".join(out) + "\n").encode("utf8"))
    return {b: (sum(1 for e in t if e[1] == 1), sum(1 for e in t if e[1] == 0)) for b, t in tabs.items()}, hex(first), hex(span)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--fw-dev", help="Path to A7S III 5.01 extracted dev directory")
    ap.add_argument("--headers", action="store_true", help="Also emit expected_mp_*.h headers into helper/")
    args = ap.parse_args()
    avp, lmp = find_fw(args.fw_dev)
    av, lm = avp.read_bytes(), lmp.read_bytes()
    sha = {"libmpr.so": hashlib.sha256(lm).hexdigest(), "av-cam.bin": hashlib.sha256(av).hexdigest()}

    # Self-check 2-rate builds against committed S3 designs
    verify_subset_matches(build_2560("chk2560m", av, lm, sha, RATES_2, True), "ogfile2560_hs_s_s3_v2")
    verify_subset_matches(build_2560("chk2560nm", av, lm, sha, RATES_2, False), "ogfile2560_hs_s_s3_v1")
    verify_subset_matches(build_4224("chk4224m", av, lm, sha, RATES_2, True, False), "ogfile4224_s3_v1")
    verify_subset_matches(build_4224("chk4224nm", av, lm, sha, RATES_2, False, False), "ogfile4224nm_s3_v1")
    verify_subset_matches(build_4224("chk4224r300", av, lm, sha, RATES_2, True, True), "ogfile4224r300_s3_v1")
    print("2-rate subset regression checks passed (5/5 bit-identical patches)")

    targets = [
        build_2560("ogfile2560_hs_s_s3_v3", av, lm, sha, RATES_3, True),
        build_2560("ogfile2560_hs_s_s3_v3nm", av, lm, sha, RATES_3, False),
        build_si2560("ogfilesi2560_s3_v2", av, lm, sha, RATES_3),
        build_4224("ogfile4224_s3_v2", av, lm, sha, RATES_3, True, False),
        build_4224("ogfile4224nm_s3_v2", av, lm, sha, RATES_3, False, False),
        build_4224("ogfile4224r300_s3_v2", av, lm, sha, RATES_3, True, True),
    ]
    for d in targets:
        out = DES / f"{d['design']}.json"
        out.write_bytes((json.dumps(d, indent=1) + "\n").encode("utf8"))
        print(f"wrote {d['design']}: descs={len(d['descriptors'])} summary={d['summary']}")
    if args.headers:
        for d in targets:
            nm = d["design"]
            counts, first, span = emit_mp_header(nm, av, lm)
            print(f"wrote expected_mp_{nm}.h: {counts}, av={first}+{span}")


if __name__ == "__main__":
    main()
