# A7S III Full 16-Option Movie Aspect Markers (`aspect16_a7siii_v1` + `aspect_bkclamp_a7siii_v1`)

**OFFLINE-EMULATED ONLY — not yet tested on physical hardware.**

100% volatile RAM-only `appFw.so` step modules (zero flash, NAND, `Backup.bin`, or `sdboot-loader` writes; power switch or battery pull restores 100% stock).

## Stock Parity Audit (ILCE-7SM3 / A7S III firmware 5.01)

- **Variable Shutter (`HIGH_RES_SS`, `sid=0x614`, `BKID 0x02CF02E9` / `0x02CF02EA`):** **ALREADY 100% ENABLED IN STOCK A7S III 5.01** (`0x3F63238` options + `0x585FA78` item active across shooting modes). No Variable Shutter modification is needed or applied.
- **Movie Aspect Markers (`sid=0x64A`, `BKID_APP_SETTING_CENTER = 0x02CF0326`, `BKID_APP_MR_SETTING_CENTER = 0x02CF0327`):** A7S III 5.01 defines all **16 options (`val = 0..15`)** (`0x3F8D038`, column `6` = A7S III), with 8/16 enabled stock (`0, 4, 5, 6, 7, 10, 11, 14`) and **8 gated (`1, 2, 3, 8, 9, 12, 13, 15`)** (`7` via `col6=0` + `inh`; `val=8` `16:9` via `cond_idx=0x162`, `inh`, and `0x026D3A90`). OSD functions `0x02E6FF98` & `0x02E71FB4` natively support `val = 0..15`.

## Steps

| Step | Design | Sites | Notes |
|---|---|---|---|
| `AB36` / `AB37` / `AB38` | `aspect_bkclamp_a7siii_v1` | Cave `0x016C5010..0x016C5148` (dead `.rela.dyn` ABS64) + `0x035B5D4C` (`THREAD_PRE`) & `0x035B5D90` (`WRAPPER_HEAD`), RW `.bss` slots `0x08EB0100` / `0x08EB0108` | Applied FIRST (`AB37`), put back LAST (`AB38`). Chains cleanly into both `dualbaseiso` (`0x035B5D50`/`0x035B5D9C`) and `STUB` (`0x016D9100`/`+8`). Clamps `0x02CF0326`/`0x02CF0327` mask `0xB30E` (`{1,2,3,8,9,12,13,15}`) and `>= 16` to `0` (`Off`) before `Backup.bin`. |
| `AS36` / `AS37` / `AS38` | `aspect16_a7siii_v1` | `7` `col6` flags (`0 -> 1`) + `8` `inh` (`-> [ASP_obj + #0x19]`) + `row[8].cond` (`0x162 -> 0`) + `0x026D3A90` (`81030054 -> 1c000014`) | Unlocks all 8 gated Aspect Marker ratios (16/16 total options) while preserving `4:3` live inhibit gating. |
