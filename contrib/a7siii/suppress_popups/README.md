# A7S III (`ILCE-7SM3`, firmware 5.01) — Erlla Method 13 (`suppress_popups`)

**STATUS: OFFLINE-EMULATED ONLY — not yet tested on physical hardware.**

100% volatile RAM-only `appFw.so` patches (zero flash, NAND, `Backup.bin`, or `sdboot-loader` writes; a cold boot removes everything):

- **`hs10bit_a7siii_v1`** (levels `HS36` check / `HS37` apply / `HS38` put back; 31 sites, 124 bytes, caution `0x45c -> 0x4cf` `CAUTION_ID_NO_CAUTION_DISPLAY`):
  - Suppresses the XAVC HS 4:2:2 10bit playback compatibility caution across Rec Setting, File Format, caution getters `1..11`, and 18 `.rodata` option rows (`0x3fe2550..0x3ff5ed0`).
  - **Takes effect immediately in RAM.**
- **`ntscpal_a7siii_v1`** (levels `NP36` check / `NP37` apply / `NP38` put back; 2 sites, 8 bytes, cautions `0x379` "Running on NTSC." / `0x381` "Running on PAL."):
  - Patches `cbz w21` -> `b` at `0x020c7894` and `0x020c7da0` in `rep_boot_controller::init`.
  - **Applies to warm standby/resume cycles only (not cold boot).**

Rebuild & compile (requires unpacked A7S III 5.01 `appFw.so` SHA-256 `eba89299273542e9de89d64f3bd380114b2b9df67a246a6927cd7a83f2043781`):

```bash
python contrib/a7siii/suppress_popups/build_suppress_popups_a7siii.py --appfw /path/to/appFw.so --compile
```
