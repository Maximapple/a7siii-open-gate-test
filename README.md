# A7S III open gate: test kit (firmware 5.01)

<p><b>Open gate works on one tester's A7S III (2026-11-22):</b> a true 3840 × 2560 recording of the whole sensor area at 23.98p, with the rear screen at 3:2 and an anamorphic preview on the C3 key. The patch only writes to RAM. It has run on one camera so far.</p>

This kit ports the A7 IV open-gate patch (a7iv-open-gate-test) to the Sony A7S III (ILCE-7SM3): a true 3840 × 2560 (3:2) recording in XAVC HS 4K and XAVC S 4K at 23.98p, set in the camera's memory only. A battery pull removes it.

**New (2026-11-28; corrected 2026-11-29), NOT RUN ON AN A7S III YET: a 4224 × 2816 state, the sensor pixel for pixel.** The A7S III's sensor gives 4240 × 2832. The default state above squeezes those rows into 2,392 and makes a 3840 × 2560 file from them. The new state keeps the pixels: the file is the central **4224 × 2816** of the sensor at scale 1 (8 columns and 8 rows are left out at each edge), in XAVC HS 4K and XAVC S 4K at 23.98p.

- **Why not 4240 × 2832:** the camera's second scaler works in two units, and each needs a width that is a multiple of 32. Its own planning code refuses a 4240-wide picture with one, two and four units; 4224 is the widest it takes from this sensor. With 2,832 rows the picture could not be cut at scale exactly 1 either; with 2,816 it can.
- **Corrected 2026-11-29: the output-planes step is now `N16`.** The first kit's `D16` froze the camera on entering movie mode: on an FX3 and on ZV-E1s (black or frozen live view, the record button shows recording but no clip is saved), and on this camera the dump after the apply shows it never reached the 4K movie mode. The cause: `D16` enlarged the one 4K plane of the camera's HD memory layout, and that plane sits behind 28 unused small slots near the end of its 106,954,752-byte block, so the layout no longer fit its block (by 884,736 bytes) and the camera's memory manager refused it. Without that word the plane would still be too short: the camera writes the whole 4224 × 2816 picture (14,868,480 bytes) from the plane's start, and only 14,057,472 bytes lie before the block's end. `N16` is `D16` plus one change: the last of those 28 unused slots (no part of the firmware asks for them) becomes an 8 KB spacer, so the plane starts 3.3 MB earlier and has 17,367,040 bytes. The same twelve words ran on a PAL ZV-E1 (found and tested by a ZV-E1 contributor: 0 bad frames in 3,108). The put back `N17` also undoes an old `D16`.
- **What is new in it:** the output planes grow (step `N16`, see above), the first scaler passes the picture one to one (`H5`; it recorded and played on an NTSC FX3 in that kit's real-rows test), the output size is 4224 × 2816 (`K16`), and the encoder runs it on both of its cores with Level 6 (`K19`). The sensor's own settings are those of the default state, which records on a camera.
- **Two ways to test, smallest first:** `open_gate_test_real_rows` applies only the new first-scaler step with the proven 3840 × 2560 output: the file is 3840 × 2560 as before, made from 4224 × 2816 real pixels. `open_gate_apply_4224x2816` is the whole state. `..._300mbps` records the 100M settings at 300 Mbps (V60 / V90 or CFexpress card); `..._no_meta` leaves the MP4 headers at 3840 × 2160.
- **What to send back:** whether it records and stops by itself, the clip or MediaInfo's text, the live view, and `camera_private`. If some frames show a band of wrong rows (about 300, top or bottom), say so, and say whether going to stills and back to movie clears it.
- The three states share memory sites. Put one back, or pull the battery for 10 seconds, before applying another; a step that meets another state's bytes writes nothing and says so.
- **New in kit 1.0, optional, works on an A7S III: the Big 6 Home Screen on a movie custom key (`big6_s3_v1`).** See [Big 6 Home Screen](#big-6-home-screen-optional-kit-10-works-on-an-a7s-iii) below.
- **New, optional, offline-emulated only (NOT yet run on a physical A7S III): FX2-style AWB Priority tuning (`awb_fx2_s3_v1`).** Tunes `cpapp-b.bin`'s White (`+0x930 -> +88`) and Ambience (`+0x931 -> -1`) AWB priority consumer at `0x23f3d4..0x23f3e0` (Standard untouched, 0 B cave, 0 B BK4/flash writes) via `awb_fx2_check` / `awb_fx2_apply` / `awb_fx2_putback` (`O15` / `O16` / `O17`) or `--awb-fx2`. Verified via ARM32 Thumb-2 + AArch64 Unicorn emulation on real A7S III 5.01 `cpapp-b.bin`.
- **In-camera 3:2 playback fix (`a29` / `a30`, `avdec32_s3_v2` — offline-emulated only, NOT yet run on a physical A7S III):** Solves the in-camera playback error on 3840 × 2560 10-bit open-gate clips (Issue #3) using the same mechanism hardware-proven on FX3 7.02, FX3A 2.02, and FX30 6.01. Stock A7S III 5.01 already allocates the 8K `0x47c`/`0x47e` decode pools and selects row 3 (`7690 × 4320`) for normal `DEC` playback, so `a29` patches 10 code words across 7 `av-cam.bin` pages (guarded by 5 runtime data guards over `0xbf25e4..0xbf2634`): raising the five 4K→8K YC pool cutoffs so 3840 × 2560 uses the 4K `0x369`/`0x488` pools, switching 10-bit decoder `OutputFormat` 14→13 and `PLAY_PROPERTY_NOTIFY` `ycCompress` 6→5 (5/4 EBC = 12.29 MB ≤ 13.27 MB pool unit), and returning native 3:2 aspect code `1` from `imola_dec_state::get_aspect_ratio` for exact 3:2 letterbox on the 4:3 LCD/EVF and 3:2 pillarbox on 16:9 HDMI (with or without `S16`). Use `playback_32_apply` / `playback_32_putback` standalone, or add `--playback` to any open-gate apply/putback.
- **New, optional, offline-emulated only (NOT yet run on a physical A7S III): open-gate dead/hot-pixel fix (`ddxbase_s3_v1`).** In open gate (`2848` / `2832` sensor rows), stock 16:9 `0x08c0`/`0x28c0`/`0x0820`/`0x2820` Backup defect-pixel entries (`rect_h = 2408`) mismatch and misplace defect coordinates. `ddxbase` (`B15` read-only check, `E16` 39-word cave in the dead-zero `.text` tail `0xae3f40..0xae3fdc`, `B16` single atomic 4-byte commit word at `0x7abe34`) redirects only mismatched open-gate movie modes to Sony's own full-sensor `0x8000` BASE defect table while stock modes pass through untouched. Run standalone (`ddxbase_apply` / `ddxbase_putback`, or `s3_apply.py ddxbase-check` / `ddxbase` / `ddxbase-putback`) or opt in via `--ddxbase`. The identical IMX510 mechanism was hardware-proven on ZV-E1 2.02 (`ArcaneLantern/zve1-open-gate-test#34`); this A7S III 5.01 port is offline-emulated only (ARM32 Thumb-2 `cpapp-b.bin` + AArch64 helper ELFs in Unicorn) and has not yet been run on a physical A7S III.
- **New, optional (`ibisroll_s3_v1`, OFFLINE-EMULATED ONLY — NOT YET RUN ON PHYSICAL HARDWARE): 4-Axis Anamorphic IBIS Roll Lock.** Disables Roll-axis IBIS compensation (`r16`: 5 aligned words in `cpapp-b.bin` RAM at `0x0097e968`, `0x0097f454`, `0x0097f460`, `0x0097f470`, `0x0097f47c`, with 7 bracketing guards) while preserving 4-axis Pitch/Yaw/X/Y stabilization for anamorphic lenses. Run standalone (`ibis_roll_lock_apply` / `ibis_roll_lock_putback`, or `s3_apply.py ibis-roll-lock` / `ibis-roll-lock-putback`) or opt in via `--ibis-roll-lock`. Put back via `r17` or a 10-second battery pull.

**MP4 headers (L19 v2, matching the A7 IV and ZV-E1): no remux needed.** The encoder step `L19` (`ogfile2560_hs_s_s3_v2`) now also sets the height in the MP4 headers (`tkhd`, the `stsd` sample entry `avc1`/`hvc1`, and Sony's `PROF` box) to `2560`, so editors open clips at 3:2 straight off the card while preserving Sony gyro metadata without an `ffmpeg` remux. Sony's own XML (`M01.XML` beside the clip and the XML inside it) still says 3840 × 2160, 16:9. `--no-meta` (`N19`, or the `open_gate_apply_no_meta` launcher) uses `ogfile2560_hs_s_s3_v1` to keep 3840 × 2160 headers. `L20` puts back either `v2` or `v1`.

**Preflight (`s3read_v9`) and warm power-switch gating (Issue #3):** The read-only check and dump now inspect both MP4 header instructions (`0x223cc4` and `0x223d10` in `libmpr.so`) alongside all 25 coprocessor sites, 4 `L1-comb` sites, and 101 `av-cam.bin` sites. `VERDICT READY (stock preflight)` requires pure stock state (with the existing runtime-filled exception for `stored_record`, `outsize`, and `outsize_guard*`); a coherent applied closing `dump` (with or without `--no-meta` and with runtime `stored_record`) reports `VERDICT READY (open gate applied)`. Mixed or partial states—including a warm power-switch state where coprocessor sites reset to stock while `av-cam.bin` / `libmpr.so` stay applied (Issue #3), a single MP4 header site applied, or partial coprocessor sites—report `VERDICT NOT READY`. Always pull the battery for 10 seconds to return fully to stock; `s3_apply.py` requires an `s3read_v9` check. Offline C and Python regression tests run with `python -m unittest discover -s tests -v`.

**Where it stands (2026-11-23):**

- **The file is right.** Open gate works, no distorted picture at 24p, the colours are right, and the file holds the full sensor area. The clip is HEVC 3840 × 2560, 23.976 fps, 4:2:2 10-bit, 97.5 Mbit/s (XAVC HS 4K).
- **The screen is right.** With the screen steps the movie live view is 3:2 instead of the squeezed 16:9, and C3 steps the preview. A dump read the panel types: the rear screen and the viewfinder are both 4:3 panels. The screen steps are part of the default apply now.
- **New in this kit, not run yet:** a fourth C3 preview, 2.25:1 for 1.5x anamorphic lenses.
- **One fault is left: the live view is glitchy whenever movie mode is entered from stills** (purple, lower part black). Starting and stopping a short recording corrects it until the next visit to stills. The recorded file was right in every test. The cause is not found.
- **Stay on 4K 24p while it is applied.** Switching to 60p distorted the picture and crashed the tester's camera.
- **The power switch removes the patch on this camera** (the tester's report). The camera has to stay on while the steps run, and the patch has to be applied again after every power-off. We would like one read-only check after a power-off to confirm that every part is gone: see "Please send back".
- Not reported yet: XAVC S 4K, autofocus and exposure behaviour, long recordings, a camera set to PAL.

How it got here:

- The two read-only steps have run on an A7S III. The camera's software and every place the patch touches were as predicted.
- The write step has run twice on an A7S III. All three steps applied, the camera stayed stable and recorded a 3840 × 2560 file, and a battery pull returned it to stock. **But the framing was wrong:** no extra height, and the width was cropped. The cause was found in the dump: the first version changed the picture records of a different video mode.
- Sensor step v2 fixed that and ran once. The camera's scaler then took the whole picture, as designed, and the raw-frame buffer had room. **But the sensor still delivered only the 16:9 band:** the lower sixth of the picture was black, blacks were purple, and there were line artefacts (also in other 4K modes while the patch was applied). On this sensor the vertical window belongs to the sensor's mode, and v2 had not changed the mode.
- Sensor step v3 gave 4K 24p the camera's own full-height sensor mode (the one it uses for fast full-frame stills read-out), with that mode's receiver settings and a new 23.976 fps frame timing. It ran on an A7S III. **In one recording the whole sensor area reached the file** (checked against a photo), with stepped tones in the picture and a wrong standby picture before the recording. **On later attempts the picture flickered as soon as movie mode was entered, and the camera froze and restarted.** A battery pull returned it to stock each time.
- We found an error of ours in v3: one value of the new frame timing was outside the range the camera's own timings use (see `PORT_NOTES.md`). It fits the flicker and the restart, but that it caused them is not shown.
- Sensor step v4 was v3 with that timing value corrected. It ran on an A7S III: **no flicker and no restart.** The dumps show the full-height sensor mode and the whole sensor area scaled to 3840 × 2560. Two faults remain from v3: stepped tones in the picture, and a wrong live view when movie mode is entered from stills (it came right at the camera's next start of the picture: after a USB session with the dial on movie, or when a recording started).
- For the stepped tones we found a mismatch of ours: the stock 4K mode reads the sensor over a 10-bit link, the full-height mode over a 12-bit one, and six words in each of the two picture records still described the 10-bit link (see `PORT_NOTES.md`). That this causes the steps is not shown.
- Sensor step v5 is v4 with those record words set for the 12-bit link, and nothing else changed. It ran on an A7S III on 2026-11-22 with the result at the top of this list. The live view fault of v4 is still there: see "The glitchy live view".
- The first screen steps were the A7 IV's and assumed its 3:2 rear screen. On this camera the C3 key worked but the 3:2 state stayed at 16:9: the rear screen is a 4:3 panel, where a 16:9 picture always sits between bars and one pair of numbers in the display code sets its height. The second version changes that pair, and ran on 2026-11-22: 3:2 works.
- **If you ran an earlier version: switch the camera off and on, or pull the battery for 10 seconds, before anything else.** An old patch still in the camera's memory makes the new steps refuse.

| Launcher | What it does | Writes to the camera? |
|---|---|---|
| `check_readonly.cmd` | Confirms the camera runs the 5.01 software the port was made from and reads what every patch site holds. Verdict READY / NOT READY | No |
| `dump_info.cmd` | The same, plus facts for the port: memory map, the camera's own logs, sensor register state, internal tables, the display tables | No |
| `open_gate_apply.cmd` | Applies the default state in five steps: open gate (with 3840 × 2560 MP4 headers), the screen at 3:2, the C3 preview. Ends with one read-only session | **Yes: memory only** |
| `open_gate_apply_no_meta.cmd` | Applies open gate without the MP4 header height (`N19`, headers stay 3840 × 2160), plus the screen at 3:2 and C3 preview | **Yes: memory only** |
| `open_gate_apply_no_screen.cmd` | Only the three open-gate steps (with 3840 × 2560 MP4 headers; accepts `--no-meta`) | **Yes: memory only** |
| `open_gate_test_real_rows.cmd` | **New, not run.** The new sensor step (`H5`) with the default output size and encoder steps: a 3840 × 2560 file from 4224 × 2816 real pixels, plus the screen steps | **Yes: memory only** |
| `open_gate_apply_4224x2816.cmd` | **Corrected 2026-11-29 (`N16`), not run on an A7S III.** The 4224 × 2816 state in six steps: output planes, sensor side, output size, encoder side (MP4 headers 4224 × 2816), the screen at 3:2, the C3 preview | **Yes: memory only** |
| `open_gate_apply_4224x2816_300mbps.cmd` | The same with the 100M record settings at 300 Mbps (`R19`) | **Yes: memory only** |
| `open_gate_apply_4224x2816_no_meta.cmd` | The same as the second, MP4 headers left at 3840 × 2160 (`J19`) | **Yes: memory only** |
| `open_gate_putback_4224x2816.cmd`, `..._300mbps.cmd`, `open_gate_test_real_rows_putback.cmd` | Put the matching state back | Yes: memory only |
| `open_gate_putback.cmd` | Puts the five steps back (puts back either `L19` v2 or `N19` `--no-meta`) | Yes: memory only |
| `screen_putback.cmd` | Puts the two screen steps back | Yes: memory only |
| `animal_eye_af_apply.cmd` | **New, emulated only (not run on a camera).** Enables Animal Eye AF in movie mode (`A16` in `cpapp-b.bin` + `A19` in `appFw.so`, with `--animal-eye-af` also combinable with any open-gate launcher). Run with dial on stills | **Yes: memory only** |
| `animal_eye_af_putback.cmd` | Puts the Animal Eye AF steps back (`A20`, `A17`) while the dial is on stills | Yes: memory only |
| `ddxbase_apply.cmd` | **Optional, offline-emulated only (NOT yet run on a physical A7S III).** Open-gate dead/hot-pixel fix (`ddxbase_s3_v1`: `B15` check, `E16` cave, `B16` commit word). Can also be combined via `--ddxbase` | **Yes: memory only** |
| `ddxbase_putback.cmd` | Puts `ddxbase_s3_v1` back (`B17` commit word first, then `E17` cave zeroed) | Yes: memory only |
| `big6_apply.cmd` | **New in kit 1.0; works on an A7S III.** The Big 6 Home Screen key (`G37`, `big6_s3_v1`) alone, standalone or on top of an open-gate state; `--big6` adds it as the last step of any apply | **Yes: memory only** |
| `big6_putback.cmd` | Puts the Big 6 key back (`G38`): HOME leaves the movie custom-key lists | Yes: memory only |
| `ibis_roll_lock_apply.cmd` | **Optional (`ibisroll_s3_v1`, OFFLINE-EMULATED ONLY — NOT YET RUN ON PHYSICAL HARDWARE).** 4-Axis Anamorphic IBIS Roll Lock (`r16`: disables Roll axis, preserves Pitch/Yaw/X/Y). Can also be combined via `--ibis-roll-lock` | **Yes: memory only** |
| `ibis_roll_lock_putback.cmd` | Puts `ibisroll_s3_v1` back to stock 5-axis IBIS (`r17`) | Yes: memory only |
| `awb_fx2_check.cmd` | **Optional, offline-emulated only.** Read-only check (`O15`) for `awb_fx2_s3_v1` (`cpapp-b.bin` White/Ambience AWB priority sites & guards) | No |
| `awb_fx2_apply.cmd` | **Optional, offline-emulated only (NOT yet run on a physical A7S III).** Applies `awb_fx2_s3_v1` (FX2-style AWB Priority: White `+88`, Ambience `-1`) or combines via `--awb-fx2` | **Yes: memory only** |
| `awb_fx2_putback.cmd` | Puts `awb_fx2_s3_v1` back (`O17`) to stock `cpapp-b.bin` instructions | Yes: memory only |
| `playback_32_apply.cmd` | **New, offline-emulated only (not yet run on a physical A7S III).** Enables in-camera playback of 3840 × 2560 10-bit open-gate clips at native 3:2 aspect ratio on the 4:3 rear LCD/EVF and 16:9 HDMI (`a29`, `avdec32_s3_v2`; identical mechanism hardware-proven on FX3 7.02, FX3A 2.02, and FX30 6.01; also combinable with open-gate apply/putback via `--playback`) | **Yes: memory only** |
| `playback_32_putback.cmd` | Puts the in-camera 3:2 playback fix back (`a30`, `avdec32_s3_v2`) | Yes: memory only |
| `pal25_hevc422_check.cmd` | **READ-ONLY** check (`l36`) for `pal25_hevc_422_s3_v1`: verifies all 5 `appFw.so` guards (`0x0..0x10` + aligned pre/post guards) and both VPC sites (`0x357ffa0`, `0x35846c0`), zero writes | No |
| `pal25_hevc422_apply.cmd` | **PAL 25p HEVC 4:2:2 10-bit (OFFLINE-EMULATED ONLY — NOT YET RUN ON PHYSICAL HARDWARE):** `l36` check + `l37` (`appFw.so` `PT_LOAD[0]` volatile COW `mprotect` + I/D-cache sync: `mov w0, #2` -> `mov w0, #7`, VPC `2 -> 7`), turning XAVC S 4K 25p 4:2:2 10-bit 140M into HEVC 4:2:2 10-bit while leaving sibling codecs unchanged. Can also be combined with an open-gate apply via `--pal25-hevc422`. **Card-speed note:** `libmpr.so` `RateCheck::Normal_HEVC_Long_4K` (`0x105794` -> GOT `0x303a80` -> table `0x3109f0`) lists `vq=14` (140M) rows `[14]`/`[15]` only for `fps_cls=3` (24p), with no stock `fps_cls=2` (25p) row, so 25p 140M returns `rate_class=0` unless the card-speed check is disabled or `norm_fps` maps `2 -> 3` | **Yes: memory only** |
| `pal25_hevc422_putback.cmd` | Puts `pal25_hevc_422_s3_v1` back (`l38` restores `appFw.so` VPC `7 -> 2`) | Yes: memory only |
| `nrmenu_check.cmd` | **READ-ONLY** check (`n36`) for `nrmenu_s3_v1`: verifies all 13 seg0 + 2 data guards, leaf `0x43f` (`0x5874450`), rows `0xcce..0xcd2` (`0x3f93f38`), Custom Key `gid=0x03` slot 6, 2560p playback classifier (`0x2491b00..0x2491b0c`, `0x2dbae7c..0x2dbae84`), 4 callback pointers, and 2 event tree nodes; zero writes | No |
| `nrmenu_apply.cmd` | **Video NR native menu + Custom Key + 2560p playback classifier (OFFLINE-EMULATED ONLY — NOT YET RUN ON PHYSICAL HARDWARE):** `n36` check + `n37` (`appFw.so` volatile RAM `PB_BLOCK` with async/cache-safe `nr_get()` — zero DMA inside Menu getter): adds Video NR (`Stock NR` / `NR Off` / `NR+LIM Off` / `3DNR Off` / `Spatial Off`) + Custom Key (`gid=0x03` slot 6) + 2560p playback classifier (`3840x2560` -> `is_4k=1`, `classify=2`). Combinable via `--nr-menu` | **Yes: memory only** |
| `nrmenu_putback.cmd` | Puts `nrmenu_s3_v1` back (`n38` restores leaf, rows, Custom Key, 2560p classifier, tree nodes, and M-labels) | Yes: memory only |

Nothing in this kit writes to the camera's firmware or to its settings.

## Before you start

1. The camera's menu must show **Ver. 5.01** (Setup, Setup Option, Version). On any other version, stop and tell us the version.
2. **USB Connection Mode: Mass Storage.** If asked on connection, choose **Image Transfer (MSC)**.
3. A charged battery. Do not record or play back while a step runs.

## Windows, once

1. Install Python 3.10 or later from python.org (with the "py launcher").
2. Run `windows/setup.cmd`.
3. Install the libusb-win32 driver for the camera with [Zadig](https://zadig.akeo.ie): Options, List All Devices, pick the camera, choose libusb-win32, Replace Driver. The first run switches the camera to service mode, where it shows up as a new device (054C:0336): install the driver for that one too, then run the step again.

## macOS, once (new, not run on an A7S III yet)

The macOS kit is the A7 IV kit's macOS port, carried over unchanged apart from the launcher names. It runs the same scripts as Windows (`windows/tools`).

1. Python 3.9 or later: the one macOS offers with the Xcode Command Line Tools (run `xcode-select --install` in Terminal) works, or install it from python.org.
2. Double-click `macos/setup.command`. It sets up Python and the USB library the scripts use. No Homebrew and no driver are needed.
3. Each Windows launcher has a macOS twin with the same name: `macos/check_readonly.command`, `dump_info.command`, `open_gate_apply.command`, `open_gate_apply_no_meta.command`, `open_gate_apply_no_screen.command`, `open_gate_putback.command`, `screen_putback.command`. Everything below that says `.cmd` works the same with the `.command` file.

Each live run asks for your Mac password: macOS keeps its own driver on the camera's USB connection, and only an administrator can hand the camera over to the script. The script unmounts the camera's memory card first; it does not erase anything on it. The results go to the same `windows/camera_private` folder.

If macOS refuses to open a .command file ("unidentified developer" or "could not verify"), open System Settings > Privacy & Security, scroll down and click "Open Anyway". Or open Terminal, type `bash` and a space, drag the .command file into the window, and press Return.

## Android (new, not run on a camera yet)

**App 1.0 (kit 1.0, 2026-12-06):** a **Big 6 Home Screen** card: a box that adds the Big 6 key (`--big6`) as the last step of **Apply to camera** (and its put back first in **Put back**), and the buttons **Apply Big 6 only** / **Put back Big 6** (`G37` / `G38`; works on an A7S III). An **About** section under *Tools* shows the kit, its build id, the app version, the licence and the credits.

**App 0.9:** Adds the **Animal Eye AF** switch and standalone **Apply Animal Eye AF only** / **Put back Animal Eye AF** buttons (`A16`, `A17`, `A19`, `A20`; emulated in Unicorn, not run on a camera yet).

**App 0.7 (2026-11-29): the corrected 4224 × 2816 state.** The 4224 × 2816 choices now use the output-planes step `N16` in place of `D16` (see the top of this page: `D16` froze movie mode). Nothing else changed; the app carries exactly this commit's `windows/tools`. Not run on a phone yet.

**App 0.6 (2026-11-29): fixes "the camera leaves USB after the first step".** On a phone, the one-step apply often stopped at its first step with *"The write got no answer"*, and the camera then dropped off USB. The kit was not at fault, and neither was the camera. The phone sent each library to the camera in a single USB transfer, and Android often could not set aside one 52 KB block of memory for it. The failing transfer was always the read-only check's library (52 KB) or the dump's (55 KB). The step libraries are 33 KB or smaller and never failed, which is why *Replug between steps* worked. The 4224 × 2816 apply starts with the same check, so it could fail the same way: it was lucky in your runs. The app now sends every transfer in pieces of 16 KB, as a PC does. The camera receives exactly the same data. New switch **Remember firmware** (on by default): type 5.01 once, and later runs answer the firmware question by themselves (the log still shows the answer). Switch it off to be asked every time. Only 5.01 is ever remembered, and the camera's identity check still runs in every session. *Type YES to write* is still asked every time. Not run on a phone yet.

**App 0.5 (2026-11-29): new screen.** It scrolls at any text size, with *Setup* and *Log* tabs; *Self-test*, *Dry run*, *USB devices* and *Export logs* are under *Tools*; a run shows its last line, whether the camera is on USB and then the result in a bar at the bottom, and *Share zip* sends the exported logs from the phone. The buttons run the same steps as before.

`android/A7SIII-OpenGate.apk` runs this kit from a phone connected to the camera by USB-C (or an OTG adapter). It carries exactly the files in `windows/tools` of this commit and runs them unchanged; only the USB access, the dialogs and the folder for the results are the phone's.

1. Install the APK (allow installing from unknown sources). It installs beside the A7 IV app; they do not share anything on the phone.
2. Set the camera as for the PC (below), and also **USB Power Supply: Off**, or it charges from the phone.
3. **Apply to camera** (app 0.4: the read-only check runs first in the same USB connection, and nothing is written unless it says READY; **Read-only check** alone is still there). The "Movie check after apply" box (ticked) gives the closing read-only session, "Replug between steps" the old one-connection-per-step way. The "Screen steps" box chooses between the five-step apply (ticked) and the three open-gate steps only. The "MP4 headers" box (app 0.2, ticked by default) applies `L19` with 3840 × 2560 headers; untick it for `--no-meta` (`N19`, headers stay 3840 × 2160). **Put back** undoes either.
4. When Android asks to open *A7S III Open Gate* for the camera, tick **Always** and press OK. It comes up twice: once in Mass Storage, once in service mode.
5. When the log says **unplug and plug in again**, do that with the phone cable. Never switch the camera off.
6. **Stop waiting** ends a wait for the camera. It never interrupts a step that is talking to the camera.
7. Afterwards, **Export logs** writes a zip to `Download/A7SIII-OpenGate/` on the phone: send that zip back.

**App 0.3 (2026-11-28):** a list under the two boxes chooses the state that **2. Apply to camera**, **Put back** and **Dry run** work on: 3840 × 2560 (the default), 4224 × 2816, 4224 × 2816 at 300 Mbps, or the real-rows test. The three new ones have not run on a camera. Use **Put back** with the same choice the apply was made with.

**Self-test** and **Dry run** need no camera and send nothing.

### One step: everything in one USB connection

Since 2026-11-29 every step goes to the camera in **one** USB connection: no unplugging and replugging between steps, and much faster. The apply starts that connection with the read-only check: nothing is written unless it says READY, so `check_readonly` beforehand is no longer needed (it still works on its own). The steps and their checks are the same as before; the session stops at the first step that does not complete. Before anything is sent, the whole plan runs once on the simulated camera.

Several steps in one connection have worked on an A7 IV and on an FX2, but this kit's build of it has not run on a A7S III yet. If your camera stops at step 2 with "no result was read", pull the battery for 10 seconds and apply again the old way: `--replug` on the command line, or the "Replug between steps" box in the app and the desktop window. Where the steps below say to unplug and replug between steps, that is now only with `--replug`.

**Movie check after apply** (`--movie-check`, ON by default on this camera): after the apply, one more session that only reads, taken in movie mode after an unplug and replug. It is what corrected the glitchy live view after the apply in every test so far (see step 5 below). `--no-movie-check` leaves it out.

### Desktop window (Windows and macOS)

A window with this kit's write launchers and their options as buttons and boxes: `windows/open_gate_window.cmd` or `macos/open_gate_window.command`, after the setup script. It runs the same script as the launchers, and shows the command line it runs. The firmware version and YES questions come up as dialogs. On a Mac it asks for your password for the apply, as the .command launchers do. **Self-test** and **Dry run** send nothing. See `desktop/README.md`, which also explains how to build a packaged app.

## The read-only steps

Each launcher asks for the firmware version the menu shows. Each run makes a new folder in `windows/camera_private`.

- **Check or dump in the stills state:** dial on stills, connect, run the launcher.
- **Dump of the 4K state:** set File Format XAVC S 4K (or XAVC HS 4K) at 24p, APS-C/Super 35 off, S&Q off, SteadyShot not on Active. Dial on movie, record a few seconds, stop. **Leave the dial on movie**, connect, run `dump_info.cmd`.

What they do to the camera: they switch it to service mode, write one small program file to the service partition, which the camera loads once, and delete that file again in the same session. The program only reads and creates one file, its report, on the camera's RAM disk. Its source is `windows/tools/camera_tests/CT6_memory_read_check/helper_s3/s3read.c`.

## The write step

**What it changes.** Five groups of bytes in the running camera's memory, one per step:

1. The sensor read-out and the two 4K picture records of the image processor: full sensor height instead of the 16:9 band.
2. One size word: 3840 × 2160 becomes 3840 × 2560.
3. The encoder's tables for XAVC HS 4K and XAVC S 4K at 23.98p and 25p.
4. The screen: the height of a 16:9 picture on the rear screen and in the viewfinder goes from width × 9/16 to width × 2/3, and the focus frames are told where the picture now is. The live view is a 16:9 frame holding the whole sensor area, so this shows it at its true 3:2 shape, with thin black bars above and below (both screens are 4:3).
5. The C3 key: a small routine in the camera's application. In movie mode each press steps the preview (see "The C3 preview").

Each step first checks that every byte it is about to change holds its stock value, writes, reads back, and undoes its own writes if anything does not match. `open_gate_apply_no_screen.cmd` runs only the first three.

**What we do not know yet.** Why the live view is glitchy when movie mode is entered from stills (see "The glitchy live view"). How exposure and autofocus behave. Whether XAVC S 4K records as well as XAVC HS 4K did. The sensor is read more slowly in this mode: expect more rolling shutter (about 26 ms top to bottom).

**While it is applied**

- Use only XAVC HS 4K or XAVC S 4K at 24p. **60p distorted the picture and crashed the tester's camera**; other formats, frame rates, S&Q and APS-C/Super 35 are likely to fail or hang too.
- C3 does nothing else in movie mode. In stills and playback it is unchanged, whatever it is assigned to.
- Every 16:9 picture on the rear screen and in the viewfinder takes the chosen shape, so other movie formats look squeezed there. HDMI is not changed.
- **Do not switch the camera off:** on the tester's camera the power switch removes the patch, and it has to be applied again.

**How to run it**

1. In the menu, set File Format XAVC S 4K (or XAVC HS 4K) and 24p. APS-C/Super 35 off, S&Q off.
2. Switch the camera off and on, or pull the battery for 10 seconds, so that nothing of an earlier kit is left. **Dial on stills.** Do not go into movie mode yet.
3. Connect USB and run `windows/open_gate_apply.cmd`. It asks for the firmware version and for a typed YES, then runs the read-only check first, in the same USB connection, and writes nothing unless it says READY (with `--replug`, the old way, your newest saved check or dump must say READY).
4. It runs the five steps in that one connection (with `--replug`, between steps it asks you to unplug and replug the USB cable). **Do not switch the camera off and do not pull the battery** until the script says it is finished: either one removes what was applied.
5. After the five steps the script asks for one more session, which only reads. **Turn the dial to movie, unplug USB, and plug in again.** The script then runs the read-only dump by itself. The live view is glitchy between the unplug and the replug; this session corrects it. **Do not press C3 before it has finished.**
6. When it says so, unplug. The live view should be right, at 3:2.
7. Record 20 to 30 seconds, stop, and play the clip back.
8. To return to stock: switch the camera off and on (on the tester's camera), battery out for 10 seconds, or `open_gate_putback.cmd` with the preview at 3:2.

**The C3 preview**

In movie mode, each press of C3 steps the preview on the rear screen and in the viewfinder. The recorded file does not change.

| Press | Preview | For | Rows of 600 |
|---|---|---|---|
| start | 3:2 | normal lenses | 534 |
| 1 | 2:1 | 1.33x anamorphic | 400 |
| 2 | 2.25:1 | 1.5x anamorphic (**new in this kit, not run yet**) | 354 |
| 3 | 2.4:1 | 1.6x anamorphic | 332 |
| 4 | 3:2 again | | |

Each height is worked out from the screen's width alone, so these are the shapes on the screen. 3:2, 2:1 and 2.4:1 have run on a camera. The 2.25:1 state is the same routine with one more entry in its tables.

**The glitchy live view**

What the tester found on 2026-11-22, with this kit's sensor step:

- When movie mode is entered from stills, the live view is glitchy: purple, with the lower part fully black.
- Starting a recording corrects it. So does a read-only dump session with the dial on movie, which is why the apply ends with one.
- It stays right until the next visit to stills. Coming back to movie it is glitchy again.

So for now: **after every return from stills to movie, start and stop a short recording.** The file itself was right in every test. The cause is not found. Our reading, not shown: the sensor does not take up its full-height mode on a live switch from the stills live view, and does when its picture is started afresh.

**If the camera restarts by itself** at any point: do not pull the battery. Turn the dial to stills, connect USB, run `windows/dump_info.cmd`, and only then pull the battery for 10 seconds.

**Please send back**

- The zipped `windows/camera_private` folder.
- What each C3 press shows, the 2.25:1 preview above all, and whether the focus frames and the tracking box are drawn in each preview.
- What the viewfinder shows.
- **One check after a power-off.** When you are done: switch the camera off and on with the power switch (no battery pull), dial on stills, run `windows/check_readonly.cmd`, and include that folder. It tells us whether the power switch removes every part of the patch or only the part that makes the picture.
- **Two things about the glitch, if you can:** a phone photo or short video of the rear screen while it is glitchy; and whether pressing the playback button and returning to shooting, instead of recording, also corrects it.
- Your settings, if any changed since your last test: file format and record setting, frame rate, NTSC or PAL, SteadyShot.

**If the camera misbehaves** (grey lines, flicker, restart, freeze, recording that stops by itself, a freeze on a C3 press): do not pull the battery straight away if the camera still responds. Turn the dial to stills, connect USB, run `dump_info.cmd`, and send the folder. Then pull the battery for 10 seconds. If the camera does not respond at all, just pull the battery. `open_gate_apply_no_screen.cmd` applies open gate without the screen steps.

**If the apply stops part-way:** it says at which step. Pull the battery for 10 seconds to be sure of the camera's state, and send the folder.

**To remove only the screen steps:** press C3 until the preview is back at 3:2, turn the dial to stills, and run `windows/screen_putback.cmd`.

## Big 6 Home Screen (optional, kit 1.0, works on an A7S III)

Sony's HOME function on the movie custom keys, so a key opens Sony's **Big 6 Home Screen** (the FX cameras' screen: frame rate,
shutter, ISO, white balance, iris and the picture look). It is a port of the A7 IV kit's `big6_v1`.

- **What it writes:** three bytes of the camera's custom-key table in `appFw.so`'s memory (`0x3f0ee8e`, `0x3f0ee8f`, `0x3f0ee93`: the
  A7S III's column 6, movie key types `0xe`, `0xf` and `0x13`), one step `G37` (design `big6_s3_v1`). `G38` puts them back, `G36` only
  reads them. Each library checks the old value of every byte first and refuses anything else, and reports its build id, which the
  runner checks.
- **Where it stands:** **works on an A7S III** (2026-12-09), as on the A7 IV. It was built and emulated first (30/30 on the A7S III's
  own firmware).
- **How to use it:** run `big6_apply.cmd` (alone, or on top of an applied open-gate state), or tick `--big6` on any apply (it is the
  last step). Then **MENU > Setup > Custom Key (movie)**, a key other than C3 > **HOME**. In movie that key opens the Big 6 screen; the
  same key, or the dial on stills, leaves it. Sony shows a caution where it is not allowed (stills, Direct Rec).
- **On this camera the power switch removes the patch**, as it removes the open-gate steps; a battery pull (10 seconds) does too. HOME
  is then no longer in the key lists, but **a key already set to HOME keeps that setting and still opens the Big 6 screen**, without
  applying the step again. The Custom Key menu may show that key as blank. To stop it, set the key to another function.
- `big6_putback.cmd` puts it back: HOME leaves the key lists. A key already set to HOME keeps it, as above.
- Please report anything that does not work as described here.

## Experimental: Blackmagic RAW to a Video Assist (built, not run)

A request from a user: the FX3 (firmware 7.00 and later) can send RAW over HDMI to a Blackmagic Video Assist 12G HDR (firmware 3.22
and later), which records it as Blackmagic RAW. The A7S III has the same sensor. Could it pass itself off as an FX3? This step tries that.

**Where it stands: built and checked in emulation only. It has not run on any camera, and no Video Assist has seen it.** It is also
the first step in this kit that writes new *code* into the camera's coprocessor, not just data. Expect it may not work the first time.

- **What it does, while applied:**
  1. The camera reads the recorder's description (EDID) when the HDMI cable goes in. A stock A7S III knows only Sony's raw-recorder
     block (the one Atomos recorders send). The step also accepts the Blackmagic one, as the FX3 does.
  2. Each frame's RAW metadata (ISO, white balance, lens, colour) is sent as the FX3 sends it to a Blackmagic recorder: the
     Blackmagic packet layout, the FX3's Blackmagic camera id (`0x501`) and the camera's own serial number. The packet code is ported
     from Sony's FX30 firmware (the same code as the FX3's). In emulation it gives the same bytes as the FX30's own code, for every case
     tried.
  3. The Atomos path is unchanged: with an Atomos recorder the camera behaves as stock.
- **What it writes:** step `M16` (design `brawmeta_s3_v1`). It writes 2,165 bytes of new code into free space after the coprocessor's
  code (`0xae3100`, below the `ddxbase` cave at `0xae3f40`, so both can be applied together). Then it writes three hook words, each
  checked against its stock value and its neighbours first. `M17` (`brawhooks_s3_v1`) puts the three hooks back. Nothing goes to flash
  or to the camera's settings.
- **How to try it:**
  1. A charged battery, the camera on, the HDMI cable **unplugged**.
  2. Run `windows/braw_apply.cmd` (or `macos/braw_apply.command`, or the window's *Blackmagic RAW metadata* action). It can go on a
     stock camera or on top of an open-gate state.
  3. Unplug USB, plug the HDMI cable into the Video Assist, and turn on RAW output in the camera's HDMI settings if it is offered.
- **Please report** (photos help):
  - whether RAW output is offered with the Video Assist attached, and whether it was before the step;
  - what the Video Assist shows (signal, camera name, RAW) and which codecs it offers;
  - if Blackmagic RAW is offered, a 10-second clip, whether it plays, and what DaVinci Resolve shows as camera, ISO, white balance and
    lens;
  - the folder in `camera_private`.
- **To take it out:** `braw_putback.cmd`, or switch the camera off (on this camera the power switch removes every step), or pull the
  battery for 10 seconds. If the camera hangs or restarts, pull the battery; nothing is kept.
- **Known limits:**
  - The A7S III's metadata has no frame-rate or shutter fields that the packet uses, so those are sent as 0.
  - The firmware version sent is the FX3's 7.02, a guess.
  - The Video Assist may check things the camera cannot fake. Only a real run will tell. Details and the address map are in
    `PORT_NOTES.md`.
- Blackmagic Design, Video Assist, Blackmagic RAW and DaVinci Resolve are trademarks of Blackmagic Design. This kit is not made,
  approved or supported by Blackmagic Design or Sony.

## If something stops

Every stop prints a reason and "Nothing was sent" or what was sent. Please send that text. Common ones:

- *the camera is in service mode but that device has no libusb driver yet*: expected on the first run. Do the Zadig step for the new device and run again.
- *DeviceInfo.xml is not the file of the 5.01 update*: another firmware or model. Nothing further is sent.
- *The service partition is not mounted (status 0x10000004 ...)*: on some A7S III 5.01 units `/tmp/jiritsu` does not exist, because `/tmp` is persistent flash (`/dev/nflasha10`) and nothing at start-up creates it, while `GET_FILE2` tries to mount `/dev/nflasha6` there without creating the folder first. The kit now handles this lazily: if the first read of `DeviceInfo.xml` returns `0x10000004`, it sends `JIRITSU_MOUNT` (`00 00`) once to create `/tmp/jiritsu` and mount it, reads again, and unmounts (`00 01`, which removes `/tmp/jiritsu` again) when the session ends. Cameras that already have `/tmp/jiritsu` receive zero extra packets. If `JIRITSU_MOUNT` itself fails, the session stops with its status and writes nothing. (Same mechanism confirmed on ZV-E1 2.02 by `ynwkiff` / OpenGate Studio `v0.3.2-alpha`.)
- *a libJit.so is already on the service partition*: a session broke half-way. Replug, and run the same step with `--remove-only`.

## What is in here

- `windows/`: the launchers, `setup.cmd`, and `tools/` (the scripts, the pinned program files, their source, the patch designs, and the C3 routine's source in `tools/modding/lcdcycle_s3`).
- `macos/`: `setup.command` and one `.command` launcher per Windows launcher; they run `windows/tools`.
- `android/A7SIII-OpenGate.apk`: the phone app, carrying `windows/tools` as published here.
- `desktop/`: the desktop window (`open_gate_window.py`; `kit_options.json` lists this kit's launchers and options; `desktop/README.md`); `windows/open_gate_window.cmd` and `macos/open_gate_window.command` start it.
- `windows/tools/modding/braw_s3/`: the source of the experimental Blackmagic RAW step's coprocessor code.
- `PORT_NOTES.md`: how the A7 IV patch maps onto the A7S III, what is verified and what is not.
- `LICENSE`, `NOTICE`: the licence and its additional terms (below).

## Licence and credit

Copyright (C) 2026 Arcane Lantern — https://github.com/ArcaneLantern

Licensed under the GNU General Public License, version 3 only (GPL-3.0-only), with additional terms under section 7. See [LICENSE](LICENSE) and [NOTICE](NOTICE).

If you use this work, or anything taken from it (code, designs, patch sites and values, helper libraries, findings), including a port to another camera:

- keep the copyright line and the link above, and the LICENSE and NOTICE files;
- credit **Arcane Lantern** with a link to https://github.com/ArcaneLantern, in your source, your README and where your program shows its legal notices;
- mark your changes, and don't present this work, or a work based on it, as your own original work or claim copyright in it;
- keep the licence: a work based on this one stays GPL-3.0-only with the NOTICE terms, so it can't be relicensed (MIT, Apache or closed source);
- don't use the name Arcane Lantern, or our contributors' names, to promote your work or in its name: "based on Arcane Lantern's work" with the link is the credit to give.

Contributors keep the copyright in their own contributions (see NOTICE). Not affiliated with Sony. This kit comes with ABSOLUTELY NO WARRANTY; patching a camera is at your own risk.

Built on [Sony-PMCA-RE](https://github.com/ma1co/Sony-PMCA-RE) (vendored under `windows/tools/third_party`, MIT licence).
