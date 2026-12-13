# Sony A7S III (ILCE-7SM3, firmware 5.01) — Native 17³ User 3D-LUT (`PPLUT1–4` + Log Shooting Display LUT + `User1–16` `.cube`)

> **Status: `OFFLINE-EMULATED ONLY — not yet tested on physical hardware`**
>
> Both steps (`lutclamp_s3_v1`, `user3dlut_ap_s3_v1`) are **100% volatile RAM-only**. Zero flash partitions, NAND files, `Backup.bin`, or boot loaders are modified. A cold boot (battery out for 10 seconds) restores stock completely.

## Native S3 Architecture (No CP Patch Required)

Unlike A7 IV 6.02, A7S III 5.01 (`cpapp-b.bin`) already includes Sony's native CP Infra handlers (`0x4151`..`0x4154`), `Task 160` (`0xA34944`), DMAC ch5 (`0xA34D84`), `sub_43897C`, `ddl_VfxSetMlutPre/Lookname/UserLut/Off/EiGain`, and `mlut_exec_cmd` (`0x47C1B8`) intact in ROM. Only two volatile AP (`appFw.so`) steps are needed:

1. **`lutclamp_s3_v1` (`LC36`/`LC37`/`LC38`, `appFw.so` `Backup_write@PLT + 8` clamp):** Applied **first** before exposing any User LUT UI. Intercepts `0x016D9108` (`STUB+8`, chaining cleanly after `bkclamp3` / `camid` at `STUB+0`) for all 6 verified `Backup_write` callers (`THREAD_RET 0x035B5D54` and 5 `WRAPPER_RETS`) and redirects non-stock values into private `.bss` scratch slots (`0x08EB0010..0x08EB0028`):
   - `PictureProfile` (`0x02CF0053`, `0x02CF0054`): `0..11` pass untouched; `> 11` (`PPLUT1–4`) clamps low byte to `0`.
   - `23` zero-clamped LUT/Log/PPLUT BKIDs (`LogShooting 0x02CF1020..1`, `ColorGamut 0x02CF1022..3`, `EmbedLUT 0x02CF1024..5`, `ApplyLUT 0x02CF190F..10`, `ColorGamut2 0x02CF1911..12`, `SelectLUT 0x02CF1030..31`, `DisplayLUT 0x02CF1033`, `BaseSensitivity 0x02CF10FB..FC`, `PPLUT1–4` links `0x02CF1090..97`): `0` passes untouched; non-zero clamps low byte to `0`.
2. **`user3dlut_ap_s3_v1` (`UA36`/`UA37`/`UA38`, `appFw.so` AP unlock + S-Log3 ISP + `tmpfs` redirect):**
   - Storage redirect: `/usr/data/lut/AAA` (`0x04B0F429`) and `/usr/data/lut` (`0x04B0F43B`) -> RAM disk `tmpfs` `/tmp_wbshd/l/AAA` & `/tmp_wbshd/l`; `mount_lut` (`0x0309B728`) creates those directories via `mkdir@PLT` (`0x016DA650`) and returns `0`; `umount_lut` (`0x0309B778`) returns `0` without unmounting `/tmp_wbshd`. Keep `.cube` files on SD card (`/PRIVATE/SONY/PRO/LUT/*.cube`).
   - Unlocks `PP_TABLE[12..15]` (`0x04A2EC78 + 12..15` -> `1,1,1,1`), `SetDisplayLut` (`0x0354C820`: `cmp w0, #0xb -> #0xf`), and relocates all `10` locked `HAITA_TBL` entries (`0x0556F038 + pid*0x18`: `1438, 1439, 1440, 1683, 2068, 7820, 8076..8079`) to `avail_lt_{2,3,19}` (`0x016C01B0..0x016C01D4`). Stock menu/option col-13 bits and `PID 8075` (`0x02902990`) are verified by read-only guards.
   - Connects 7 UIPC/ISP hooks (`0x016C0210..0x016C0878`, `.bss 0x08EB0000`) at `0x0355A750` (`PP4056`), `0x0355B2C8` (`CL402F`), `0x0355C478` (`ISO4029`), `0x0355DB58` (`DRO4010`), `0x03554618` (`0x4151`), `0x0355469C` (`0x4153`), and `0x03554164` (`Bulk4063`) to enforce S-Log3 + S-Gamut3.Cine, `DRO=OFF`, `Creative Look=OFF`, `Base ISO 800`, and CP `0x4151`/`0x4153` `Rec+Monitor` LUT activation in Movie/S&Q mode for both `Log Shooting` and `PPLUT1–4`.

## Non-Collision & Caves

- **RX dead `.rela.dyn` ABS64 cave:** `0x016C0000..0x016C0130` (`lutclamp`), `0x016C01B0..0x016C01D4` (`HAITA` stubs), `0x016C0210..0x016C0878` (`UIPC/ISP` blob) — zero overlap with `bkclamp3` / `cineei` (`0x016B1000+`), `dualbaseiso` (`0x016D8000+`), or `camid`.
- **RW `.bss` scratch:** `0x08EB0000..0x08EB0028` (`ADRP_hits=0`).
- **Step IDs & LEVELS:** `LC36/LC37/LC38` (`8636..8638`), `UA36/UA37/UA38` (`8736..8738`).
- **Apply order:** `LC37` -> `UA37`. **Put-back order:** `UA38` -> `LC38`.
