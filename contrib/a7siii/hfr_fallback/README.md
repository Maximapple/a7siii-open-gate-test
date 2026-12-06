# A7S III 5.01: HFR 50p/60p/120p 16:9 Auto-Fallback (`hfr_fallback_s3_v3`)

**Status:** OFFLINE-EMULATED ONLY — NOT YET RUN ON PHYSICAL HARDWARE (ARM32 Thumb-2 + AArch64 Unicorn + compiled ELF execution).

Enables seamless open-gate 3:2 (`3840x2560`) recording at **23.98p / 24p / 25p** alongside `L5` (`ogsq_s3_v5`) and `L19` (`ogfile2560_hs_s_s3_v2`), while automatically falling back to Sony's stock `3840x2160` 16:9 path at **29.97p / 50p / 59.94p / 100p / 119.88p** and **S&Q >25 fps** without purple banding, black-frame corruption, or crashes.

## Steps (`s3_apply.py` / `s3_run.py`)

| Step | Target | Description |
|---|---|---|
| `h15` | `cpapp-b.bin` (RO) | Read-only probe of `*(uint16_t*)0x12a4ba8` (`Imager 0x12a4678 + 0x530`), debug/C-col ranges, code pages (`0x86d000`, `0x86e000`), and guards/sites (zero writes) |
| `h36` | `libmpr.so` (RO) | Read-only check of 17 guards and 33 `libmpr.so` sites (zero writes) |
| `h16` / `h17` | `cpapp-b.bin` | Apply / zero 68-word Thumb-2 cave at `0xae3d00..0xae3e10` (disjoint from `a7siii#25` `0xae2f70`, `a7siii#26` `0xae3080`, `ddxbase` `0xae3f40`) |
| `k16` / `k17` | `cpapp-b.bin` | Atomic apply / restore of 4 single-word 4-byte-aligned branch commits (`0x426854` `CP-size3`, `0x1e4c54` `CP-lcdfill`, `0x4123bc` `CP-25p30p-mode`, `0x9e5374` `CP-50p60p-mode`) |
| `h37` / `h38` | `libmpr.so` | `.rela.dyn` cave `0x6e290` + `L2-lvl-avc` (`0x223884`) + `MPR-sq-norm` (`0x11f8d4`) + `MPR-comb-1/2` (`0xd2e6c`, `0xd314c`) + `MPR-clip-info` (`0xd6b64`) + `MPR-l2-mp4` (`0x223d40`) + post-`SetVideoFrame` NRT XML hook (`0x254110`) |

## Build & Verify Offline

```bash
python3 contrib/a7siii/hfr_fallback/build_hfr_fallback.py /path/to/0700_part_image/dev
```
