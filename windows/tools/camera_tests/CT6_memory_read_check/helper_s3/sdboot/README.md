# A7S III (`ILCE-7SM3`, firmware `5.01`) Start-Up Loader (`s3boot_v1`)

> **Status: OFFLINE-EMULATED ONLY — NEVER installed on physical hardware.**
>
> All verification runs inside Unicorn ARM64 emulation and static compliance tests.
> Do NOT install on a physical camera without completing `AGENTS.md` § 5.6 (RAM-only test on a real camera over USB) and § 5.7 (explicit owner approval for that specific install).

## Overview

`s3boot_v1` is an `AGENTS.md` § 1–6 compliant start-up loader port for Sony A7S III (`ILCE-7SM3`, firmware `5.01`, `/version.txt` = `39183_16.2026041504`).

It shares the same architecture as `a7r5boot_v1` and `fx3boot_v1`:
- **`s3boot_hook.so`** (in `/etc/ld.so.preload`): freestanding AArch64 shared object; reads `/sys/kernel/debug/suspend_stats`, atomically claims `/tmp_wbshd/s3boot.g<n>` via `O_CREAT | O_EXCL` (Rule D), double-forks, checks every payload file in `/etc/s3boot` against its compiled-in SHA-256 manifest, and execs `s3boot_helper`.
- **`s3boot_helper`**: static freestanding AArch64 binary (no `PT_INTERP`, no `PT_DYNAMIC`), so `/etc/ld.so.preload` is never loaded into it. Enforces Rules A, B, C, E before running any step.
- **`s3boot_cp.so`** (soname `libsencore.so`): coprocessor DMA/DMM bridge using verified A7S III `5.01` `libosal_uipc.so` queues (`0x0061003c`, `0x928a0770`) and `/dev/pcidma` ioctl `0x40185001`.
- **Outside-`im.elf` step libraries**: `X60`, `X61` (`s3read.c`), `X62`–`X71` (`ogfile2560_hs_s_s3_v1/v2`, `lcdcycle_s3_v3`, `ogfile4224_s3_v1`, `ogfile4224nm_s3_v1`, `ogfile4224r300_s3_v1`).
- **Pinned coprocessor step libraries** (copied byte-for-byte from `helper_s3/`): `L5`, `H5`, `N16`, `L16`, `K16`, `S16`.
- **Runner integration**: `SD` prefix at level base `7100` (`SD1..SD21` stage to RAM, `SD30` RAM-only run, `SD40` install [flash], `SD41` uninstall [flash], `SD42` status, `SD50..SD57`/`SD60` choose RAM plan, `SD58`/`SD59` toggle `/etc/s3boot/off` [flash]).

## Dual-Slot Card Support & Data-Only Settings

Reads `S3BOOT/SETTINGS.TXT` or `S3BOOT.TXT` directly from `/dev/mmcb1`, `/dev/mmcba`, `/dev/mmcb`, `/dev/mmcc1`, `/dev/mmcca`, `/dev/mmcc` opened `O_RDONLY | O_NOFOLLOW` with no filesystem mount. Capped at `256` bytes and matched strictly against the compiled-in plan allowlist:

- `check`, `og2560`, `og2560nometa`, `og2560noscreen`, `og4224`, `og4224nometa`, `og4224noscreen`, `og4224r300`, `realrows`.

## Self-Removal (`AGENTS.md` § 3)

1. Unlinks `/etc/ld.so.preload` first and calls `fsync` on `/etc`.
2. Removes every file inside `/etc/s3boot/` and removes the folder, then `fsync`s `/etc`.
3. Triggered by: two cold boots in a row with no SD/CFexpress card (Rule A), two uncleared attempt notes `try1`+`try2` (Rule B), any damaged/non-empty/symlink/readonly/unwritable/unexpected counter or duplicate-helper lock failure (Rule C/D).

## Building & Emulating

```sh
A7SIII_FW_DEV=/path/to/0700_part_image/dev python3 -B build_s3boot.py --regen
python3 -B update_runner.py
python3 -B pins_for_runner.py --check
A7SIII_FW_DEV=/path/to/0700_part_image/dev python3 -B emu/prepare_emu.py
A7SIII_FW_DEV=/path/to/0700_part_image/dev python3 -B emu/emu_s3cp_diff.py
A7SIII_FW_DEV=/path/to/0700_part_image/dev python3 -B emu/emu_s3read_out.py
A7SIII_FW_DEV=/path/to/0700_part_image/dev python3 -B emu/emu_s3boot.py --save-result
A7SIII_FW_DEV=/path/to/0700_part_image/dev pytest -v tests/
```
