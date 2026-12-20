# A7S III (5.01) HDMI 3:2 Framing and Cinema OSD (`hdmi32_s3_v1` / `hdmi32_pro_s3_v1`)

> **Status:** **OFFLINE-EMULATED ONLY — NOT YET RUN ON PHYSICAL HARDWARE.**
> All steps operate in volatile `cpapp-b.bin` RAM only. Zero firmware or flash/NVRAM writes. A 10-second battery pull (or running `*-putback`) restores stock.

Ported from ZV-E1 `hdmi32_zv_v1` + `hdmi32_pro_zv_v1` (`zve1-open-gate-test#53`).

## What it adds beyond stock A7S III 5.01

Verified against unpacked A7S III 5.01 `cpapp-b.bin`:
- **HDMI 3:2 framing + de-squeeze (`hdmi32_s3_v1`, steps `m43..m45`, 24 sites, 12 guards):**
  - Replaces HDMI 16:9 `3840x2160` (`480p` UI / `1080p` frame) output paths when HDMI 3:2 is active with `3:2` active framing (`720x480` on `4:3` / `16:9` HDMI UI height `576` / `480` scaled to match open-gate 3:2 geometry).
  - Updates HDMI `desqueeze_ratio` (`0x1e5364`) and LCD `desqueeze_ratio` (`0x1e4e50`) constants for A7S III's stock 4 ratios (`1.3x`, `1.5x`, `1.8x` [stock code 3 on S3], `2.0x`) under 3:2 active framing.
  - Note: A7S III 5.01 stock already includes `1.8x` (`code 3`), unlike ZV-E1 which lacks native de-squeeze; HDMI 3:2 framing + Cinema OSD are non-stock.
  - Updates bar framing constants so Cinema/Aspect markers align on HDMI 3:2.
- **HDMI 3:2 Cinema OSD (`hdmi32_pro_s3_v1`, steps `m46..m48`, 60 sites, 7 guards):**
  - Installs a Thumb-2 cave at `0xae2f80..0xae3068` (allocated window `0xae2f80..0xae3180`, pre-guard `0xae2f70`, strictly `< 0xae4000` where `cpapp-b.bin` startup MMU `0x108398..0x108780` / table `0x12812c` switches from `XN=0` `.text` to `XN=1` `.rodata`, and disjoint from `desqueeze-osd` / `hfr-fallback` `0xae3d00..0xae3e10` / `ddxbase_s3_v1` `0xae3f40..0xae3fdc`).
  - Uses full-height HDMI OSD layout (`848x576` -> `854x480` active area scaling) with letterbox / bar framing instead of compressed 16:9 OSD boxes.

## Usage

- Read-only checks: `s3_apply.py hdmi32-check` (`m43`) / `s3_apply.py hdmi32-pro-check` (`m46`)
- Standalone apply: `s3_apply.py hdmi32` (`m43`, `m44`) / `s3_apply.py hdmi32-pro` (`m46`, `m47`)
- Standalone putback: `s3_apply.py hdmi32-putback` (`m45`) / `s3_apply.py hdmi32-pro-putback` (`m48`)
- Combined with open-gate: `s3_apply.py apply --hdmi32` or `s3_apply.py apply --hdmi32-pro`
