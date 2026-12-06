# De-Squeeze Display Menu (`dsqmenu_s3_v1`) for ILCE-7SM3 (A7S III) 5.01

> **Status: OFFLINE-EMULATED ONLY — NOT YET RUN ON PHYSICAL HARDWARE.**
> **100% volatile RAM-only**: zero flash, NVRAM, or `Backup.bin` writes. Pulling the battery for 10 seconds restores stock immediately.

## Overview

Ports the Setup -> Display Option -> **De-Squeeze Display** menu (9 options, movie and stills live view, custom-key assignable in Movie/Stills key Tab 4 slot 5) to Sony ILCE-7SM3 / A7S III firmware **5.01**.

Unlike 16:9-panel bodies, A7S III uses **4:3 rear LCD and EVF panels** (panel code `0`: 640x480 logical grid / 800x600 physical LCD/EVF) alongside **16:9 HDMI** (panel code `2`: 1920x1080). All frame rectangles and preview geometry paths account for both 4:3 and 16:9 outputs.

## Options

| Index | Label | String source | Logical 640x480 rect | Physical 4:3 (800x600) | Physical HDMI (1920x1080) |
|---:|---|---|---|---|---|
| 0 | Off (16:9 / 3:2 native) | `0x021240a7` ("Off") | native | native | native |
| 1 | 1.25x | `dsq_text + 0` | `0, 12, 640, 456` | `0, 15, 800, 570` | `0, 0, 1920, 1080` |
| 2 | 1.33x | `dsq_text + 8` | `0, 26, 640, 428` | `0, 33, 800, 534` | `0, 0, 1920, 1080` |
| 3 | 1.5x | `dsq_text + 16` | `0, 48, 640, 384` | `0, 60, 800, 480` | `0, 60, 1920, 960` |
| 4 | 1.6x | `dsq_text + 24` | `0, 58, 640, 364` | `0, 73, 800, 454` | `0, 90, 1920, 900` |
| 5 | 1.66x | `dsq_text + 32` | `0, 65, 640, 350` | `0, 81, 800, 438` | `0, 106, 1920, 868` |
| 6 | 1.8x | `dsq_text + 40` | `0, 79, 640, 322` | `0, 99, 800, 402` | `0, 140, 1920, 800` |
| 7 | 2.0x | `dsq_text + 48` | `0, 95, 640, 290` | `0, 119, 800, 362` | `0, 180, 1920, 720` |
| 8 | 1.33x Turned | `dsq_text + 56` | `50, 0, 540, 480` | `63, 0, 674, 600` | `510, 0, 900, 1080` |

## Kit Steps (`LEVELS["M"] = 3900`)

- **`M36`** (`libJit_s3_dsqmenu36.so`, level `3936`): read-only preflight check of all `appFw.so` sites, guards, pointer redirects, RB-trees, and the 5608-byte `code+rows` block.
- **`M37`** (`libJit_s3_dsqmenu37.so`, level `3937`): apply (`dsqmenu_s3_v1`) to `appFw.so` RAM (allocates an anonymous 8 KiB RWX/RX code+rows mmap block and 4 KiB RW data page, writes the `pb_block` header pointers, and patches sites/pointers/RB-trees).
- **`M38`** (`libJit_s3_dsqmenu38.so`, level `3938`): putback to stock `appFw.so` RAM (restores all sites, pointers, RB-trees, and runtime label slots back to stock).

Usage:
- Check only: `python windows/tools/camera_tests/CT6_memory_read_check/s3_apply.py dsqmenu-check` (or `macos/dsqmenu_check.command` / `windows/dsqmenu_check.cmd`)
- Apply: `python windows/tools/camera_tests/CT6_memory_read_check/s3_apply.py dsqmenu` (or `macos/dsqmenu_apply.command` / `windows/dsqmenu_apply.cmd`)
- Put back: `python windows/tools/camera_tests/CT6_memory_read_check/s3_apply.py dsqmenu-putback` (or `macos/dsqmenu_putback.command` / `windows/dsqmenu_putback.cmd`)

## Key Verified Addresses (`appFw.so`, A7S III 5.01)

- **Code+rows mmap block:** `5608` bytes (`code = 4456` bytes + `rows = 1152` bytes, 9 x `0x80`-byte option rows) mapped anonymously by `pb_make_block()` at apply time (`0x2000` bytes RX code + `0x1000` bytes RW data page; no relocation-containing `appFw.so` cave overwritten).
- **Menu leaf & inh:** `leaf 1085` at `0x585ffb8` (`inh_table` row `0x50795c0`, redirected `+0x58` option rows pointer at `0x5860010 -> cave + 0x1168`, redirected handlers in `PT_GNU_RELRO` + `util_instance` vtable `0x5843a68`).
- **RB-tree swap:** repurposes hidden `leaf 462` (`screen = 0xd4`, `ev_on = 0x0216004a`, `ev_off = 0x0216004b`, `donor_mid = 450`, `kc = 1`) in `GROUP_CONTAINER` (`0x75aafb8`) and `EVENT_CONTAINER` (`0x75ab078`).
- **Display & custom-key hooks:** `0x252d96c` (`dsq_b_n_d` BL -> `upd`), `0x252d99c` (`dsq_line_b_n_d` -> `lines`), `0x252d9b0` (`stills_disp_rect` BL -> `stills`), `0x2277fc8` (`avail`), `0x22790b4` (`get`), `0x22775f0` (`set`), `0x22784a4` (`commit`), `0x3e99b90` (`ck_table` -> `ev_1085 = 0x021603e4`), `0x3f1a6a0` (`ck_tab4_slot5`).
- **Screen panel mapping (`cpapp-b.bin`):** rear LCD and EVF map to panel code `0` (`panel_rect_4x3`, 800x600) and HDMI maps to panel code `2` (`panel_rect_16x9`, 1920x1080), sharing `0x11f74bc`, `0x1e5684`, `0x1e5840`, `0x1e5888`, `0x1e58c0`, `0x1e58f8`, `0x1e591c` with `lcdratio32_s3_v1` / `lcdcycle_s3_v3`.

## Regenerating and Testing

- Regenerate design JSON, `expected_pb_dsqmenu_s3_v1.h`, and `pool_s3.h`, and run the offline block/menu/cpapp-b emulators:
  `python contrib/a7siii/dsqmenu/build_dsqmenu_s3.py --fw-dev <path-to-0700_part_image/dev>`
- Run full test suite (includes offline ELF Unicorn lifecycle, guard refusals, rollback tests, CLI wiring, and optional real-firmware verification when `A7S3_FW_DEV` is set):
  `pytest tests/`
