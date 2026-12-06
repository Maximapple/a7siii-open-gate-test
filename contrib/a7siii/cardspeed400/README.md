# cardspeed400_s3_v1: Tiered V30/V60 Safe Card-Speed Cap <= 400 Mbps (A7S III 5.01)

> **Status: OFFLINE-EMULATED ONLY — NOT YET RUN ON PHYSICAL HARDWARE.**

Volatile RAM-only step (`c36` read-only check, `c37` apply, `c38` put back; `LEVELS['c'] = 3800`) that allows `<= 400 Mbps` recording profiles on V30 (above 120 Mbps) and V60 SD cards while leaving `>= 500 Mbps` modes and Class 10 (`<= 120 Mbps`) blocked by Sony's own card-speed check.

## What is patched in `libmpr.so`

1. `RateCheck::GetMediaTransferRateInh` (`0x105e88`, 604 bytes; helper `0x105e68`; 636-byte code guard, zero relocations):
   - `0x106048`: `mov w0, #0x190` (`00328052`) -> `mov w0, #0x78` (`000f8052`) (lowers `rateClass 3` threshold from 400 to 120 Mbps)
   - `0x106058`: `cset w1, eq` (`e1179f1a`) -> `mov w1, #1` (`21008052`) (`rateClass 3` accepts UHS-I V30 as well as UHS-II)
   - Disjoint from full-bypass `cardspeed` (`0x105fc8`, `0x106068`), which remain guarded stock.
2. `RateCheck` All-Intra tables (`PT_LOAD[1]` `.data`, `VA - file_off = 0x10000`, 8 x 1-byte `rateClass 4 -> 3`):
   - `Normal_AVC_Intra_4K` (`0x3108b8..0x310930`, 120-byte guard): `0x3108f1` (24p 240M), `0x310909` (30p 300M), `0x310921` (25p 250M). `0x3108c1` (60p 600M), `0x3108d9` (50p 500M), and all `dual=1` rows remain untouched (`rateClass 4`/`5`).
   - `Normal_AVC_Intra_FHD` (`0x310ba0..0x310c18`, 120-byte guard): `0x310ba9` (60p 222M), `0x310bc1` (50p 185M), `0x310bd9` (24p 89M), `0x310bf1` (30p 111M), `0x310c09` (25p 93M).

## Files

- `build_cardspeed400_s3.py`: disassembles `libmpr.so`, runs 71 Unicorn matrix cases, emits `cardspeed400_s3_v1.json`.
- `gen_cardspeed400_s3.py`: verifies JSON against `libmpr.so` and generates `expected_cardspeed400_s3_v1.h`.
- `s3cardspeed400.c` + `build.sh`: freestanding AArch64 helper libraries (`libJit_s3_c36.so`, `c37`, `c38`).
- `emu_cs400_s3.py` + `emulation_run.txt`: Unicorn ELF guard, conflict, rollback, and end-to-end functional verification.
