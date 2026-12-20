# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
"""A7S III (ILCE-7SM3) firmware 5.01: apply, or put back, the open-gate state in the camera's MEMORY.

  python s3_apply.py apply    [--no-screen] [--no-meta] [--dry-run]
  python s3_apply.py putback  [--no-screen] [--dry-run]
  python s3_apply.py screen | screen-putback  [--dry-run]
  python s3_apply.py apply4224   [--no-screen] [--no-meta | --rate300] [--dry-run]     the 4224x2816 state (NOT RUN ON A CAMERA YET)
  python s3_apply.py putback4224 [--no-screen] [--rate300] [--dry-run]
  python s3_apply.py realrows | realrows-putback [--no-screen] [--no-meta] [--dry-run]  its first half alone, into the proven 3840x2560 file
  python s3_apply.py animal-eye-af | animal-eye-af-putback [--dry-run]                  Animal Eye AF in video (emulated, not run on a camera yet)
  python s3_apply.py big6 | big6-putback [--dry-run]      (or --big6-only / --big6-putback)  the Big 6 Home Screen key alone (below)
  python s3_apply.py braw | braw-putback [--dry-run]      Blackmagic RAW metadata to a Video Assist (EXPERIMENTAL, NOT RUN ON A CAMERA; below)
  every form also takes --selftest, --replug, --movie-check / --no-movie-check, --animal-eye-af, --big6 (below)

ONE USB CONNECTION (since 2026-11-29). Every step of a form goes to the camera in ONE service session (one_session.py, the engine the A7 IV
kit uses; it generalises a contributor's fx2_batch.py, which ran on an FX2): one wait for the camera as a USB drive, then each pinned
library in turn, each through the runner's own per-library body, the session stopping at the first step that is not DONE or NOTHING TO DO.
An apply (and screen) starts that session with the read-only check (s3read_v9): nothing is written unless it says VERDICT READY, so no
separate check session is needed first. Before the live session the whole plan runs on the simulated camera.
  --replug         the old way: each step in its own USB session, with an unplug and replug of the cable in between; it then starts only
                   if the newest SAVED check says READY.
  --movie-check    ON by default on this camera: after an apply (or screen), one more session that only READS (a dump), taken with the
                   dial on MOVIE. It is what corrected the glitchy live view after the apply in every test so far. --no-movie-check (or
                   the earlier --no-movie-session) leaves it out.
  --dry-run / --selftest   each step's dry run or self-test, then the whole plan as ONE session on the simulated camera. Nothing is sent.

THE DEFAULT STATE OF THE A7S III (the owner, 2026-11-23): open gate with the screen steps. On one tester's camera
(2026-11-22) it records a true 3840x2560 file of the whole sensor area, the rear screen shows the picture at 3:2, and
C3 steps the preview. New in this kit: MP4 header height (3840x2560 in tkhd, stsd, PROF) in L19 v2, and a fourth C3 preview, 2.25:1 for 1.5x lenses.

  apply    five steps (in one USB session; with --replug each its own): L5 sensor side (ogsq_s3_v5), L16 output size (outsz2560_s3_v1),
           L19 encoder side and MP4 header height (ogfile2560_hs_s_s3_v2), S16 rear screen and viewfinder at 3:2 with the focus frames
           (lcdratio32_s3_v1), C19 the C3 key steps the preview 3:2 -> 2:1 -> 2.25:1 -> 2.4:1 in movie mode
           (lcdcycle_s3_v3). Afterwards: XAVC HS 4K or XAVC S 4K at 23.98p only. With --no-screen only the first three.
           --no-meta: N19 (ogfile2560_hs_s_s3_v1) instead of L19, leaving MP4 headers at 3840x2160.
           A step that finds its bytes already applied says NOTHING TO DO and counts as passed.
  putback  the reverse: C20, S17, L20, L17, L6 (with --no-screen the last three). L20 also puts back an apply made with
           --no-meta. The screen part needs the preview at 3:2: press C3 until it is. A cold boot (battery out for 10 seconds) also undoes everything.
  screen / screen-putback   only the two screen steps (S16, C19) or their put back (C20, S17).

The MP4 header height (L19 v2, matching the A7 IV and ZV-E1): the file's tkhd, its stsd entry and Sony's PROF box say 3840x2560, so
editors open it at 3:2 without a remux (preserving Sony gyro metadata). Sony's XML (M01.XML beside the file, and the one inside it)
still says 3840x2160 16:9. Warm power-switch warning (Issue #3): switching the camera off and on without pulling the battery can leave
the main-processor encoder side (av-cam.bin and libmpr.so, including MP4 headers) applied while coprocessor sites reset to stock.
Pull the battery for 10 seconds to return everything to stock.

THE 4224x2816 STATE (2026-11-28; output planes corrected 2026-11-29, NOT RUN ON A CAMERA): the central 4224 x 2816 of the sensor's
4240 x 2832, pixel for pixel (8 columns and 8 rows left out at each edge; a 4240-wide picture is refused by the camera's scaler, whose two
units each need a width that is a multiple of 32).
  apply4224  four steps, then the two screen steps: N16 output planes (dmm7slot_s3_v2: the planes of the 4K layout grow from
             13,271,040 to 14,942,208 bytes, and the HD layout's last unused slot becomes a spacer so that its 4K plane fits; the first
             kit's D16 left that layout over its memory block and movie mode froze), H5 sensor side with the first stage passed one to one
             (ogh2816_s3_v1: ogsq_s3_v5's sensor cells; front end 4240 x 2816; sampling ratio 27/32), K16 output size 4224 x 2816
             (outsz4224_s3_v1), K19 encoder side on both encoder cores and the MP4 header size (ogfile4224_s3_v1).
             --no-meta: J19 instead of K19 (the MP4 headers keep 3840x2160). --rate300: R19 instead of K19 (the 100M record
             settings record at 300 Mbps; use a V60 / V90 or CFexpress card).
  putback4224  the reverse: C20, S17, K20 (R20 with --rate300), K17, H6, N17 (N17 also puts back the first kit's D16).
  realrows   N16, H5, L16, L19 and the screen steps (N16 expands the output planes to 14,942,208 bytes so the 4240x2816 sensor output does not overflow the stock 13,271,040-byte plane at 0x0024bd82): the new sensor side alone, with the proven 3840x2560 output size and encoder side.
             The file is 3840 x 2560 as in the default state, made from 4224 x 2816 real pixels at scale 1.1 both ways (the default
             state squeezes the rows to 2,392 first). realrows-putback undoes it (ending with N17).
The three states share sites: put one back (or pull the battery for 10 seconds) before applying another. A step of one state on a
camera holding another writes nothing and says so.

BIG 6 HOME SCREEN (kit 1.0, big6_s3_v1; port of the A7 IV's big6_v1): Sony's HOME function on the movie custom keys. Then MENU > Setup >
Custom Key (movie), a key other than C3 > HOME: in movie that key opens Sony's Big 6 Home Screen (frame rate, shutter, ISO, white balance,
iris, picture look); the same key, or the dial on stills, leaves it. Three bytes of appFw.so's custom-key table (G37; G38 puts them back).
  Ran on an A7S III: works (as on an A7 IV). A key set to HOME keeps that setting after a cold boot and still opens the Big 6 screen,
  even before the step is applied again; the Custom Key menu may show it as blank. To stop it, set the key to another function.
  --big6           one more step at the very end of an apply (after everything else); with a put back, its put back first.
  --big6-only      the Big 6 step alone (the form big6), standalone or on top of an open-gate state; other open-gate choices are left out.
  --big6-putback   its put back alone (the form big6-putback). A key already set to HOME keeps it and still opens the Big 6 screen.
  On this camera the power switch removes the patch, as it does the open-gate steps: after switching off, apply it again.

BLACKMAGIC RAW METADATA TO A VIDEO ASSIST (2026-12-10; EXPERIMENTAL: NOT RUN ON A CAMERA OR WITH A VIDEO ASSIST):
  braw          one step, M16 (brawmeta_s3_v1): new code in the coprocessor (2,165 bytes in the free space after its code, below the
                ddxbase cave), then three hooks. While it is applied, an HDMI recorder that announces itself as a Blackmagic RAW
                recorder (Video Assist 12G HDR, firmware 3.22 or later) is taken as a RAW recorder, and the camera sends it the
                Blackmagic metadata packets an FX3 (firmware 7.02) sends, with the FX3's Blackmagic camera id. The packets come from
                the FX30's own code, ported, and match it byte for byte in emulation. Standalone: it does not need an open-gate state
                and changes none. Apply it BEFORE plugging in the HDMI cable (the camera reads the recorder's description when the
                cable goes in), then plug in and choose RAW output in the camera's menu if it is offered.
  braw-putback  M17 (brawhooks_s3_v1): the three hooks back to stock. The code stays in the free space, unused, until power-off.
  The power switch (or a battery pull) removes it, as everything else here.

Rules it keeps:
- An apply writes nothing unless the read-only check of this kit (s3read_v9) says VERDICT READY: the check in the same USB connection
  (default), or with --replug the newest saved check.
- It stops at the first step that does not end in DONE or NOTHING TO DO, and says what state that leaves.
- Each step is one pinned library; the runner (s3_run.py) refuses any other bytes.
Nothing is written to a firmware file or to the camera's settings. What is written lives in the running camera's
memory. A cold boot (battery out for 10 seconds) removes it. Keep the camera switched on from the first step to the last.
"""
import argparse
import contextlib
import json
import platform
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "CT1_usb_first_contact"))
sys.path.insert(0, str(HERE))
import ct1_common as c  # noqa: E402
import s3_run  # noqa: E402

FIRMWARE = s3_run.FIRMWARE
KIT_NAME = "A7S III open gate test kit"
KIT_VERSION = "1.0"                              # shown by every launcher; the app's versionName goes with it
KIT_BUILD = "0a87f0ef7f662a9f6288584e93f0d6e8"   # this kit's build id (also in ct1_common.py: every session manifest records it)
CREDIT = ["%s %s (build %s) - Copyright (C) 2026 Arcane Lantern, https://github.com/ArcaneLantern" % (KIT_NAME, KIT_VERSION, KIT_BUILD),
          "GPL-3.0-only with additional terms (see NOTICE). No warranty: patching a camera is at your own risk."]
STEPS = {"apply": ("L5", "L16", "L19"), "putback": ("L20", "L17", "L6"), "screen": ("S16", "C19"), "screen-putback": ("C20", "S17"),
         # the 4224x2816 state (memory first, as the FX6 kit) and its first half alone into the 3840x2560 file
         # N16 / N17 since 2026-11-29 (F1263): D16 put the HD layout over its block and movie mode froze; D16 / D17 stay pinned, unused
         "apply4224": ("N16", "H5", "K16", "K19"), "putback4224": ("K20", "K17", "H6", "N17"),
         "realrows": ("N16", "H5", "L16", "L19"), "realrows-putback": ("L20", "L17", "H6", "N17"),
         "nr-off": ("V16", "Y16"), "nr-putback": ("Y17", "V17"),
         "animal-eye-af": ("A16", "A19"), "animal-eye-af-putback": ("A20", "A17"),
         # Open-gate dead/hot-pixel fix (ddxbase_s3_v1; offline-emulated only, NOT yet run on a physical A7S III)
         "ddxbase-check": ("B15",), "ddxbase": ("B15", "E16", "B16"), "ddxbase-putback": ("B17", "E17"),
         # Big 6 Home Screen (big6_s3_v1, kit 1.0): works on an A7S III
         "big6": ("G37",), "big6-putback": ("G38",),
         # Blackmagic RAW metadata to a Video Assist (brawmeta_s3_v1; EXPERIMENTAL, NOT RUN on a camera or with a Video Assist)
         "braw": ("M16",), "braw-putback": ("M17",),
         # 4-Axis Anamorphic IBIS Roll Lock (ibisroll_s3_v1; OFFLINE-EMULATED ONLY — NOT YET RUN ON PHYSICAL HARDWARE)
         "ibis-roll-lock": ("r16",), "ibis-roll-lock-putback": ("r17",),
         # Cine EI suite (cineei2 + ceiiso + bkclamp3; offline-emulated only, NOT yet run on physical hardware)
         "cineei-check": ("o40", "t40", "i36"),
         "cineei": ("o40", "t40", "i36", "o41", "t41", "i37"),
         "cineei-putback": ("i38", "t42", "o42"),
         # 12MP 3840x2560 59.94p / 50p open gate (OFFLINE-EMULATED ONLY - not yet tested on physical hardware; layered on L5 + L19)
         "og60": ("V5", "Y19", "Z19"), "og60-putback": ("Z20", "Y20", "V6"),
         "hs422": ("Z19",), "hs422-putback": ("Z20",),
         # 4K 100p/120p Gyroflow metadata (gyro120_s3_v1; OFFLINE-EMULATED ONLY — not yet tested on physical hardware)
         "gyro-120p": ("W19",), "gyro-120p-putback": ("W20",),
         # FX2-style AWB priority (volatile CP RX LDRB.W overrides, zero backup writes; OFFLINE-EMULATED ONLY; lens-compat-bypass absent on ILCE-7SM3 5.01)
         "awbprio": ("w16",), "awbprio-putback": ("w17",),
         "awbprio-88": ("x16",), "awbprio-88-putback": ("x17",),
         # LUT Custom Keys unlock (lutck_s3_v1, 8 flag bytes in appFw.so, Still=0; OFFLINE-EMULATED ONLY)
         "lut-custom-keys": ("q16",), "lut-custom-keys-putback": ("q17",),
         # Wave 24A opt-in parity (OFFLINE-EMULATED ONLY; 0 write and 0 guard overlap with existing steps)
         "histogram-level-overlay": ("HL16",), "histogram-level-overlay-putback": ("HL17",),
         "lcd-display-cal": ("DC16",), "lcd-display-cal-putback": ("DC17",),
         "desqueeze-photo-protect": ("DP16",), "desqueeze-photo-protect-putback": ("DP17",),
         "video-nr-off": ("VN16",), "video-nr-off-putback": ("VN17",),
         "og-remaintime-300m": ("RT16",), "og-remaintime-300m-putback": ("RT17",),
         # HDMI 3:2 framing + Cinema OSD (hdmi32_s3_v1 / hdmi32_pro_s3_v1; OFFLINE-EMULATED ONLY - NOT YET RUN ON PHYSICAL HARDWARE)
         "hdmi32-check": ("m43",), "hdmi32": ("m43", "m44"), "hdmi32-putback": ("m45",),
         "hdmi32-pro-check": ("m46",), "hdmi32-pro": ("m46", "m47"), "hdmi32-pro-putback": ("m48",)}
APPLIES = {"apply": "putback", "apply4224": "putback4224", "realrows": "realrows-putback"}     # the open-gate states and their put backs
NR_STATES = ("nr-off", "nr-putback")
ANIMAL_EYE_STATES = ("animal-eye-af", "animal-eye-af-putback")
DDX_STATES = ("ddxbase-check", "ddxbase", "ddxbase-putback")
BIG6_STATES = ("big6", "big6-putback")
BRAW_STATES = ("braw", "braw-putback")                       # standalone: no read-only check (its sites are not the open-gate ones)
BIG6_STATUS = ["Ran on an A7S III: works (as on an A7 IV).",
               "A key set to HOME keeps that setting after a cold boot and still opens the Big 6 screen; set it to another function to stop it."]
BIG6_NOTES = ["MENU > Setup > Custom Key (movie): set a key other than C3 to HOME (C3 keeps the preview cycle).",
              "In movie, that key opens Sony's Big 6 Home Screen: frame rate, shutter, ISO, white balance, iris and the picture look.",
              "The same key, or the dial on stills, leaves it. Sony shows a caution where it is not allowed (stills, Direct Rec).",
              "Three bytes of the camera's custom-key table in main-processor memory; independent of every other step.",
              "On this camera the power switch removes the patch: HOME leaves the key lists until it is applied again.",
              "A key already set to HOME keeps that setting and still opens the Big 6 screen; the Custom Key menu may show it as blank.",
              "To stop it, set the key to another function."]


def big6_argv(argv):
    """--big6-only / --big6-putback (the A7 IV kit's options, and the desktop window's actions): the form big6 / big6-putback alone. Open-gate
    choices the window adds (a form, its boxes) are left out; --dry-run, --selftest and --replug are kept."""
    only, back = "--big6-only" in argv, "--big6-putback" in argv
    if not (only or back):
        return argv
    if only and back:
        raise SystemExit("--big6-only and --big6-putback do not go together. Nothing was sent.")
    return ["big6-putback" if back else "big6"] + [t for t in argv if t in ("--dry-run", "--selftest", "--replug")]


IBISROLL_STATES = ("ibis-roll-lock", "ibis-roll-lock-putback")
CINEEI_STATES = ("cineei-check", "cineei", "cineei-putback")
GYRO120_STATES = ("gyro-120p", "gyro-120p-putback")
AWBPRIO_STATES = ("awbprio", "awbprio-putback", "awbprio-88", "awbprio-88-putback")
LUTCK_STATES = ("lut-custom-keys", "lut-custom-keys-putback")
W24A_STATES = ("histogram-level-overlay", "histogram-level-overlay-putback", "lcd-display-cal", "lcd-display-cal-putback", "desqueeze-photo-protect", "desqueeze-photo-protect-putback", "video-nr-off", "video-nr-off-putback", "og-remaintime-300m", "og-remaintime-300m-putback")
HDMI32_STATES = ("hdmi32-check", "hdmi32", "hdmi32-putback", "hdmi32-pro-check", "hdmi32-pro", "hdmi32-pro-putback")
FIT_4224 = s3_run.FIT_4224


def nr_steps(applying, nr_off, nrv_off, nrs_off, lim28_off, standalone=False):
    """Noise-reduction steps in apply (forward) or put-back (reverse) order; spatial + LIM28 share Z16/Z17."""
    any_flag = nr_off or nrv_off or nrs_off or lim28_off
    nrv = nrv_off or nr_off or (standalone and not any_flag)
    nrs = nrs_off or nr_off or (standalone and not any_flag)
    lim = lim28_off
    seq = (("V16",) if nrv else ()) + (("Z16",) if (nrs and lim) else ("Y16",) if nrs else ("U16",) if lim else ())
    return seq if applying else tuple(k[:-2] + "17" for k in reversed(seq))
RUNNER = HERE / "s3_run.py"
LISTER = HERE.parent / "CT1_usb_first_contact" / "ct1_stage2_service.py"


def say(text=""):
    print(text, flush=True)


def sessions():
    """Saved sessions of this kit, newest first: (folder, manifest)."""
    root = c.PRIVATE_ROOT
    out = []
    if root.is_dir():
        for folder in sorted((p for p in root.iterdir() if p.is_dir() and p.name.startswith("CT6_")), reverse=True):
            try:
                out.append((folder, json.loads((folder / "manifest.json").read_text(encoding="utf8"))))
            except (OSError, ValueError):
                continue
    return out


def last_check():
    """The newest saved read-only check or dump that fetched a result: (folder name, ready?) or None. A session that stopped
    before the camera answered is skipped. Only s3read_v9 results count; both a stock preflight and a coherent applied
    closing dump (with or without --no-meta, --no-screen, or runtime stored_record) report ready, while mixed/partial states do not."""
    for folder, man in sessions():
        res = man.get("results", {})
        f = (res.get("ct6", {}).get("result") or {}).get("s3")
        if res.get("which") in ("check", "dump") and f:       # a dump makes every check the check makes, and gives the same verdict
            current = f.get("header") == "s3read s3read_v9 %s for ILCE-7SM3 5.01; read-only" % res["which"]
            return folder.name, current and f.get("ready") is True and not f.get("identity_differs")
    return None


def last_result_sha():
    """The SHA-256 of the result the newest session fetched: the runner deletes a result left on the RAM disk only if it has this hash."""
    for _, man in sessions():
        try:
            return man["results"]["ct6"]["result"]["sha256"]
        except (KeyError, TypeError):
            continue
    return None


def usb_state():
    r = subprocess.run([sys.executable, "-I", "-B", str(LISTER), "--list"], capture_output=True, text=True, encoding="utf8", errors="replace", cwd=str(LISTER.parent))
    import re
    m = re.search(r"libusb sees: (\d+) Sony mass-storage device\(s\).*?, (\d+) Sony service device\(s\)", r.stdout)
    if not m:
        return "other"
    return "drive" if int(m.group(1)) == 1 and int(m.group(2)) == 0 else "service" if int(m.group(2)) else "other"


def wait_for_drive(first, timeout=600):
    asked, end = False, time.time() + timeout
    while usb_state() != "drive":
        if not asked:
            say()
            if first:
                say("The camera is not showing as a USB drive. Turn it on, dial on stills, connect USB (USB Connection Mode: Mass Storage).")
            else:
                say(">>> Unplug the USB cable from the camera and plug it in again.")
                say(">>> Do NOT power the camera off or pull the battery: that would leave the steps half done.")
            say("Waiting for the camera (Ctrl+C to stop) ...")
            asked = True
        if time.time() > end:
            return False
        time.sleep(2)
    return True


def wait_for_replug(timeout=900):
    """Wait until the camera has been unplugged and shows up as a USB drive again. False on timeout."""
    end = time.time() + timeout
    while usb_state() != "other":                    # still plugged in, as a drive or in service mode
        if time.time() > end:
            return False
        time.sleep(1)
    while usb_state() != "drive":
        if time.time() > end:
            return False
        time.sleep(2)
    return True


def movie_session(what="apply"):
    """The closing read-only session, taken with the dial on movie: the camera starts its picture in movie mode when it ends."""
    say()
    say("=" * 78)
    say("One more session, and it only READS. It is what corrected the glitchy live view after the apply in every test so far.")
    say(">>> 1. Turn the mode dial to MOVIE (File Format XAVC HS 4K or XAVC S 4K, 24p).")
    say(">>> 2. Unplug the USB cable. Look at the rear screen for five seconds and remember it: right, or glitchy?")
    say(">>> 3. Plug the USB cable in again.")
    say(">>> Do NOT switch the camera off: on this camera the power switch removes the patch.")
    say("Waiting for the unplug and the replug (Ctrl+C to stop; the patch stays applied either way) ...")
    if not wait_for_replug():
        say("The camera did not come back as a USB drive. The steps are applied all the same.")
        say("If the live view is glitchy: start and stop a short recording, or run dump_info with the dial on movie.")
        return
    cmd = [sys.executable, "-I", "-B", str(RUNNER), "dump", "--go", "--firmware-shown", FIRMWARE]
    clear = last_result_sha()
    if clear:
        cmd += ["--clear-result", clear]
    rc = subprocess.run(cmd).returncode
    which, f = step_outcome()
    say()
    if rc or which != "dump" or not f:
        say("The read-only session did not finish. The steps are applied all the same.")
        say("If the live view is glitchy: start and stop a short recording, or run dump_info with the dial on movie.")
        return
    column = ((f.get("decoded") or {}).get("sensor_registers") or {}).get("closest_column")
    if column != 1:                                  # the open-gate 4K 24p mode runs sensor register column 1
        say("NOTE: before this session the sensor was not in the open-gate 4K 24p mode (register column %s, not 1)." % column)
        say("      Was the dial on movie, at 4K 24p? If not: set it, replug, and run dump_info once more.")
    if what in ("apply4224", "realrows"):
        blk = ((((f.get("decoded") or {}).get("scaler_state") or {}).get("second_scaler_block_0x140043c")) or {}).get("words")
        say("The second scaler's block reads %s; this state as designed: %s (4224 x 2816 from column 8, scale %s)."
            % (blk, FIT_4224, "1" if what == "apply4224" else "1.1 into 3840 x 2560"))
        say("NOT READY in the lines above is expected here: this read-only helper compares with the default state's bytes.")
        say("Each step of the apply checked its own bytes. Before another apply: battery out for 10 seconds, then check_readonly.")
    say(">>> Unplug USB now. The live view should be right.")
    say("    Whenever you come back to movie mode from stills it is glitchy again (purple, lower part black): start and stop a")
    say("    short recording, and it is right until the next visit to stills. We have not found the cause of this yet.")


def step_outcome():
    for _, man in sessions():
        f = man.get("results", {}).get("ct6", {}).get("result", {}).get("s3")
        return (man.get("results", {}).get("which"), f) if f else (None, None)
    return None, None


# ------------------------------------------------------------------ every step in ONE USB session (one_session.py, 2026-11-29)

CHECK_HEADER = "s3read s3read_v9 check for ILCE-7SM3 5.01; read-only"
CHECK_WHAT = "the read-only check (s3read_v9): identity and every site stock or target; nothing written"


def check_ok(facts):
    """The READY gate, read from the check made in the same connection exactly as last_check() reads a saved one: this helper's header,
    VERDICT READY (a stock preflight or a coherent applied state, s3_run.coherent_state), and no identity line differing."""
    s3 = facts.get("s3") or {}
    ok = bool(facts.get("header_ok") and s3.get("header") == CHECK_HEADER and s3.get("ready") is True and not s3.get("identity_differs"))
    return ok, s3.get("verdict", "no verdict")


def simulated_check_text():
    """A READY answer of the read-only check, for the SIMULATED camera only: a stock s3read_v9 check of a 5.01 camera (every identity
    file and page the same, every coprocessor, libmpr and av-cam site stock, every guard the same), built from the kit's own tables the
    way tests/test_readonly_preflight.py builds one, and read by the kit's own strict check_result. This computer (and the phone) has no
    emulator, and s3_run's canned answer cannot say READY by design; the real camera answers with the pinned helper's own result."""
    spec = s3_run.expected()
    design = json.loads((HERE.parents[1] / "modding" / "designs" / "ogfile2560_hs_s_s3_v2.json").read_text(encoding="utf8"))
    rows = [CHECK_HEADER]
    for name, digest in spec["id_files"].items():
        rows += ["file %s path %s mapped 0x1000" % (name, name), "  bytes 4096 sha256 %s  SAME as the 5.01 update" % digest]
    rows += ["page %s sha256 %s  SAME as the 5.01 update" % (addr, digest) for addr, digest in spec["id_pages"].items()]
    rows += ["site %s %s len %d  STOCK" % (s["name"], s["address"], s["length"]) for s in spec["cp_sites"]]
    rows += ["%s bytes %s  STOCK" % (("lm %s at 0x1000" if s["binary"] == "libmpr.so" else "av %s") % s["file_off"], s["old"]) for s in design["patches"]]
    rows += ["guard %s 0x1000 len 16  SAME" % g for g in spec["av_guards"]]
    return ("\n".join(rows + ["VERDICT READY (stock preflight)", "== done"]) + "\n").encode()


@contextlib.contextmanager
def simulated_check():
    """While the engine runs the plan on the simulated camera: the check library's simulated result is simulated_check_text(), as
    fx2_batch.py does on the FX2 (also where Unicorn is installed: the map's emulated s3read helper predates the v9 preflight and does not
    give a coherent READY; the camera's own check decides in a live session). s3_run.use() hands s3_run.run_helper to the runner at each
    step; the runner calls it only for the simulated camera, never for a real one."""
    real = s3_run.run_helper

    def helper(data):
        if s3_run.WHICH == "check":
            return simulated_check_text(), "replayed"
        return real(data)
    s3_run.run_helper = helper
    try:
        yield
    finally:
        s3_run.run_helper = real
        if s3_run.R.run_helper is helper:
            s3_run.R.run_helper = real


def engine(name="one_session"):
    """one_session.py and this kit's adapter (KitAdapter: steps are s3_run's keys, "check" its read-only check)."""
    import one_session as osn
    return osn, osn.KitAdapter(s3_run.R, c, s3_run, check_ok=check_ok, name=name)


def plan_for(steps, applying):
    """The steps of one session: an apply (or screen) starts with the read-only check, the READY gate in the same connection.
    Steps that start with their own read-only check (B15, o40, m43, m46) skip the generic check so they can run on top of an applied open-gate state;
    so does the Big 6 step alone (G37 checks its own three bytes and refuses any other value)."""
    return (("check",) if applying and steps[0] not in ("B15", "G37", "o40", "W19", "m43", "m46") else ()) + tuple(steps)


def offline(mode, plan, one):
    """--dry-run or --selftest of each step (s3_run.py), then (one session) the whole plan as ONE session on the simulated camera."""
    for k in plan:
        say()
        say("--- %s, %s:" % (k, "what the session would send" if mode == "--dry-run" else "its self-test on the simulated camera"))
        r = subprocess.run([sys.executable, "-I", "-B", str(RUNNER), k, mode], capture_output=True, text=True, encoding="utf8", errors="replace")
        out = (r.stdout.rstrip() or r.stderr.rstrip())
        say(out)
        if r.returncode:
            raise SystemExit("STOP: %s %s failed. Nothing was sent to any device." % (k, mode))
    if one:
        osn, ad = engine()
        with simulated_check():
            libs = osn.libraries(list(plan), ad)
            good, bad = osn.selftest(list(plan), libs, ad)
        say()
        for line in good:
            say("PASS  one session: " + line)
        for line in bad:
            say("FAIL  one session: " + line)
        if bad:
            raise SystemExit("STOP: the one-session self-test failed. Nothing was sent to any device.")
        say("The %d steps in ONE session on the simulated camera: every check passed." % len(plan))
    say()
    say(("Dry run only" if mode == "--dry-run" else "Self-test only") + ": nothing was sent to any device.")


def one_session_apply(what, plan, applying, new_state):
    """Every step of the plan in ONE USB session. Returns when every step is DONE or NOTHING TO DO; otherwise says what state that leaves
    and stops (exit code 1)."""
    try:
        ready = wait_for_drive(True)
    except KeyboardInterrupt:
        ready = False
    if not ready:
        raise SystemExit("The camera did not show up as a USB drive. Nothing was sent.")
    osn, ad = engine("s3_one_session_%s" % what.replace("-", "_"))
    say()
    say("All %d steps in ONE USB connection (no replug)%s. Each library is the pinned one; the session stops at the first step that is"
        % (len(plan), ", the read-only check first" if plan[0] == "check" else ""))
    say("not DONE or NOTHING TO DO. Before it, the whole plan runs on the simulated camera, and each library passes its own refusals and self-test.")
    with simulated_check():
        libs = osn.libraries(list(plan), ad)
        res = osn.run_live(list(plan), libs, ad, FIRMWARE, first_clear=last_result_sha(),
                           record={"model": s3_run.MODEL, "form": what, "kit": "%s %s build %s" % (KIT_NAME, KIT_VERSION, KIT_BUILD),
                                   "pc": {"platform": platform.platform(), "python": sys.version.split()[0]}})
    rec = res.get("one_session") or {}
    say()
    for n, e in enumerate(rec.get("steps", []), 1):
        say("Step %d (%s): %s." % (n, e.get("step"), e.get("text")))
    if rec.get("done") == len(plan):
        return
    n = rec.get("stopped_at")
    k = plan[n - 1] if n else None
    say()
    if k is None:
        say("STOPPED before the first step: %s. Nothing was sent." % (res.get("one_session_stop") or "see the lines above"))
    elif k == "check":
        say("STOPPED at the read-only check: %s. Nothing was written." % ((rec.get("steps") or [{}])[0].get("text") or res.get("one_session_stop")))
        say("The check's report is in the session folder (check_s3_report.txt). A camera that holds another open-gate state, or part of one, is")
        say("NOT READY: put that state back, or pull the battery for 10 seconds, switch on with the dial on stills, then run this again.")
    else:
        written = rec.get("done", 0) - (1 if plan[0] == "check" else 0)
        say("STOPPED at step %d (%s): %s." % (n, k, res.get("one_session_stop") or "see the lines above"))
        say("The %d step(s) before it are %s, the rest are not. To be sure of the camera's state: cold boot it (battery out for 10 seconds)."
            % (written, "applied" if applying else "put back"))
        if new_state:
            say("(To undo the steps that passed without a cold boot: s3_apply.py %s; a step with nothing to undo says NOTHING TO DO.)" % APPLIES[what])
        if n > 1:                                    # (with the check first, the first write is the session's second library)
            say("If the camera does not take a second library in one session: cold boot it and run this again with --replug.")
    say("Please send the newest folders in camera_private.")
    raise SystemExit(1)


def main():
    for line in CREDIT:                                                     # Appropriate Legal Notices (GPL-3.0 section 0; NOTICE term 1b)
        say(line)
    say()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("what", choices=sorted(STEPS))
    ap.add_argument("--dry-run", action="store_true", help="show the steps and what each would send; nothing is sent")
    ap.add_argument("--no-screen", action="store_true", help="with the apply or the put back of a state: only the open-gate steps, without the two screen steps")
    ap.add_argument("--no-meta", action="store_true", help="with apply or realrows: the encoder step without the MP4 header height (N19); with apply4224: without the MP4 header size (J19). The headers say 3840x2160 as before")
    ap.add_argument("--og60", action="store_true", help="with apply or putback: add 3840x2560 59.94p/50p sensor + descriptors (V5/V6, Y19/Y20; OFFLINE-EMULATED ONLY)")
    ap.add_argument("--hs422", action="store_true", help="with apply/putback --og60: add encoder LD memory bump 0x474 -> 0x486 (Z19/Z20; OFFLINE-EMULATED ONLY)")
    ap.add_argument("--rate300", action="store_true", help="with apply4224 or putback4224: the encoder step R19 / R20, whose 100M record settings record at 300 Mbps")
    ap.add_argument("--screen", action="store_true", help="accepted and ignored: the screen steps are part of apply and putback now")
    ap.add_argument("--selftest", action="store_true", help="each step's self-test on the simulated camera, then the whole plan as one simulated session; nothing is sent")
    ap.add_argument("--replug", action="store_true", help="the old way: each step in its own USB session, with an unplug and replug of the cable in between "
                                                          "(and the newest SAVED check must say READY). Without it every step goes in ONE USB session, "
                                                          "after the read-only check in the same session (since 2026-11-29)")
    ap.add_argument("--movie-check", action="store_true", help="after an apply or screen: the closing read-only session with the dial on movie "
                                                               "(the default on the A7S III: it corrected the glitchy live view in every test)")
    ap.add_argument("--no-movie-check", "--no-movie-session", dest="no_movie_check", action="store_true",
                    help="leave out the closing read-only session (the put back forms have none)")
    ap.add_argument("--nr-off", action="store_true", help="disable temporal 3DNR (V16/V17) and spatial NR (Y16/Y17) in video")
    ap.add_argument("--nrv-off", action="store_true", help="disable temporal 3DNR (V16/V17) in video")
    ap.add_argument("--nrs-off", action="store_true", help="disable spatial NR CamNrs (Y16/Y17, or Z16/Z17 with --lim28-off) in video")
    ap.add_argument("--lim28-off", action="store_true", help="disable high-ISO LIM28 spatial limiter (U16/U17, or Z16/Z17 with --nrs-off/--nr-off)")
    ap.add_argument("--animal-eye-af", action="store_true", help="enable Animal Eye AF in video (A16/A17 cpapp-b.bin + A19/A20 appFw.so; emulated, not run on a camera yet; dial on stills)")
    ap.add_argument("--ddxbase", action="store_true", help="with an open-gate apply/putback: include ddxbase_s3_v1 open-gate dead/hot-pixel fix (B15/E16/B16 apply, B17/E17 putback; offline-emulated only, NOT yet run on a physical A7S III)")
    ap.add_argument("--big6", action="store_true", help="one more step at the very end of an apply: Sony's HOME function on the movie custom keys "
                                                        "(MENU > Setup > Custom Key, movie), which opens the Big 6 Home Screen (G37, big6_s3_v1; built and "
                                                        "emulated, NOT RUN ON AN A7S III yet); with a put back, its put back (G38) first")
    ap.add_argument("--big6-only", action="store_true", help="the Big 6 step alone (the form big6)")
    ap.add_argument("--big6-putback", action="store_true", help="the Big 6 step's put back alone (the form big6-putback)")
    ap.add_argument("--ibis-roll-lock", action="store_true", help="lock IBIS roll axis (4-axis stabilization: Pitch/Yaw/X/Y only, r16/r17) for anamorphic shooting; OFFLINE-EMULATED ONLY — NOT YET RUN ON PHYSICAL HARDWARE")
    ap.add_argument("--cineei", action="store_true", help="with an open-gate apply/putback: include Cine EI suite (o40/t40/i36 check, o41/t41/i37 apply, i38/t42/o42 putback; offline-emulated only, NOT yet run on physical hardware)")
    ap.add_argument("--gyro-120p", action="store_true", help="relax SD card speed/exFAT fps<=60 cap in libmpr.so mpr::GetLmbMlogRecStatus for 4K 100p/120p Gyroflow metadata (W19/W20); OFFLINE-EMULATED ONLY — not yet tested on physical hardware")
    ap.add_argument("--hdmi32", action="store_true", help="with an open-gate apply/putback: include hdmi32_s3_v1 HDMI 3:2 framing + desqueeze (m43/m44 apply, m45 putback; OFFLINE-EMULATED ONLY - NOT YET RUN ON PHYSICAL HARDWARE)")
    ap.add_argument("--hdmi32-pro", action="store_true", help="with an open-gate apply/putback: include hdmi32_pro_s3_v1 HDMI 3:2 Cinema OSD (m46/m47 apply, m48 putback; OFFLINE-EMULATED ONLY - NOT YET RUN ON PHYSICAL HARDWARE)")
    a = ap.parse_args(big6_argv(sys.argv[1:]))
    if a.movie_check and a.no_movie_check:
        raise SystemExit("--movie-check and --no-movie-check do not go together. Nothing was sent.")
    if a.dry_run and a.selftest:
        raise SystemExit("--dry-run and --selftest: choose one. Nothing was sent.")
    if a.hdmi32 and a.hdmi32_pro:
        raise SystemExit("--hdmi32 and --hdmi32-pro do not go together. Nothing was sent.")
    closing = a.what in APPLIES or a.what == "screen"
    movie = closing and not a.no_movie_check           # A7S III: on for open-gate/screen applies unless left out
    steps = STEPS[a.what]
    state = a.what in APPLIES or a.what in APPLIES.values()          # an open-gate state or its put back (not the screen steps alone)
    if a.no_screen and not state:
        raise SystemExit("--no-screen goes with the apply or the put back of a state. Nothing was sent.")
    if a.no_meta and a.what not in APPLIES:
        raise SystemExit("--no-meta goes with apply, apply4224 or realrows (the put back's L20 / K20 puts back either encoder step). Nothing was sent.")
    if a.rate300 and (a.what not in ("apply4224", "putback4224") or a.no_meta):
        raise SystemExit("--rate300 goes with apply4224 or putback4224, and not with --no-meta. Nothing was sent.")
    if a.ddxbase and not state:
        raise SystemExit("--ddxbase goes with an open-gate apply or put back (use ddxbase / ddxbase-putback standalone). Nothing was sent.")
    if a.cineei and not state:
        raise SystemExit("--cineei goes with an open-gate apply or put back (use cineei / cineei-putback standalone). Nothing was sent.")
    if (a.hdmi32 or a.hdmi32_pro) and not state:
        raise SystemExit("--hdmi32 / --hdmi32-pro go with an open-gate apply or put back (use hdmi32 / hdmi32-pro standalone). Nothing was sent.")
    any_nr = a.nr_off or a.nrv_off or a.nrs_off or a.lim28_off
    if a.big6 and a.what in ("ddxbase-check", "cineei-check", "hdmi32-check", "hdmi32-pro-check"):
        raise SystemExit("%s is read-only; --big6 goes with a write form. Nothing was sent." % a.what)
    if a.what in BRAW_STATES and (any_nr or a.animal_eye_af or a.big6 or a.ddxbase or a.cineei or a.ibis_roll_lock or a.gyro_120p or a.hdmi32 or a.hdmi32_pro):
        raise SystemExit("braw and braw-putback go alone (apply the other steps in their own run). Nothing was sent.")
    if (any_nr or a.animal_eye_af or a.ddxbase or a.cineei or a.ibis_roll_lock or a.gyro_120p or a.hdmi32 or a.hdmi32_pro) and a.what in ("ddxbase-check", "cineei-check", "hdmi32-check", "hdmi32-pro-check"):
        raise SystemExit("%s is read-only; write flags apply to write forms only. Nothing was sent." % a.what)
    if a.og60 and a.what not in ("apply", "putback"):
        raise SystemExit("--og60 goes with apply or putback (or run og60 / og60-putback standalone). Nothing was sent.")
    if a.hs422 and not (a.og60 and a.what in ("apply", "putback")):
        raise SystemExit("--hs422 goes with apply/putback --og60 (or run hs422 / hs422-putback standalone). Nothing was sent.")
    with_screen = state and not a.no_screen
    if state and with_screen:
        steps = steps + STEPS["screen"] if a.what in APPLIES else STEPS["screen-putback"] + steps
    if a.no_meta:
        steps = tuple({"L19": "N19", "K19": "J19"}.get(k, k) for k in steps)
    if a.rate300:
        steps = tuple({"K19": "R19", "K20": "R20"}.get(k, k) for k in steps)
    applying = a.what in APPLIES or a.what in ("screen", "nr-off", "animal-eye-af", "ddxbase", "big6", "ibis-roll-lock", "cineei", "gyro-120p", "awbprio", "awbprio-88", "lut-custom-keys", "hdmi32", "hdmi32-pro", "histogram-level-overlay", "lcd-display-cal", "desqueeze-photo-protect", "video-nr-off", "og-remaintime-300m")
    if a.ddxbase:
        steps = steps + STEPS["ddxbase"] if a.what in APPLIES else STEPS["ddxbase-putback"] + steps
    if a.cineei:
        steps = steps + STEPS["cineei"] if a.what in APPLIES else STEPS["cineei-putback"] + steps
    if a.hdmi32:
        steps = steps + STEPS["hdmi32"] if a.what in APPLIES else STEPS["hdmi32-putback"] + steps
    elif a.hdmi32_pro:
        steps = steps + STEPS["hdmi32-pro"] if a.what in APPLIES else STEPS["hdmi32-pro-putback"] + steps
    if a.what in NR_STATES:
        steps = nr_steps(a.what == "nr-off", a.nr_off, a.nrv_off, a.nrs_off, a.lim28_off, standalone=True)
    elif any_nr:
        extra_nr = nr_steps(applying, a.nr_off, a.nrv_off, a.nrs_off, a.lim28_off, standalone=False)
        steps = steps + extra_nr if applying else extra_nr + steps
    if a.animal_eye_af and a.what not in ANIMAL_EYE_STATES:
        extra_ae = STEPS["animal-eye-af"] if applying else STEPS["animal-eye-af-putback"]
        steps = steps + extra_ae if applying else extra_ae + steps
    if a.ibis_roll_lock and a.what not in IBISROLL_STATES:
        steps = steps + ("r16",) if applying else ("r17",) + steps
    if a.gyro_120p and a.what not in GYRO120_STATES:
        steps = steps + ("W19",) if applying else ("W20",) + steps
    if a.big6 and a.what not in BIG6_STATES:         # last of an apply: nothing depends on it; first of a put back
        steps = steps + STEPS["big6"] if applying else STEPS["big6-putback"] + steps
    if a.og60:
        extra = ("V5", "Y19", "Z19") if (a.hs422 and a.what == "apply") else ("V5", "Y19") if a.what == "apply" else ("Z20", "Y20", "V6") if a.hs422 else ("Y20", "V6")
        out_steps = []
        for k in steps:
            if a.what == "putback" and k == "L20":
                out_steps.extend(extra)
            out_steps.append(k)
            if a.what == "apply" and k in ("L19", "N19"):
                out_steps.extend(extra)
        steps = tuple(out_steps)
    new_state = a.what in ("apply4224", "realrows")
    for k in steps:                                  # every library must be the pinned one before anything starts
        name, sha, _ = s3_run.WRITE_STEPS[k]
        p = s3_run.S3 / name
        if not p.is_file() or c.sha256(p.read_bytes()) != sha:
            raise SystemExit("%s is missing or is not the pinned build. Nothing was sent." % name)
    plan = steps if a.replug else plan_for(steps, applying)
    say("A7S III 5.01, %s: %d steps, %s" % (a.what, len(steps), "each in its own USB session, with a replug in between (--replug)" if a.replug else
                                           "all in ONE USB session" + (", after the read-only check in the same session" if plan[0] == "check" else "")))
    for n, k in enumerate(plan, 1):
        say("  %d. %s  %s  (library %s...)" % (n, k, s3_run.WRITE_STEPS[k][2] if k in s3_run.WRITE_STEPS else CHECK_WHAT, s3_run.PINS[k][1][:16]))
    if closing and movie:
        say("  then one read-only session (dump) with the dial on movie: it corrects the glitchy live view after the apply. Nothing is written in it.")
    if a.dry_run or a.selftest:
        return offline("--dry-run" if a.dry_run else "--selftest", plan, one=not a.replug)
    chk = last_check()
    if applying and a.replug and a.what not in ("big6", "gyro-120p", "awbprio", "awbprio-88", "lut-custom-keys", "histogram-level-overlay", "lcd-display-cal", "desqueeze-photo-protect", "video-nr-off", "og-remaintime-300m") and (chk is None or not chk[1]):
        raise SystemExit("The newest saved read-only check %s. Run the check first and get VERDICT READY (or leave out --replug: the check then "
                         "runs in the same session). Nothing was sent." % ("does not exist" if chk is None else "(%s) does not say READY" % chk[0]))
    say()
    if a.what == "ddxbase-check":
        say("This is READ-ONLY (zero memory writes): it checks all 4 guards, 39 cave words and 1 commit word of ddxbase_s3_v1.")
    elif a.what == "cineei-check":
        say("This is READ-ONLY (zero memory writes): it checks cineei2_s3_v1 (o40), ceiiso_s3_v1 (t40), and bkclamp3_s3_v1 (i36).")
    elif a.what == "hdmi32-check":
        say("This is READ-ONLY (zero memory writes): it checks all 12 guards and 24 sites of hdmi32_s3_v1.")
    elif a.what == "hdmi32-pro-check":
        say("This is READ-ONLY (zero memory writes): it checks all 7 guards and 60 sites of hdmi32_pro_s3_v1.")
    else:
        say("This WRITES into the running camera's memory (not its firmware, not its settings).")
    if a.what in ("og60", "og60-putback", "hs422", "hs422-putback") or a.og60 or a.hs422:
        say("12MP 3840x2560 59.94p/50p OPEN GATE (V5/V6, Y19/Y20, Z19/Z20): OFFLINE-EMULATED ONLY — NOT YET RUN ON PHYSICAL HARDWARE.")
        if a.what in ("hs422", "hs422-putback"):
            say("  hs422 (Z19/Z20) bumps encoder LD memory (0x474 -> 0x486); requires og60 (V5/Y19) to be applied for 59.94p/50p.")
    if a.what in CINEEI_STATES or a.cineei:
        say("CINE EI SUITE (cineei2 + ceiiso + bkclamp3): OFFLINE-EMULATED ONLY — NOT YET RUN ON PHYSICAL HARDWARE.")
        say("  Unlocks Cine EI / Cine EI Quick, Base ISO (800 / 12800), Exposure Index, Base ISO force rule, and Backup clamp (0x02cf1020/1 -> 1).")
        say("  Apply in Stills mode with Log Shooting = Off. Switch Log Shooting back to Off before cineei-putback (or cold boot with 10s battery pull).")
    if a.what in DDX_STATES or a.ddxbase:
        say("OPEN-GATE DEAD/HOT-PIXEL FIX (ddxbase_s3_v1): OFFLINE-EMULATED ONLY — NOT YET RUN ON A PHYSICAL A7S III.")
        say("  The identical IMX510 mechanism was hardware-proven on ZV-E1 2.02 (ArcaneLantern/zve1-open-gate-test#34).")
        say("  Atomic 2-step build in cpapp-b.bin RAM: step 1 writes 39 cave words at 0xae3f40..0xae3fdc (E16), step 2 writes 1 commit word at 0x7abe34 (B16).")
        say("  Putback restores 0x7abe34 first (B17), then zeroes the cave (E17). A 10-second battery pull also restores stock.")
    if a.what in HDMI32_STATES or a.hdmi32 or a.hdmi32_pro:
        say("HDMI 3:2 FRAMING / CINEMA OSD (hdmi32_s3_v1 / hdmi32_pro_s3_v1): OFFLINE-EMULATED ONLY — NOT YET RUN ON PHYSICAL HARDWARE.")
        say("  Applies in volatile cpapp-b.bin RAM (0xb79200..0xb793d0 cave for Pro); a 10-second battery pull restores stock.")
    if a.what == "apply4224":
        say("THE 4224x2816 STATE HAS NOT RUN ON AN A7S III YET. Its first kit (output planes D16) froze in movie mode on an FX3 and a ZV-E1,")
        say("  and its dump here never reached the 4K mode: D16 left the HD layout over its memory block. This kit uses N16 instead (the HD")
        say("  layout's last unused slot as a spacer); the same twelve words ran on a PAL ZV-E1 (0 bad frames in 3,108). Its sensor step (H5)")
        say("  recorded on an NTSC FX3 in the realrows test. New on this camera: N16, H5, the output size (K16) and the encoder side on both")
        say("  encoder cores (%s). If the camera stops, restarts or shows no picture: that is a result too; see below."
            % ("R19, 300 Mbps" if a.rate300 else "J19" if a.no_meta else "K19"))
    elif a.what == "realrows":
        say("THIS TEST HAS NOT RUN ON AN A7S III YET (the FX3's own realrows recorded and played on an NTSC FX3). Only its first step (H5) is new:")
        say("  the output size and the encoder side are the default state's.")
    if a.what in BIG6_STATES:
        say("BIG 6 HOME SCREEN (big6_s3_v1, %s): %s" % ("G38, put back" if a.what == "big6-putback" else "G37", BIG6_STATUS[0]))
        say("  " + BIG6_STATUS[1])
        for line in ([] if a.what == "big6-putback" else BIG6_NOTES):
            say("  - " + line)
        if a.what == "big6-putback":
            say("  - Before putting back, set the key back to another function: a key left on HOME does nothing afterwards.")
    elif a.what == "nr-off":
        say("Noise reduction levers (video): %s. Works standalone or together with open gate." % ", ".join(steps))
    elif a.what == "animal-eye-af":
        say("ANIMAL EYE AF IN VIDEO HAS NOT RUN ON A PHYSICAL CAMERA YET (verified by static analysis and Unicorn emulation).")
        say("  Steps A16 (cpapp-b.bin) and A19 (appFw.so). Works standalone or together with open gate.")
    elif a.what in BRAW_STATES:
        say("BLACKMAGIC RAW METADATA: EXPERIMENTAL. IT HAS NOT RUN ON ANY CAMERA, AND NO VIDEO ASSIST HAS SEEN IT.")
        say("  It writes new code into the coprocessor's memory (536 words), then three hooks that call it. If the camera stops")
        say("  responding, restarts or shows an error: pull the battery for 10 seconds (nothing is kept), and please send camera_private.")
        if a.what == "braw-putback":
            say("  This takes the three hooks out again (the recorder then gets the A7S III's usual metadata). Power-off does the same.")
    elif a.what in IBISROLL_STATES:
        say("4-Axis Anamorphic IBIS Roll Lock (ibisroll_s3_v1): OFFLINE-EMULATED ONLY — NOT YET RUN ON PHYSICAL HARDWARE.")
    elif a.what in W24A_STATES:
        say("OPT-IN PARITY STEP (%s): OFFLINE-EMULATED ONLY — not yet tested on physical hardware." % a.what)
    elif a.what in LUTCK_STATES:
        say("LUT CUSTOM KEYS UNLOCK (lutck_s3_v1, 0x59c/0x1f5): OFFLINE-EMULATED ONLY — not yet tested on physical hardware.")
        say("  8 flag bytes in appFw.so PT_LOAD[0] RX (zero code slots, Still=0; non-LUT body — pairs with native LUT unlock).")
    elif a.what in AWBPRIO_STATES:
        say("FX2-STYLE AWB PRIORITY (awbprio97_s3_v1 / awbprio88_s3_v1): OFFLINE-EMULATED ONLY — not yet tested on physical hardware.")
        say("  Volatile CP RX LDRB.W overrides (zero BK4/backup writes). FX2 1.01 stock is -1/0/88; -1/0/97 (default) is Erlla M10 custom tuning.")
    elif a.what in GYRO120_STATES:
        say("4K 100p/120p Gyroflow metadata (gyro120_s3_v1): OFFLINE-EMULATED ONLY — not yet tested on physical hardware.")
        say("  Relaxes only the SD card fps<=60 cap in libmpr.so mpr::GetLmbMlogRecStatus (per-frame rtmd grows 0xc00 -> 0x2c00; slow SD cards may hit write stalls).")
    elif a.what in ("og60", "og60-putback", "hs422", "hs422-putback"):
        pass
    elif applying:
        if not new_state:
            say("The open-gate steps and the screen steps have worked on one A7S III (2026-11-22)." if a.what == "apply" else "This adds the two screen steps to an applied open-gate state.")
        if with_screen:
            say("New in this kit, not run on a camera yet: a fourth C3 preview, 2.25:1 for 1.5x lenses (the C3 step is a new build).")
            say("If screen steps of an earlier kit are still in the camera's memory: switch the camera off and on, or pull the battery, first.")
    else:
        say("It has to follow an apply of this kit.")
    if a.animal_eye_af and a.what != "animal-eye-af":
        say("Animal Eye AF in video (%s) HAS NOT RUN ON A PHYSICAL CAMERA YET (emulated in Unicorn)." % ", ".join(k for k in steps if k.startswith("A")))
    if a.big6 and a.what not in BIG6_STATES:
        say("Big 6 Home Screen (%s, big6_s3_v1): %s" % ("G37, the last step" if applying else "G38, put back first", BIG6_STATUS[0]))
        say("  " + BIG6_STATUS[1])
    say("A cold boot (battery out for 10 seconds) returns the camera to stock. A warm power switch (without pulling the battery) can leave")
    say("the encoder side applied while coprocessor sites reset to stock (Issue #3): so pull the battery for 10 seconds before starting, and")
    say("KEEP THE CAMERA SWITCHED ON from now until the script says it is finished.")
    if a.what in APPLIES:
        say("Before you go on: dial on stills, a charged battery, and a camera that was cold booted and has not been in movie mode since.")
        say("(If this state is already applied in this power-on, its steps will say NOTHING TO DO: that is fine. If ANOTHER open-gate state is")
        say(" applied, the first step that meets it stops and writes nothing: put that state back, or pull the battery for 10 seconds, first.)")
    elif a.what in NR_STATES or a.what in ANIMAL_EYE_STATES or a.what in IBISROLL_STATES:
        say("Before you go on: dial on stills and a charged battery.")
    elif a.what in BIG6_STATES:
        say("Before you go on: a charged battery. It works on a stock camera or on top of an open-gate state of this kit.")
    elif a.what == "braw":
        say("Before you go on: a charged battery, and the HDMI cable UNPLUGGED (plug it into the Video Assist after this has finished).")
        say("It works on a stock camera or on top of an open-gate state of this kit.")
    elif a.what == "braw-putback":
        say("Before you go on: a charged battery.")
    else:
        say("Before you go on: a charged battery." + (" Keep the dial on stills." if a.animal_eye_af else "") + (" Press C3 until the rear screen is back at 3:2." if a.what != "screen" and with_screen else ""))
    if input("Firmware version in the camera's menu: ").strip() != FIRMWARE:
        raise SystemExit("Not %s. Nothing was sent." % FIRMWARE)
    if input("Type YES to write to the camera's memory: ").strip() != "YES":
        raise SystemExit("Not confirmed. Nothing was sent.")
    if not a.replug:
        one_session_apply(a.what, plan, applying, new_state)
    for n, k in enumerate(steps if a.replug else (), 1):
        if not wait_for_drive(n == 1):
            raise SystemExit("The camera did not show up as a USB drive. Stopped before step %d (%s)." % (n, k))
        say()
        say("=" * 78)
        say("Step %d of %d: %s, %s" % (n, len(steps), k, s3_run.WRITE_STEPS[k][2]))
        cmd = [sys.executable, "-I", "-B", str(RUNNER), k, "--go", "--writes-memory", "--firmware-shown", FIRMWARE]
        clear = last_result_sha()
        if clear:
            cmd += ["--clear-result", clear]
        rc = subprocess.run(cmd).returncode
        which, f = step_outcome()
        if rc or which != k or not f or not f.get("ok"):
            say()
            say("STOPPED at step %d (%s): %s" % (n, k, "the session did not finish" if rc or which != k or not f else "outcome " + f["outcome"]))
            say("Steps before it are %s. To be sure of the camera's state: cold boot it (battery out for 10 seconds)." % ("applied" if applying else "put back"))
            if new_state:
                say("(To undo the steps that passed without a cold boot: s3_apply.py %s; a step with nothing to undo says NOTHING TO DO.)" % APPLIES[a.what])
            say("Please send the newest folders in camera_private.")
            raise SystemExit(1)
    say()
    say("All %d steps passed (%s)%s." % (len(steps), a.what, "" if a.replug else ", in one USB connection" + (" after the read-only check" if applying else "")))
    if any(k[0] in "VYUZ" for k in steps):
        say("Noise reduction levers %s: %s. A cold boot (battery out for 10 seconds) or putback returns them to stock."
            % ("applied" if applying else "put back", ", ".join(k for k in steps if k[0] in "VYUZ")))
    if "G37" in steps:
        say("Big 6 Home Screen applied (G37, big6_s3_v1; works on an A7S III):")
        for line in BIG6_NOTES:
            say("  - " + line)
    if "G38" in steps:
        say("Big 6 Home Screen put back (G38): HOME leaves the movie custom-key lists.")
    if a.what == "braw":
        say("Blackmagic RAW metadata applied (M16). Now: unplug USB, keep the camera on, and plug the HDMI cable into the Video Assist")
        say("(12G HDR, firmware 3.22 or later). Please report, with photos if you can:")
        say("  1. the camera: is RAW output offered in its HDMI menu now (and was it before)? Any message?")
        say("  2. the Video Assist: what it shows at the top (signal, camera name, RAW), and which codecs it offers to record.")
        say("  3. if Blackmagic RAW is offered: record 10 seconds; does the clip play, and what does DaVinci Resolve show as the camera,")
        say("     ISO, white balance and lens? Then send camera_private and the clip (or a short part of it).")
        say("To take it out: braw_putback, or switch the camera off.")
    if a.what == "braw-putback":
        say("Blackmagic RAW metadata put back (M17): the three hooks are stock again. Replug the HDMI cable for the recorder to see it.")
    if any(k.startswith("A") for k in steps):
        say("Animal Eye AF in video %s: %s (emulated in Unicorn; not run on a physical camera yet). A cold boot (battery out for 10 seconds) or animal-eye-af-putback (with dial on stills) returns it to stock."
            % ("applied" if applying else "put back", ", ".join(k for k in steps if k.startswith("A"))))
    if any(k in ("r16", "r17") for k in steps):
        say("4-Axis Anamorphic IBIS Roll Lock (ibisroll_s3_v1) %s (%s; OFFLINE-EMULATED ONLY — NOT YET RUN ON PHYSICAL HARDWARE). A cold boot (battery out for 10 seconds) or ibis-roll-lock-putback returns it to stock."
            % ("applied" if applying else "put back", ", ".join(k for k in steps if k in ("r16", "r17"))))
    if with_screen and applying:
        say("The screen steps: in movie mode the rear screen and the viewfinder should now show the whole picture at 3:2,")
        say("  with thin black bars above and below (the screen is 4:3). A circle should look round.")
        say("  C3 in movie mode steps the preview: 3:2 -> 2:1 (1.33x) -> 2.25:1 (1.5x) -> 2.4:1 (1.6x) -> 3:2. The file does not change.")
        say("  While they are applied C3 does nothing else in movie mode, and every 16:9 picture is shown at the chosen shape (other movie formats look squeezed).")
        say("  Please report: the screen in each of the three modes, the focus frames in each, the viewfinder, and anything C3 does that is not this.")
        if movie:
            say("  The closing session below saves a dump that reads the display tables: leave the preview at 3:2 for it.")
    if closing:
        if not movie:
            say(">>> BEFORE you unplug: turn the mode dial to MOVIE. Then unplug USB.")
            say("    If the live view is glitchy: start and stop a short recording, or run dump_info with the dial on movie.")
        else:
            movie_session(a.what)
        say()
        say("Use only XAVC HS 4K or XAVC S 4K at 24p (23.98p) while it is applied: 60p distorted the picture and crashed the tester's camera.")
        if "L19" in steps:
            say("The MP4 headers say 3840x2560 (editors open the file at 3:2 without a remux, keeping Sony gyro metadata); Sony's XML still says 3840x2160 16:9.")
        if a.what == "apply4224":
            say("THE 4224x2816 STATE. Record a few seconds in XAVC HS 4K at 24p first, stop, and check that the clip plays on a computer; then XAVC S 4K.")
            say("  Expected: a 4224 x 2816 file, the central 4224 x 2816 of the sensor pixel for pixel, at the record setting's bit rate%s."
                % (" (300 Mbps on the 100M settings)" if a.rate300 else ""))
            say("  The MP4 headers %s. The camera will probably not play the clip itself."
                % ("keep 3840x2160: MediaInfo shows the stream's 4224x2816" if a.no_meta else "say 4224x2816 (3:2); Sony's XML still says 3840x2160 16:9"))
            say("  Please report: does it record and stop by itself; the clip (or MediaInfo's text); whether some frames have a band of wrong rows at the")
            say("  top or bottom (about 300 rows: a plane of the old size still in use; go to stills and back to movie, or record again, and say if it goes);")
            say("  the live view; anything the camera says. And send camera_private.")
        elif a.what == "realrows":
            say("THE REAL-ROWS TEST. Record a few seconds in XAVC HS 4K at 24p. Expected: a 3840 x 2560 file as in the default state, a little")
            say("  sharper down the frame (2,816 real rows where the default state has 2,392), with 8 sensor columns and rows left out at each edge.")
            say("  Please report: does it record; the clip; the live view; and send camera_private. If this works, apply4224 is the next test.")
        say("If the camera stops or restarts: do NOT pull the battery yet. Dial to stills, replug USB and run dump_info, then send camera_private.")
        say("To return to stock: battery out for 10 seconds (a warm power switch alone can leave the encoder side / MP4 headers applied — Issue #3).")
    say()
    say("(%s %s, build %s, finished)" % (KIT_NAME, KIT_VERSION, KIT_BUILD))


if __name__ == "__main__":
    main()
