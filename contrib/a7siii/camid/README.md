# camid_s3_v1: Camera ID, Reel Number, Camera Position, and Cam ID + Reel# Naming (A7S III 5.01)

**OFFLINE-EMULATED ONLY — NOT YET RUN ON PHYSICAL HARDWARE.**

Port of ZV-E1 `camid_zv_v1` to A7S III (`ILCE-7SM3`, firmware `5.01`, `appFw.so` SHA-256 `eba89299273542e9de89d64f3bd380114b2b9df67a246a6927cd7a83f2043781`).
100% volatile RAM-only (zero flash, NVRAM, or Backup writes; a 10-second battery pull returns the camera to stock).

## Firmware differences from ZV-E1 2.02

1. **Menu table stride / column offset**: A7S III `appFw.so` has 20 model columns (`OT_UUD = 13`, `LAX = 1`, leaf name table `0x56afda8`, leaf `File Settings` at `0x58a03d8` with 8 items `0xd7..0xde`), so `cols` starts at `leaf + 0x3a` and `item + 0x2c` (column 13 at `+0x54` on leaf, `+0x46` on item).
2. **Choice records in `.rodata` (`PT_LOAD 0`)**: On A7S III 5.01, menu choice records are `0x80`-byte entries in `.rodata` (`va == file_off`, zero relocations) with 20 `u16` class words at `record + 0x44` (column 13 at `record + 0x5e`). Accordingly, all 30 hidden choice records reside in `mp_lm` rather than `mp_ld`.
3. **File Name Format support table (`pid = 0x5c7`)**: `PRED_TABLE` (`0x556f038`) entry `0x5c7` at `0x5577ae0` points to lookup function `0x29028fc` and support array `0x4a33cb0 = { 1, 0, 1, 1, 1 }`. Choice 1 (`Cam ID + Reel#`) support byte is at `0x4a33cb1` (`00 -> 01`, in `mp_lm`).
4. **Choice 1 inhibit `.bss` state byte**: Choice record 1 (`0x3fba038`, option `709`) uses inhibit vfn `0x1c384d0` (`vfn_table[0x284]`), which calls getter `0x28a9d3c` (`0x7f83a28`) and reads `ldrb w20, [x0, #0x16]` (`0x7f83a3e`, `.bss` `kind 4`, `01 -> 00`).

## Patch Sites (36 total, all-or-none)

| Count | Segment / Table | What | Change |
|---|---|---|---|
| 1 | `.rodata` (`mp_lm`) | Support array `0x4a33cb1` (property `0x5c7` choice 1) | `00 -> 01` |
| 30 | `.rodata` (`mp_lm`) | Choice `col[13]` words at `rec + 0x5e`: File Name Format `0xd9` rec 1 (`0x3fba096`), Camera ID `0xdb` rec `0..25` (`0x3f9ee96..0x3f9fb16`), Camera Position `0xdd` rec `0..2` (`0x3fb6096..0x3fb6196`) | `0000 -> 0100` |
| 4 | `.data.rel.ro` (`mp_ld`) | Item `col[13]` words at `item + 0x46`: `0xda` (`0x58c01c6`), `0xdb` (`0x5889a3e`), `0xdc` (`0x5886466`), `0xdd` (`0x58b3806`) | `0000 -> 0100` |
| 1 | `.bss` (`mp_ld`, `kind 4`) | Inhibit state byte `0x7f83a3e` read by `0x1c384d0` (`0x7f83a28 + 0x16`) | `01 -> 00` |

Guarded by 2 `av-cam.bin` guards (`mp_av`), 66 `.rodata`/`.text` guards (`mp_lm`, including ELF header, menu code guard, lookup fn `0x29028fc`, support array neighbors, and pre/post choice record bytes), and 18 `.data.rel.ro` guards including relocated pointer `kind 2` verification (`mp_ld`).

## Libraries & Steps

- `W18`: `libJit_s3_camid18.so` — read-only check (`camid-check`, opens `/dev/mem` `O_RDONLY`, zero writes; level `4018`)
- `W19`: `libJit_s3_camid19.so` — atomic apply of all 36 sites (`camid`, with read-back & reverse rollback; level `4019`)
- `W20`: `libJit_s3_camid20.so` — atomic put back to stock (`camid-putback`, level `4020`)

## Emulation & Reproduction

```bash
python -B contrib/a7siii/camid/gen_camid_s3.py APPFW_SO AV_CAM_BIN \
  windows/tools/camera_tests/CT6_memory_read_check/helper/expected_mp_animaleye_appfw_s3_v1.h \
  windows/tools/camera_tests/CT6_memory_read_check/helper \
  windows/tools/modding/designs
python -B contrib/a7siii/camid/emu_camid_s3.py \
  windows/tools/camera_tests/CT6_memory_read_check/helper_s3/libJit_s3_camid18.so \
  windows/tools/camera_tests/CT6_memory_read_check/helper_s3/libJit_s3_camid19.so \
  windows/tools/camera_tests/CT6_memory_read_check/helper_s3/libJit_s3_camid20.so \
  APPFW_SO AV_CAM_BIN \
  windows/tools/camera_tests/CT6_memory_read_check/helper/expected_mp_camid_s3_v1.h
```

Recorded result: `contrib/a7siii/camid/emulation_result_camid_s3.txt` (`39 checks passed, 0 failed`).

## Risks (plainly)

- **Not yet run on physical hardware**: run `camid-check` (`W18`) first to confirm live `.bss` byte `0x7f83a3e` is `1` at stock before applying `W19`.
- **Saved File Name Format**: choosing `Cam ID + Reel#` writes `1` to `BKID_APP_SETTING_XAVCS_AUTO_NAMING` via Sony's normal menu setter. Always switch `File Name Format` back to `Standard` before cold boot or `camid-putback`.
- **Volatile RAM-only**: patch code writes zero bytes to flash, NVRAM, or Backup.
