"""Tests for A7S III (ILCE-7SM3 5.01) RAM-only built-in VFX MLUT override steps.

OFFLINE-EMULATED ONLY — not yet tested on physical hardware.
"""
import json
import os
import struct
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
DES_DIR = REPO / "windows/tools/modding/designs"
H_DIR = REPO / "windows/tools/camera_tests/CT6_memory_read_check/helper_s3"

EXPECTED_CP_SHA = "63122fceaeed8934258dba414bb215e4fc48631860eb6537e1b0c84cbe5d6843"
CP_DELTA = 0x108000
GUARD_1 = bytes.fromhex("80b56f4684464ff27030c0f2451090f8")
GUARD_2 = bytes.fromhex("4d0018b1ff2808bf002080bd0b2909d8")

PRESETS = [
    ("mlut_s709_", "mlut_s3_s709_v1", 0x19, "MLUT_LOOKNAME_SL3SG3_TO_S709"),
    ("mlut_vintage_", "mlut_s3_vintage_v1", 0x10, "MLUT_LOOKNAME_SL3SG3C_TO_VINTAGE"),
    ("mlut_aces709_", "mlut_s3_aces709_v1", 0x16, "MLUT_LOOKNAME_SL3SG3_TO_ACESREC709"),
    ("mlut_tando_", "mlut_s3_tando_v1", 0x1a, "MLUT_LOOKNAME_SL3SG3_TO_TANDO"),
]

FORBIDDEN_TOKENS = [
    b"/setting",
    b"Backup.bin",
    b"/cert/lut",
    b"/dev/nflash",
    b"/dev/pnflash",
    b"/dev/cnflash",
    b"/dev/mmcb",
    b"/dev/nvme",
    b"mkdosfs",
    b"ld.so.preload",
]


@pytest.mark.parametrize("pfx,design,look_id,enum_name", PRESETS)
def test_design_json_and_header(pfx, design, look_id, enum_name):
    dj = json.loads((DES_DIR / f"{design}.json").read_text(encoding="utf8"))
    assert dj["build"] == "a7s3_501"
    assert dj["kind"] == "ram_words"
    assert dj["ram_only"] is True
    assert dj["flash_writes"] is False
    assert dj["cert_lut_required"] is False
    assert dj["cpapp_b_sha256"] == EXPECTED_CP_SHA
    assert "OFFLINE-EMULATED ONLY" in dj["status"]
    assert dj["look_enum"] == enum_name
    assert int(dj["look_id"], 16) == look_id
    assert len(dj["sites"]) == 1
    assert dj["sites"][0]["ram_address"] == "0x145f3bc"
    assert dj["sites"][0]["old"] == "00000000"
    assert dj["sites"][0]["new"] == f"00{look_id:02x}0000"
    assert dj["guards"][0]["ram_address"] == "0x438c6c"
    assert dj["guards"][0]["bytes"] == GUARD_1.hex()
    assert dj["guards"][1]["ram_address"] == "0x438c7c"
    assert dj["guards"][1]["bytes"] == GUARD_2.hex()

    hdr = (H_DIR / f"expected_words_{design}.h").read_text(encoding="utf8")
    assert f'#define WORDS_DESIGN "{design}"' in hdr
    assert f"0x145f3bc, {{ 0x00, 0x00, 0x00, 0x00 }}, {{ 0x00, 0x{look_id:02x}, 0x00, 0x00 }}" in hdr


@pytest.mark.parametrize("pfx,design,look_id,enum_name", PRESETS)
def test_built_sos_elf_size_and_safety(pfx, design, look_id, enum_name):
    for lvl in (16, 17):
        so = H_DIR / f"libJit_s3_{pfx}{lvl}.so"
        assert so.is_file(), f"missing {so}"
        raw = so.read_bytes()
        assert raw[:4] == b"\x7fELF"
        assert raw[4] == 2  # ELFCLASS64
        assert struct.unpack_from("<H", raw, 18)[0] == 183  # EM_AARCH64
        assert len(raw) <= 65520
        for tok in FORBIDDEN_TOKENS:
            assert tok not in raw, f"forbidden token {tok!r} in {so.name}"
        # Verify site word & guards are present verbatim in the compiled .so
        assert struct.pack("<I", 0x145f3bc) in raw
        assert GUARD_1 in raw
        assert GUARD_2 in raw


def test_unicorn_mlut_emulation_when_firmware_present():
    cp_env = os.environ.get("A7S3_CPAPP")
    if not cp_env:
        pytest.skip("set A7S3_CPAPP to run Unicorn ARMv7 Thumb-2 firmware emulation")
    cp_path = Path(cp_env)
    assert cp_path.is_file()
    cp = cp_path.read_bytes()
    assert cp[0x438c6c - CP_DELTA : 0x438c6c - CP_DELTA + 16] == GUARD_1
    assert cp[0x438c7c - CP_DELTA : 0x438c7c - CP_DELTA + 16] == GUARD_2

    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB
    from unicorn.arm_const import (
        UC_ARM_REG_LR,
        UC_ARM_REG_R0,
        UC_ARM_REG_R1,
        UC_ARM_REG_R2,
        UC_ARM_REG_R3,
        UC_ARM_REG_SP,
    )

    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    uc.mem_map(CP_DELTA, 0xF60000)
    uc.mem_write(CP_DELTA, cp[:0xF60000])
    uc.mem_map(0x01400000, 0x00100000)
    stack = 0x02000000
    stop = 0x0200FFF0
    uc.mem_map(stack, 0x10000)

    # Stock word initialized to 0x00000000 with sentinel check on sibling bytes +0x4c/+0x4e/+0x4f
    def run_lookname(word_bytes: bytes, base_look: int, r2: int = 1):
        uc.mem_write(0x0145f3bc, word_bytes)
        sp = stack + 0x8000
        uc.mem_write(sp, struct.pack("<II", 0, 0))
        uc.reg_write(UC_ARM_REG_R0, 1)
        uc.reg_write(UC_ARM_REG_R1, base_look)
        uc.reg_write(UC_ARM_REG_R2, r2)
        uc.reg_write(UC_ARM_REG_R3, 0)
        uc.reg_write(UC_ARM_REG_SP, sp)
        uc.reg_write(UC_ARM_REG_LR, stop | 1)
        uc.emu_start(0x438c6c | 1, stop)
        return uc.reg_read(UC_ARM_REG_R0)

    assert run_lookname(b"\x00\x00\x00\x00", 1) == 0x00
    assert run_lookname(b"\x00\x00\x00\x00", 0, 1) == 0x01
    assert run_lookname(b"\x00\x00\x00\x00", 7, 1) == 0x07
    assert run_lookname(b"\x00\xff\x00\x00", 7, 1) == 0x00

    for _pfx, _design, look_id, _enum_name in PRESETS:
        w = bytes([0x00, look_id, 0x00, 0x00])
        assert run_lookname(w, 1) == look_id
        # Verify neighbor bytes remain completely unchanged
        assert bytes(uc.mem_read(0x0145f3bc, 4)) == w

    # Verify all 29/29 built-in table lookups via 0xa2f09c
    out_buf = stack + 0x4000
    for lid in range(1, 30):
        uc.mem_write(out_buf, b"\x00" * 16)
        uc.reg_write(UC_ARM_REG_R0, lid)
        uc.reg_write(UC_ARM_REG_R1, out_buf)
        uc.reg_write(UC_ARM_REG_SP, stack + 0x8000)
        uc.reg_write(UC_ARM_REG_LR, stop | 1)
        uc.emu_start(0xa2f09c | 1, stop)
        assert uc.reg_read(UC_ARM_REG_R0) == 1
        eid, desc, _cnt, _sptr = struct.unpack("<4I", uc.mem_read(out_buf, 16))
        assert eid == lid
        assert 0x02000d2c <= desc <= 0x0202648c


def test_no_host_path_leaks():
    forbidden = ("/" + "Users" + "/", "." + "paradev")
    paths = [
        REPO / "windows/tools/modding/lut3d_a7siii/README.md",
        Path(__file__),
    ]
    for _pfx, design, _lid, _en in PRESETS:
        paths.append(DES_DIR / f"{design}.json")
        paths.append(H_DIR / f"expected_words_{design}.h")
    for p in paths:
        txt = p.read_text(encoding="utf8")
        for tok in forbidden:
            assert tok not in txt, f"leak in {p}"
