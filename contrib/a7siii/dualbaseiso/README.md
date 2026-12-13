# A7S III 5.01 One-Button Dual Base ISO Toggle (`dualbaseiso_s3_v1`)

> **Status: OFFLINE-EMULATED ONLY — not yet tested on physical hardware.**

Volatile RAM-only patch for Sony ILCE-7SM3 (A7S III) firmware `5.01` (`appFw.so`, SHA-256 `eba89299273542e9de89d64f3bd380114b2b9df67a246a6927cd7a83f2043781`), implementing `ArcaneLantern/a7siii-open-gate-test#28`. No flash, NAND, `Backup.bin`, or bootloader files are modified; a 10-second battery pull (cold boot) or `dualbaseiso-putback` (`q38`) restores stock behavior.

## Behavior

- **Active mode**: Movie mode (`*appfw_system_mode() == 3`) when Cine EI is **not** active (`*log_shooting_prop() not in (2, 3)`).
- **Triggers**:
  - Physical **Trash / Delete** button (`0x02030000` ON / `0x02030001` OFF / `0x02030002` REPEAT), or
  - Any Custom Key remapped to **Switch Base ISO** (`EVENT_FUNC_CUSTOM_BASE_ISO_SELECT_ON` `0x021A005C` / `_OFF` `0x021A005D`).
- **Toggle rule**: Reads current Movie/shared ISO property (`get_is_separate_movie_iso() ? *get_movie_iso_prop() : *get_iso_prop()`). If at Low Base ISO (`640`, enum `0x0D` — S-Log3 base ISO on A7S III), switches to High Base ISO (`12800`, enum `0x1A`); otherwise switches to `640` (`0x0D`). Swallows the trigger event (`KEY_NONE = 0x20000001`).
- **Pass-through**: Stills (`mode == 2`), Playback (`mode == 4`), and Cine EI (`log_shooting in (2, 3)`) pass straight through to stock handlers untouched.
- **Zero-NVRAM guarantee**:
  - Skips `write_backup_shadow` (`0x01C6AD54` at `0x0262DA0C` and `0x0262DA54`) while inside toggle (`state.in_toggle == 1`).
  - Hooks `Backup_write` thread & wrapper sites (`0x035B5D50` / `0x035B5D9C`, disjoint from `Backup_write@PLT` at `0x016D9100`) to return `0` without calling `Backup_write` for `BKID_ISO` (`0x02CF0336`) and `BKID_MOVIE_ISO` (`0x02CF10A0`) once toggled (`state.active == 1`).
- **Coexistence**:
  - RX cave `0x016B2008..0x016B2808` (disjoint from `shutter3` `0x01696000`, `cineei2` `0x016B0010`, `bkclamp3`/`camid` `0x016B1000..1210`).
  - RW state `0x08ECD400..0x08ECD440` (inside `PT_LOAD[1]` zero-BSS page, disjoint from `0x08EA0000..0x08EA3000`).
  - Input hook at `0x01EC54C8` (post-remap `bl`), disjoint from `shutter3` (`0x01EC54A0`) and `lcdcycle` (`0x01EC53A4`).
  - Pinned steps `q36` (check), `q37` (apply), `q38` (putback).

## Launchers / CLI

- `python windows/tools/camera_tests/CT6_memory_read_check/s3_apply.py dualbaseiso` (`--selftest` / `--dry-run`)
- `python windows/tools/camera_tests/CT6_memory_read_check/s3_apply.py dualbaseiso-putback`
- `macos/dualbaseiso_apply.command` / `macos/dualbaseiso_putback.command`
- `windows/dualbaseiso_apply.cmd` / `windows/dualbaseiso_putback.cmd`
