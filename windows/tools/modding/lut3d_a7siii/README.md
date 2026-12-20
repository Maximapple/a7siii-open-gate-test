# A7S III (`ILCE-7SM3` 5.01) Real Un-Stubbed `ddl_VfxSetMlut*` 3D-LUT Override

> **Status: `OFFLINE-EMULATED ONLY — not yet tested on physical hardware`**
> Strictly **100% RAM-only**. Zero flash writes, zero `/setting`, zero `Backup.bin`, zero `/cert/lut`, zero CP code hooks.


> **Filename note:** Renamed from `libJit_s3_{M,V,A,T}{16,17}.so` to `libJit_s3_mlut_<preset>_{16,17}.so` to avoid colliding with `origin/main`'s existing `M16/M17` (`brawmeta_s3_v1`), `V16/V17` (`nrvoff_s3_v1`), and `A16/A17` (`animaleye_cp_s3_v1`). Binary contents and SHA-256 digests are unchanged.

## Discovery Summary

Unlike `ILCE-7M4 6.02` and `ILCE-7RM5 4.00` (where `ddl_VfxSetMlut*` are stubbed out), `ILCE-7SM3 5.01`'s `cpapp-b.bin` (SHA-256 `63122fceaeed8934258dba414bb215e4fc48631860eb6537e1b0c84cbe5d6843`) contains the **full, un-stubbed FX3-class VFX MLUT 3D-LUT driver**:

- Identical MLUT asset count to `ILME-FX3 7.02` (`MLUT_L3D_`: 373, `VENICE`: 29, `ACESCCT`: 5, `VINTAGE709`: 29, `MLUT_L1D_`: 72).
- Identical 29-entry `MLUT_LOOKNAME` table (`0x01..0x1d`) at `0x00d1e9c8`, initialized into CP DRAM (`0x02000d2c..0x02028ad4`) at boot via init-array entry `0x00e4a800` -> `0x00a2f303`.
- Real, live, un-stubbed `ddl_VfxSetMlutPre` (`0xa65fc4`), `ddl_VfxSetMlutLookname_UserLut` (`0xa66148`), `ddl_VfxSetMlutOff` (`0xa66226`), and 6-case `exec_cmd` (`0x47c1b8`) under `task160` (`0xa34945`, task table `0x00d3cf98`).
- Built-in debug override byte at `0x0145f3bd` (`[0x0145f370 + 0x4d]`) read by `GetVfxMlutLookname` (`0x438c6c`):
  - `0x00`: stock `base_look` switch
  - `0xFF`: force OFF (`0`)
  - `0x01..0x1d`: returns that built-in `MLUT_LOOKNAME` enum directly

## Neighbor-Byte Safety Guard

`0x0145f3bd` shares 32-bit word `0x0145f3bc..0x0145f3bf` with unrelated live bytes `0x0145f3be` (`+0x4e`) and `0x0145f3bf` (`+0x4f`). Every preset uses repo-native `LEVEL 16/17` (`ram_words`) with:
- 2 code-byte guards on `GetVfxMlutLookname` (`0x438c6c`, `0x438c7c`, 32 B total)
- Strict 4-byte stock guard `0x0145f3bc == {0x00, 0x00, 0x00, 0x00}` (refuses to write if any sibling byte is non-zero)
- Paired `LEVEL 17` restore library (or cold boot reverts immediately)

## Built Step Libraries (`<= 65,520 B`, AArch64 shared libs)

| File | Level | Design | Enum | Size (B) | SHA-256 |
|---|---:|---|---|---:|---|
| `libJit_s3_mlut_s709_16.so` | 16 | `mlut_s3_s709_v1` | `0x19` (`MLUT_LOOKNAME_SL3SG3_TO_S709`) | 16,240 | `14e278ced2783557a3feca7cb728ebef68dae82e1664bd91bf8e13fe2c8d339e` |
| `libJit_s3_mlut_s709_17.so` | 17 | `mlut_s3_s709_v1` | `0x19` (`MLUT_LOOKNAME_SL3SG3_TO_S709`) | 16,240 | `b8e65fc8143a2a23b16c9c5dc548ce03bc45b0e156089e5ab6ccaa75b8aa045d` |
| `libJit_s3_mlut_vintage_16.so` | 16 | `mlut_s3_vintage_v1` | `0x10` (`MLUT_LOOKNAME_SL3SG3C_TO_VINTAGE`) | 16,240 | `5eac41706752e7bb9b60671f2b9c463e8a9e87720089ab866e67b48e6ad5a35e` |
| `libJit_s3_mlut_vintage_17.so` | 17 | `mlut_s3_vintage_v1` | `0x10` (`MLUT_LOOKNAME_SL3SG3C_TO_VINTAGE`) | 16,240 | `4aa526771ba1981e37b2e099473b3185132ab25bdb6cc8d3bbb2101d65e2b26a` |
| `libJit_s3_mlut_aces709_16.so` | 16 | `mlut_s3_aces709_v1` | `0x16` (`MLUT_LOOKNAME_SL3SG3_TO_ACESREC709`) | 16,240 | `aef88420db1777371cc5da544d14acf88fa99f0087503d140fc0c47b0f8315ff` |
| `libJit_s3_mlut_aces709_17.so` | 17 | `mlut_s3_aces709_v1` | `0x16` (`MLUT_LOOKNAME_SL3SG3_TO_ACESREC709`) | 16,240 | `fda46ba2844377870462739fba74c8ffe0fa6d8d78051483cc773424d72c4862` |
| `libJit_s3_mlut_tando_16.so` | 16 | `mlut_s3_tando_v1` | `0x1a` (`MLUT_LOOKNAME_SL3SG3_TO_TANDO`) | 16,240 | `27d1178305f3a7630d87b574cef70c1f97a2d7aeb0dd6a8e4735032afc711f9b` |
| `libJit_s3_mlut_tando_17.so` | 17 | `mlut_s3_tando_v1` | `0x1a` (`MLUT_LOOKNAME_SL3SG3_TO_TANDO`) | 16,240 | `9f2ca2f85f7787a72d021f607c1aefd460a64f4b98243fe1e5e4329b6b2a3817` |

## Not Yet Verified on Physical Hardware

1. Whether `0x9e8a50` -> `0x9e8b6e` -> `0x43897c` fires automatically in stock A7S III movie mode (S-Log3 / Gamma Display Assist) without an AP-side `[r4+0x10e0]` trigger.
2. Live runtime values of sibling bytes `0x0145f3bc`, `0x0145f3be`, `0x0145f3bf`.
3. Persistent `User1–16` `.cube` import (requires `/cert/lut` flash writes; excluded under RAM-only rules).
