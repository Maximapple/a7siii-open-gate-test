# `s3boot_v1` Design Notes (`ILCE-7SM3`, firmware `5.01`)

> **Status: OFFLINE-EMULATED ONLY — NEVER installed on physical hardware.**

## Target Facts (Verified Against A7S III `5.01` Firmware)

| Item | Value |
|---|---|
| Model / FW | `ILCE-7SM3`, firmware `5.01` |
| `/version.txt` | `39183_16.2026041504` (19 bytes, no trailing newline) |
| Camera application | `im.elf` (`/usr/bin/im.elf`, in `nflasha15_unpacked/bin/im.elf`) |
| Main-processor libs | `libmpr.so` (`ogfile*`), `appFw.so` (`lcdcycle_s3_v3`) |
| Kernel AV image | `av-cam.bin` at physical `0x401000000` (`nflasha3_unpacked/av-cam.bin`) |
| Coprocessor image | `cpapp-b.bin` at `0x108000` (`nflasha8_unpacked/cpapp-b.bin`) |
| `libsencore.so` DMM queue | `0x0061003c` (`_Z9dmm_allocjPj` @ `0xeda0`, `_Z8dmm_freej` @ `0xefa4`) |
| `libsencore.so` cache queue | `0x928a0770` (`_Z20sen_control_cache_cpimj` @ `0x13b9c`, msg size `0x150`) |
| DMA ioctl | `/dev/pcidma`, `0x40185001` (`sen_dma_transfer` @ `0x13d90`) |
| RAM disk | `/tmp_wbshd` |
| Preload file | `/etc/ld.so.preload` -> `/etc/s3boot/s3boot_hook.so\n` |
| Install folder | `/etc/s3boot` |
| Dual card block nodes | `/dev/mmcb1`, `/dev/mmcba`, `/dev/mmcb`, `/dev/mmcc1`, `/dev/mmcca`, `/dev/mmcc` |
| `s3_run.py` prefix base | `PREFIX_BASES["SD"] = 7100` (no collisions across `main` or PR branches) |

## Memory Mapping & Cache Safety

All outside-`im.elf` encoder steps (`X60`, `X62`–`X71`) are generated from `helper/readcheck.c` with `MP_EDITS`:
- `/dev/mem` is opened `O_RDWR` (`F_RDWR = 2`), **without** `O_SYNC`, and mapped `PROT_READ | PROT_WRITE, MAP_SHARED` with **no** `msync`.
- Every `av-cam.bin` site and guard is checked through **both** the cached `mmap` view and the kernel view via `pread64` (`mp_kview`).
- User-space library sites (`libmpr.so` / `appFw.so`) in `im.elf` are read via `pread64` and written via `pwrite64` on `/proc/<pid>/mem`.

## `AGENTS.md` § 1–6 Compliance

- **§ 1 Allowed writes**: RAM disk files under `/tmp_wbshd`, pinned SHA-256 memory writes via step libraries with old-value guards, 0-byte counters (`nosd`, `try1`, `try2`) under `/etc/s3boot`, and self-removal.
- **§ 2 Unreachable**: zero forbidden tools/paths/syscalls in any `s3boot_*` source or compiled ELF.
- **§ 3 Self-removal**: Rule A (two consecutive no-card cold boots; card without settings file resets `nosd` and never removes), Rule B (two uncleared `try1`+`try2` attempts; cleared only after `im.elf` keeps the same PID for 60 s after the last step), Rule C (every doubt/corruption/readonly/unwritable/unexpected counter removes), Rule D (atomic `O_CREAT | O_EXCL` claim in hook + lock in helper), Rule E (all counter checks run in helper before any step).
- **§ 4 Card as data**: read-only direct block reader (FAT16/FAT32/exFAT), 256-byte cap, strict compiled-in allowlist.
- **§ 5 Gates**: `5.1` full emulation, `5.2` storm test, `5.3` broken-claim test, `5.4` power-on sequences, `5.5` syscall trace test (including non-`O_SYNC` `/dev/mem`).
