# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
"""A7S III (ILCE-7SM3) firmware 5.01: run one of the two READ-ONLY helper libraries and save what it reports.

  python s3_run.py check --dry-run | --selftest
  python s3_run.py dump  --dry-run | --selftest
  python s3_run.py check --go --firmware-shown 5.01
  python s3_run.py dump  --go --firmware-shown 5.01 [--clear-result SHA256]

  check   identity of the camera's software and what every site of the open-gate designs holds now: READY / NOT READY
  dump    the same, plus kernel and memory facts, the coprocessor's logs and some of its tables, for the people doing the
          port. Run it once with the dial on stills after a cold boot, and once more after looking at a 4K 24p movie picture.

Both libraries only read. Each creates one file, its result, on the camera's RAM disk; this script fetches it. The
library is written to the camera's service partition, loaded once, and deleted again in the same session.

It is the A7 IV runner (ct6_level1_run.py: fixed packet list, guard, simulated camera, the same session steps) with
this camera's libraries, pins and result reader. Nothing here can send a memory write: neither library contains one.
"""
import argparse
import json
import platform
import re
import struct
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "CT1_usb_first_contact"))
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / "helper"))
sys.path.insert(0, str(HERE / "helper_s3"))
import ct1_common as c  # noqa: E402
import ct6_level1_run as R  # noqa: E402

FIRMWARE, MODEL, BUILD = "5.01", "ILCE-7SM3", "a7s3_501"
S3 = HERE / "helper_s3"
PINS = {"check": ("libJit_s3_check.so", "09271ba258585d272efebeba37b21b9ab57b2957d85a83f1a4c13c865a987ccd"),
        "dump": ("libJit_s3_dump.so", "6257f74006e9087516807eff35765d1ffc9c16bb41a89087ae81337eaa4c8148")}
LEVELS = {"check": 101, "dump": 102}              # numbers outside the A7 IV runner's own levels: none of its level-specific code runs
# THE WRITE STEPS. Each is one library built from the A7 IV helper's write code with this camera's tables (helper_s3/build_s3_write.sh).
# They change the running camera's memory until a cold boot. They are run through s3_apply.py, never by a launcher of the read-only kit,
# and the libraries are not in the published kit unless it was published with --include-write.
WRITE_STEPS = {
    "L5": ("libJit_s3_L5.so", "5bc1bdcee924e1bd30e405fc29c269440b2c36548ede357d8e34c5d21cc4efa3", "apply the sensor-side design ogsq_s3_v5 (sensor cells, two records, the stored record)"),
    "L6": ("libJit_s3_L6.so", "5ea7f7cac2a2bda8628a3dda9012532c7c508f6ea5ce9603021474ee5249f69c", "put back the sensor-side design ogsq_s3_v5"),
    "L16": ("libJit_s3_L16.so", "ff206663b7df61ef6e20d182bbefba3e5341f2ddf1df588ffb38123f70eadc67", "apply the output size outsz2560_s3_v1 (one word)"),
    "L17": ("libJit_s3_L17.so", "b56744396d5035c3862b276c4e9a85e950c0bbe890accd849bb8102fee0533ba", "put back the output size outsz2560_s3_v1"),
    "L19": ("libJit_s3_L19.so", "f87754d5e563c1b3322ea15d8c8f49096b18d162e4ed91a2cf633cfc14747f07", "apply the encoder-side design ogfile2560_hs_s_s3_v2 (101 + 6 sites: v1 and the MP4 header height)"),
    "L20": ("libJit_s3_L20.so", "49d8ae83390d67de62d70102587faa48444d27e7c613a65fe26392b63529d3e7", "put back the encoder-side design ogfile2560_hs_s_s3_v2 (also after an apply of v1)"),
    "N19": ("libJit_s3_N19.so", "85b5882d0fd2f2525a6eab109ed7ee8ea2f53be42351b56af52e2e7f7f47d588", "apply the encoder-side design ogfile2560_hs_s_s3_v1 (101 + 4 sites, without MP4 header height)"),
    # The rear-screen steps (optional, on top of the open-gate state). S = the same level 16/17 code with the screen words; C = the same
    # level 19/20 code with the C3 routine for appFw.so. The digits are the level the library reports in its result's first line.
    "S16": ("libJit_s3_S16.so", "ffd20cf41d5bf2bc2376ef97f1d78dd1c9e4e307c4f1f4949d8af60e2de46333", "apply the screen words lcdratio32_s3_v1 (3:2 picture on the rear screen and viewfinder, and the focus-frame rectangles: 14 words)"),
    "S17": ("libJit_s3_S17.so", "1f3afee9fd04b0fa90a6455a8b8c65f108c348c6c4336339da9409a586d317fc", "put back the screen words lcdratio32_s3_v1"),
    "C19": ("libJit_s3_C19.so", "3a90cc6e280826c7f3aa70eb4aedef40aca63eb7c5b59957d9b6a6cfd88bde0f", "apply the C3 preview routine lcdcycle_s3_v3 (3:2, 2:1, 2.25:1, 2.4:1; code in appFw.so: the routine, then one branch to it)"),
    "C20": ("libJit_s3_C20.so", "9de9a4924d4bfc8a2c253168e13c121732dc9868f9a2f350c9eb97b4816ae069", "put back the C3 preview routine lcdcycle_s3_v3"),
    # THE 4224x2816 STATE (2026-11-28; NOT RUN ON A CAMERA): the central 4224 x 2816 of the sensor's 4240 x 2832, pixel for pixel. The same
    # levels with other tables: H = the sensor side with the first stage passed one to one, D = the output planes, K = output size and encoder
    # side, J = the encoder side without the MP4 header size, R = the encoder side with the 100M settings at 300 Mbps.
    "H5": ("libJit_s3_H5.so", "5653609729346837c9bcd16254775f7f779ee282ad27e71ff794143fd624d039", "apply the sensor-side design ogh2816_s3_v1 (ogsq_s3_v5's sensor cells; the two records with a first stage of 2832 rows passed one to one; stored record 27/32)"),
    "H6": ("libJit_s3_H6.so", "b51d1f2898af9ea205a452c4888a430346faac6e3d6e988499d91abeb7284346", "put back the sensor-side design ogh2816_s3_v1"),
    "D16": ("libJit_s3_D16.so", "f5768f52237358762d341069f0b7b591e404e8266ed5f8c601bf0ee81644054f", "apply the output planes dmm7slot_s3_v1 (ten words: seven 4K planes of 14,942,208 bytes, as the FX6 kit's memory step)"),
    "D17": ("libJit_s3_D17.so", "a16da246cc8dad613ff0f36a4e36c9fbd88db9c67a9173d5b73d90c8c5eb2424", "put back the output planes dmm7slot_s3_v1"),
    "K16": ("libJit_s3_K16.so", "097534011011c2e5ac5c9d5298280d0ffa3bb063da0beada7d56d248951e8752", "apply the output size outsz4224_s3_v1 (one word: 4224 x 2816)"),
    "K17": ("libJit_s3_K17.so", "47f32a168dcd8db7390dc817fd64896931a40036f0c958e94a5ba3207e1d17d5", "put back the output size outsz4224_s3_v1"),
    "K19": ("libJit_s3_K19.so", "3b196f0fbd48a6b57539fc93ebd4a3335b360efacc8b2a3ac2ce92301c61a1eb", "apply the encoder-side design ogfile4224_s3_v1 (205 + 13 sites: 4224 x 2816 on both encoder cores, and the MP4 header size)"),
    "K20": ("libJit_s3_K20.so", "a128eb484c41c00311059783093933e917d97492637a2e3e00f347b5e10fb09a", "put back the encoder-side design ogfile4224_s3_v1 (also after J19)"),
    "J19": ("libJit_s3_J19.so", "3051e554f93c06d5d5aee1b925abfa49ccbb216f63bf5352e5e6ba7090d52f88", "apply the encoder-side design ogfile4224nm_s3_v1 (205 + 4 sites, without the MP4 header size)"),
    "R19": ("libJit_s3_R19.so", "17197cedf05051117eea2d79cc49f7e448cd443a2a0b0dd5feadaef5390917de", "apply the encoder-side design ogfile4224r300_s3_v1 (238 + 13 sites: as K19, the 100M record settings at 300 Mbps)"),
    "R20": ("libJit_s3_R20.so", "c106af2a44deaf5e290d6003d8a5178bc2edd0ed0b59fd0e698ef645ccca91b3", "put back the encoder-side design ogfile4224r300_s3_v1"),
    # N16 / N17 (2026-11-29, F1263): the output planes as D16 plus the HD layout's last 0x3f6 slot as a spacer. D16 put the HD layout over its
    # block and movie mode froze (FX3 and ZV-E1 testers; this camera's dump never reached the 4K mode). apply4224 uses N16; N17 also puts back D16.
    "N16": ("libJit_s3_N16.so", "2790476107455cea6e5ef6007400cf710a7cc6bde8585d36eb24cff3278dec85", "apply the output planes dmm7slot_s3_v2 (twelve words: D16's ten, and the HD layout's last 0x3f6 slot as an 8 KB spacer so that both layouts fit and every plane holds the picture)"),
    "N17": ("libJit_s3_N17.so", "51ca4bc83cefc0c921df3c78fc22b00e60dc91c022825f7e9b40539be9fcab62", "put back the output planes dmm7slot_s3_v2 (also D16's ten words)"),
    # Noise reduction control levers (CamNrv 3DNR bypass, CAMNRS spatial NR bypass, LIM28 bypass)
    "V16": ("libJit_s3_V16.so", "d972075de9f559a8e2c60f4409c61fe9deb30b4068264509ad3672fc5fc57dfe", "apply temporal 3DNR bypass nrvoff_s3_v1 (CamNrv mode 1)"),
    "V17": ("libJit_s3_V17.so", "112ad1e21b97d819f81ccc3b3c7af5bfd6b3aa671c13545729cb8f9595a8945b", "put back temporal 3DNR bypass nrvoff_s3_v1"),
    "Y16": ("libJit_s3_Y16.so", "27c707e87c96e110cf8a953ddc436b40acafcd236790a2d7d5aefd14535b8d12", "apply spatial NR bypass nrsoff_s3_v1 (CamNrOnOff = 1)"),
    "Y17": ("libJit_s3_Y17.so", "39eac473371ae861bf443d0bdf0eb34aec288b2406a96e06f025f277da8511b6", "put back spatial NR bypass nrsoff_s3_v1"),
    "U16": ("libJit_s3_U16.so", "2df33f0107ab1823e087ed3761ab26092fb91ac13740ab5f353f7bf169d4efde", "apply high-ISO LIM28 limiter bypass lim28off_s3_v1"),
    "U17": ("libJit_s3_U17.so", "46e954f1b8f3446d6c734f53d4fbd5717e591017cd82a5f540b54263ff458b31", "put back high-ISO LIM28 limiter bypass lim28off_s3_v1"),
    "Z16": ("libJit_s3_Z16.so", "9f6c0bc9acfc725fa230598f34980f9252f4d008be5bb780d982b1e90552da63", "apply spatial NR + LIM28 bypass nrslim28off_s3_v1"),
    "Z17": ("libJit_s3_Z17.so", "b3e9586804dd9213dd26d2e1548843455df19a60ef75ffd57e2d35a6d44ac21c", "put back spatial NR + LIM28 bypass nrslim28off_s3_v1"),
    # Animal Eye AF in video (A16/A17 = cpapp-b.bin CameraParamImpl::vfn2 movie gate bypass; A19/A20 = appFw.so feature matrix + HAITA count; emulated, not run on a camera yet)
    "A16": ("libJit_s3_A16.so", "d741215808644b38962817b66fbc14640b743f107d4840f23311131e9dae12eb", "apply Animal Eye AF in video coprocessor bypass animaleye_cp_s3_v1 (CameraParamImpl::vfn2)"),
    "A17": ("libJit_s3_A17.so", "5f0b1ca65cc111ddc975068bd869e013c661f168b8dd45854cec6138d89536a8", "put back Animal Eye AF in video coprocessor bypass animaleye_cp_s3_v1"),
    "A19": ("libJit_s3_A19.so", "c3a171f58272e565d3cce903be2c0709957f8c29db20d2cd9e4ca6d63634df50", "apply Animal Eye AF in video appFw.so patch animaleye_appfw_s3_v1 (feature matrix + HAITA MOVIE count)"),
    "A20": ("libJit_s3_A20.so", "6fb08f408e174aee8fc3dace726f83a9eebad3bea0914364fb93f8b8e3593b12", "put back Animal Eye AF in video appFw.so patch animaleye_appfw_s3_v1"),
    # B15 / E16 / E17 / B16 / B17: open-gate dead/hot-pixel fix (ddxbase_s3_v1; offline-emulated only, NOT yet run on a physical A7S III;
    # identical IMX510 mechanism hardware-proven on ZV-E1 2.02 in ArcaneLantern/zve1-open-gate-test#34).
    # Atomic 2-step build in cpapp-b.bin RAM: step 1 writes 39 cave words into the dead-zero text tail 0xae3f40..0xae3fdc (E16);
    # step 2 commits 1 single 4-byte word at 0x7abe34 (B16) so open-gate 0x8c0/0x28c0/0x820/0x2820 redirects its DDX lookup to
    # Sony's full-sensor 0x8000 BASE defect list.
    "B15": ("libJit_s3_B15.so", "3df5167d22cb9862069581fddc435a78dc8f7d00c19a539c13f353bbb339d073", "check (read-only) ddxbase_s3_v1: all 4 guards, 39 cave words and 1 commit word; no write"),
    "E16": ("libJit_s3_E16.so", "2357600ace34997798515df2cdda7bb871e3a4391aca558232107279ad8e041b", "apply ddxbase_s3_v1 step 1 (cave: 39 dead-code words at 0xae3f40..0xae3fdc)"),
    "E17": ("libJit_s3_E17.so", "2b2559a14d7f9436045735d52266ead3298a268b71bc7a1766fed0eaf0cefa22", "put back ddxbase_s3_v1 step 2 (zero 39 cave words at 0xae3f40..0xae3fdc)"),
    "B16": ("libJit_s3_B16.so", "1f4771438094448bffe98d0f3d33449afc200995667de94ff980a1d3783d0e30", "apply ddxbase_s3_v1 step 2 (1 single atomic commit word at 0x7abe34)"),
    "B17": ("libJit_s3_B17.so", "7cf832e7695fc95605246891bc32df01f49b3d4b6355e03cf58b71a08bba7658", "put back ddxbase_s3_v1 step 1 (1 single atomic commit word at 0x7abe34 back to stock)"),
    # G36 / G37 / G38 (2026-12-06): Big 6 Home Screen, big6_s3_v1 (port of the A7 IV's big6_v1, which works on an A7 IV): Sony's HOME function on
    # the movie custom keys, three key-type bytes of appFw.so's custom-key table (0x3f0ee8e, 0x3f0ee8f, 0x3f0ee93: column 6, types 0xe / 0xf /
    # 0x13). Levels 36 (check, read-only), 37 (apply) and 38 (put back) of helper/readcheck.c; each library prints the design's build id, which
    # this runner checks (DESIGN_BUILD). Built and emulated (30/30 on the A7S III's own appFw.so); NOT RUN ON AN A7S III yet.
    "G36": ("libJit_s3_G36.so", "798b154fe8554dcafc897675d14b0357a9ce216a7434761cb4ff2f1967435b48", "check (read-only) the Big 6 Home Screen key big6_s3_v1 (three custom-key bytes); no write"),
    "G37": ("libJit_s3_G37.so", "7c321880efcda55928dd32a3424bf586c4405f78d424b683d793b239745f4ad1", "apply the Big 6 Home Screen key big6_s3_v1 (Sony's HOME function on the movie custom keys: three custom-key bytes)"),
    "G38": ("libJit_s3_G38.so", "89ab999477909c6860cc51a72de726e74ed1097173bad39f3be3663a4252c56c", "put back the Big 6 Home Screen key big6_s3_v1 (HOME leaves the movie custom-key lists)"),
    # M16 / M17 (2026-12-10; EXPERIMENTAL, NOT RUN ON A CAMERA OR WITH A VIDEO ASSIST): Blackmagic RAW metadata to a Blackmagic Video Assist,
    # as the FX3 sends it. M16 = level 16 with brawmeta_s3_v1: new coprocessor code (2,165 bytes in the code section's padding at 0xae3100,
    # below ddxbase's cave), then three hooks (packet builder, infoframe task, EDID parser); a failed write is undone hooks first.
    # M17 = level 17 with brawhooks_s3_v1: the three hooks only (the unused code stays until power-off).
    "M16": ("libJit_s3_M16.so", "b348583ddb367ae3ee28bda1447453a18d489b4bfb7a3fa0674d7baeabe82e0c", "apply the Blackmagic RAW metadata brawmeta_s3_v1 (EXPERIMENTAL: 536 words of new coprocessor code, then 3 hooks)"),
    "M17": ("libJit_s3_M17.so", "3047993a73872c98c038fd7b6bb07cd3450fd3f3b74f3df7558c39042dde117d", "put back the 3 hooks of brawmeta_s3_v1 (brawhooks_s3_v1; the unused code stays until power-off)"),
    # r16 / r17: 4-Axis Anamorphic IBIS Roll Lock ibisroll_s3_v1 (5 words in cpapp-b.bin; OFFLINE-EMULATED ONLY — NOT YET RUN ON PHYSICAL HARDWARE)
    "r16": ("libJit_s3_r16.so", "080be0ecc99da8983cc3efce106012cff4fd68f4afb1132ab4904b6edc81b08e", "apply ibisroll_s3_v1 (4-Axis Anamorphic IBIS Roll Lock: disable Roll axis compensation, preserve Pitch/Yaw/X/Y; OFFLINE-EMULATED ONLY — NOT YET RUN ON PHYSICAL HARDWARE)"),
    "r17": ("libJit_s3_r17.so", "2f5d008a24316fb0210c9cbad6f9a07cc1dd643003a11e4ee072554653d0c1e5", "put back ibisroll_s3_v1 (restore stock 5-axis IBIS)"),
    # Cine EI suite (cineei2_s3_v1 + ceiiso_s3_v1 + bkclamp3_s3_v1; offline-emulated only, NOT yet run on physical hardware)
    "o40": ("libJit_s3_o40.so", "b2fa11e9bc11b286bfc17ae1d7310167d1ceea8f23438173416a9d2ad173029b", "check (read-only) cineei2_s3_v1: cave, BK4 hooks, predicates, UI, counters and spans; no write"),
    "o41": ("libJit_s3_o41.so", "0f21f78ed1258272dbcd0d42ab88de72da75dd7c047ce2d9b0ee9143cc108437", "apply cineei2_s3_v1 (Cine EI / Cine EI Quick, Base ISO, Exposure Index, BK4 clamp)"),
    "o42": ("libJit_s3_o42.so", "e606fd90bc83377e1388e96be11b46715b55b0de52e4679a95b12bf1db7acbdb", "put back cineei2_s3_v1 back to stock (clamp live Log Shooting <= 1 first)"),
    "t40": ("libJit_s3_t40.so", "e6e8c1b9d5b0ba144d528e5a5c3ed6e506524b36759db17805ed67974c33c15e", "check (read-only) ceiiso_s3_v1: class map 0x5ac2c70 guards and OT_UUD slot 0x5ac2cd8; no write"),
    "t41": ("libJit_s3_t41.so", "cb9e239b374cfbe42e5d0f6f966eba7f3479c4fbddfbd2ba84cea49a103e2503", "apply ceiiso_s3_v1 (force ISO to Base ISO in Cine EI: slot 0x5ac2cd8 := ALCIN_UUD)"),
    "t42": ("libJit_s3_t42.so", "309c7a8f9ba27e73c8fe266d235f293fc674aa229868c63b2f30b45d12d8bd13", "put back ceiiso_s3_v1 (slot 0x5ac2cd8 := 0)"),
    "i36": ("libJit_s3_i36.so", "a9462fc063458c82445a7431e69feed6db6ad012e4beedd3534660d23278dd28", "check (read-only) bkclamp3_s3_v1: Backup_write stub, funnel guards and clamp cave; no write"),
    "i37": ("libJit_s3_i37.so", "57fbe42f1f3b0f75604269be639d66fa415b316c0ad5d99c6f2b7b6320ce22b9", "apply bkclamp3_s3_v1 (clamp Backup writes 0x02cf1020/1 low byte 2/3 -> 1 in private .bss)"),
    "i38": ("libJit_s3_i38.so", "0f6e0282036cc1610f737eb92dc41af2843025fd755fe955ce4c7cccbe0af644", "put back bkclamp3_s3_v1 back to stock"),
    # 12MP 3840x2560 59.94p / 50p open gate (OFFLINE-EMULATED ONLY - not yet tested on physical hardware; layered on L5 + L19).
    # V5 / V6 = 0x820 sensor side (ogsq60_s3_v1, NTSC + PAL MULTI_REC); Y19 / Y20 = 26 descriptors + 64 profile heights (ogfile2560_60p_s3_v1);
    # Z19 / Z20 = encoder LD block 0x474 -> 0x486 (encmem_s3_v1).
    "V5": ("libJit_s3_V5.so", "3deda8d9af1a6352bbdc5d5b18b199814da52a3f8c2bcb789b3704a3b82e42a5", "apply the 59.94p/50p sensor-side design ogsq60_s3_v1 (drive mode 0x820, NTSC + PAL; needs L5 first) - OFFLINE-EMULATED ONLY"),
    "V6": ("libJit_s3_V6.so", "cd3a1c365b9e0e3769410ca4a4573770d7bc68b4ec35501fdbc5afbbdeb8e624", "put back the 59.94p/50p sensor-side design ogsq60_s3_v1 (before L6) - OFFLINE-EMULATED ONLY"),
    "Y19": ("libJit_s3_Y19.so", "4bae4ae735b490b55549cc8ff4c3a89201b2a29740998fcf7142d6bd5c61ed71", "apply the 59.94p/50p encoder-side design ogfile2560_60p_s3_v1 (26 descriptors + 64 profile heights = 90 sites; needs L19 first) - OFFLINE-EMULATED ONLY"),
    "Y20": ("libJit_s3_Y20.so", "ca97de8fe003e66151e49ce4d8d5884177004c4fde7fad8c1f4fc1ab28907393", "put back the 59.94p/50p encoder-side design ogfile2560_60p_s3_v1 (after Z20, before L20) - OFFLINE-EMULATED ONLY"),
    "Z19": ("libJit_s3_Z19.so", "bf206abf9ee938826b2c35732d1fefcb925da85f0d3b322b5919be5ddb0cbcc4", "apply the encoder LD memory bump encmem_s3_v1 (row 3 LD 0x474 -> 0x486, for HS 4K 4:2:2 10-bit 59.94p/50p; needs Y19 first) - OFFLINE-EMULATED ONLY"),
    "Z20": ("libJit_s3_Z20.so", "d814e8c55ca2e762abea7f409245600c40821bdbf63fec8022129f2c6e7e71ab", "put back the encoder LD memory bump encmem_s3_v1 (before Y20) - OFFLINE-EMULATED ONLY"),
    # W19 / W20: 4K 100p/120p Gyroflow metadata gyro120_s3_v1 (1 instruction in libmpr.so mpr::GetLmbMlogRecStatus; OFFLINE-EMULATED ONLY — not yet tested on physical hardware)
    "W19": ("libJit_s3_W19.so", "f08329ff85a41b15bb543c30a6f4e4f3d81959d282cecd882c2e73cbffd05070", "apply gyro120_s3_v1 (4K 100p/120p Gyroflow metadata: relax SD card fps<=60 cap in libmpr.so mpr::GetLmbMlogRecStatus; OFFLINE-EMULATED ONLY — not yet tested on physical hardware)"),
    "W20": ("libJit_s3_W20.so", "4d7c24b06cff1504bc5660ad1deec23473e8f43df5f40afdd2162f99c458e82e", "put back gyro120_s3_v1 (restore stock SD card fps<=60 cap in mpr::GetLmbMlogRecStatus)"),
    # w16/w17: FX2-style AWB priority erlla-97 (-1/0/97; default) in cpapp-b.bin RX RAM only (zero backup writes; OFFLINE-EMULATED ONLY).
    "w16": ("libJit_s3_awb97a.so", "c9cde6c46b4c7d6bea7b9253694a60d7bdc0bdded71b766a243b8192098e55d1", "apply awbprio97_s3_v1 (FX2-style AWB priority erlla-97: -1/0/97, volatile CP RX only, zero backup writes; OFFLINE-EMULATED ONLY)"),
    "w17": ("libJit_s3_awb97p.so", "ba122916c2f739071dcb3133e86eefd192fa6d4a9696390ac9b2f97bcbeeed07", "put back awbprio97_s3_v1 (restore stock AWB priority LDRB.W sites; OFFLINE-EMULATED ONLY)"),
    # x16/x17: FX2-style AWB priority fx2-stock-88 (-1/0/88; exact ILME-FX2 1.01 BK4 factory) in cpapp-b.bin RX RAM only (OFFLINE-EMULATED ONLY).
    "x16": ("libJit_s3_awb88a.so", "148c67225523e24448585b4c55a3151311cda65dcdaac465075e8976b70f308c", "apply awbprio88_s3_v1 (FX2-style AWB priority fx2-stock-88: -1/0/88, exact FX2 1.01 BK4 factory, volatile CP RX only; OFFLINE-EMULATED ONLY)"),
    "x17": ("libJit_s3_awb88p.so", "5d199897d7d8d5958d21d4274b066858df4d6d2040fcc043b4d0acc03df1ab6b", "put back awbprio88_s3_v1 (restore stock AWB priority LDRB.W sites; OFFLINE-EMULATED ONLY)"),
    # q16/q17: LUT Custom Keys unlock lutck_s3_v1 (8 flag bytes in appFw.so PT_LOAD[0] RX; Still=0; zero code slots; OFFLINE-EMULATED ONLY).
    "q16": ("libJit_s3_lutck_apply.so", "6e65b3fd7e06a35a5609c0d334e2e79ea6eb266d1fe68450360097794f2a591a", "apply lutck_s3_v1 (Display LUT Switch 0x59c + Select LUT 0x1f5 Custom Key unlock; Still=0; OFFLINE-EMULATED ONLY)"),
    "q17": ("libJit_s3_lutck_putback.so", "f5e190729c71fb006c35366a6be41a75a32a0df1a05b3b30fe53c14421f13ef3", "put back lutck_s3_v1 (restore stock Custom Key LUT flags; OFFLINE-EMULATED ONLY)"),
    "m43": ("libJit_s3_m43.so", "063f4a5319703498ef9a17d2dcbbd8e084cab32aad1aedb9596617c7394823b3", "check hdmi32_s3_v1 (24 sites, 12 guards, read-only; offline-emulated only)"),
    "m44": ("libJit_s3_m44.so", "4f041eed9ad8c349c101298573e41a3055f44f9f48a153f1cf41d8d3da268c9c", "apply hdmi32_s3_v1 (24 sites / 25 ordered writes: HDMI 3:2 framing/desqueeze/bars)"),
    "m45": ("libJit_s3_m45.so", "444ebcfe6fec27c091f13a5446d16a8cc08a4226a716afc038a9d4071d504b92", "put back hdmi32_s3_v1 (24 sites / 25 ordered writes back to stock)"),
    "m46": ("libJit_s3_m46.so", "ea261ddcf23c09a694dbf1698966be362f8a17fa33745f7d89fc63d3def85bd3", "check hdmi32_pro_s3_v1 (60 sites, 7 guards, read-only; offline-emulated only)"),
    "m47": ("libJit_s3_m47.so", "ffffdc19ec4968e03bd323d71f4059840464e89fad3540fbb5281cd5fdc905e3", "apply hdmi32_pro_s3_v1 (60 sites: HDMI 3:2 Cinema OSD full-height active/letterbox)"),
    "m48": ("libJit_s3_m48.so", "8f3fca179cffc240ad08e271f1a7984a8ac95dff3b1b804b83aaf029c1e64a77", "put back hdmi32_pro_s3_v1 (60 sites back to stock)"),
    # HL16/HL17: Electronic level on Histogram DISP screen histlvl_s3_v1 (2 raw appFw.so PT_LOAD[0] bytes; 0 caves; OFFLINE-EMULATED ONLY).
    "HL16": ("libJit_s3_histlvl_apply.so", "12162922dca7eeabf95972dce05506cd9051a2d0a3b9900dfa5c1aa4f740fb94", "apply histlvl_s3_v1 (EVF/LCD Histogram DISP electronic level, 2B appFw.so; OFFLINE-EMULATED ONLY)"),
    "HL17": ("libJit_s3_histlvl_putback.so", "283211a5bed0d5b381baddf62798f20916284db057ab8d9cacf1c6cbf5343ebf", "put back histlvl_s3_v1 (restore stock Histogram DISP bytes; OFFLINE-EMULATED ONLY)"),
    # DC16/DC17: LCD display color calibration dcal_warm_s3_v1 (132B Thumb-2 stub, warm-d65, LCD r4==0 / EVF stock, 0 flash writes; OFFLINE-EMULATED ONLY).
    "DC16": ("libJit_s3_dcal_apply.so", "7c8f89e9e749b78161e283312e35ca28ab32e4911fe355d021e75e8d815b727a", "apply dcal_warm_s3_v1 (LCD warm-d65 132B stub, EVF stock, volatile CP RAM; OFFLINE-EMULATED ONLY)"),
    "DC17": ("libJit_s3_dcal_putback.so", "1b6f22ff81a5a36573d0d8dd44a8d2aa5b8a5721a812e5839d7a3159c4bcc903", "put back dcal_warm_s3_v1 (restore stock VPH hooks & cave; OFFLINE-EMULATED ONLY)"),
    # DP16/DP17: De-squeeze photo-mode aspect protection dsqpp_s3_v1 (76B in-place cpapp-b.bin, 0 caves; OFFLINE-EMULATED ONLY).
    "DP16": ("libJit_s3_dsqpp_apply.so", "bab1bb4c8e02d810a691420bbfcf544d986769829ee35b0e79af238c3d0d51e5", "apply dsqpp_s3_v1 (de-squeeze photo-mode aspect protection, 76B in-place; OFFLINE-EMULATED ONLY)"),
    "DP17": ("libJit_s3_dsqpp_putback.so", "ac459144c1f21c5c10c0a783feb2c1474f0a6f95ba68cf8d05a38df34c804fb0", "put back dsqpp_s3_v1 (restore stock DSQ_CALC; OFFLINE-EMULATED ONLY)"),
    # VN16/VN17: Video NR Off (Temporal+Spatial) vnroff_s3_v1 (3B in-place cpapp-b.bin, 0 caves, 0 overlap vs nrsoff/nrvoff; OFFLINE-EMULATED ONLY).
    "VN16": ("libJit_s3_vnroff_apply.so", "7f68b8f32ce3c65affac478bb6d2f7c4f3e20a2d98c63d800d9b6dd464e4e88a", "apply vnroff_s3_v1 (Video NR Off Temporal+Spatial, 3B in-place; OFFLINE-EMULATED ONLY)"),
    "VN17": ("libJit_s3_vnroff_putback.so", "d879f6ed87c1e3e35c531b0c47b2b7a30a8810007e89f5c61c6ba0ccf1a66388", "put back vnroff_s3_v1 (restore stock CamNrv & IsCamNrsDisabled; OFFLINE-EMULATED ONLY)"),
    # RT16/RT17: og-remaintime-300m (libmpr.so, 100 B cave @ 0x2eaf9c..0x2eb000 + 1 bl @ 0x12c920, DT_NEEDED=[]; never pair w/ --rate100; OFFLINE-EMULATED ONLY).
    "RT16": ("libJit_s3_rt300_apply.so", "ff7ff9b69e0c79078f11aff3bb9b6f9fd4cb0a36ca6ade832d6fe5f49bfdd7eb", "apply og_rt300_s3_v1 (CalcRecordableTime 300 Mbps fix; 11 tier_300M profiles; never pair w/ --rate100; OFFLINE-EMULATED ONLY)"),
    "RT17": ("libJit_s3_rt300_putback.so", "1ce1aac8c5ec358a097817a9f645ad56ebfab9503130602cf276acd2ba31c862", "put back og_rt300_s3_v1 (restore stock CalcRecordableTime call in libmpr.so; OFFLINE-EMULATED ONLY)"),
}
# The design each step's library reports (levels 36 to 38); its build id is ct6_level1_run.DESIGN_BUILD's.
STEP_DESIGN = {"G36": "big6_s3_v1", "G37": "big6_s3_v1", "G38": "big6_s3_v1"}
PINS.update({k: v[:2] for k, v in WRITE_STEPS.items()})
LEVELS.update({k: {"L": 200, "S": 300, "C": 400, "N": 500, "H": 600, "D": 700, "K": 800, "J": 900, "R": 1000, "V": 1100, "Y": 1200, "U": 1300, "Z": 1400, "A": 1500, "B": 1600, "E": 1700, "G": 1800, "M": 1900, "r": 3100, "o": 5100, "t": 5200, "i": 5300, "W": 3200, "m": 3200, "w": 7100, "x": 7200, "q": 7400}[k[0]] + int(k[1:]) for k in WRITE_STEPS if k[1:].isdigit()})
LEVELS.update({"HL16": 8116, "HL17": 8117, "DC16": 8216, "DC17": 8217, "DP16": 8316, "DP17": 8317, "VN16": 8416, "VN17": 8417, "RT16": 8516, "RT17": 8517})
STEP_LEVEL_NUM = {"HL16": "8116", "HL17": "8117", "DC16": "8216", "DC17": "8217", "DP16": "8316", "DP17": "8317", "VN16": "8416", "VN17": "8417", "RT16": "8516", "RT17": "8517"}
WHICH = "check"
FIT_4224 = [4240, 2816, 8, 0, 4224, 2816, 0, 0, 0, 0]   # the second scaler's block in the 4224x2816 state (build/build_og_s3_native.py, the firmware's own fit)


def write_result(data):
    """The facts of a write step's result (the A7 IV helper's report format)."""
    import hashlib
    text = data.decode("utf8", "replace")
    lines = text.split("\n")
    pick = lambda start: next((ln for ln in lines if ln.startswith(start)), None)
    verdict = next((ln for ln in lines if ln.startswith("== level ") and " verdict: " in ln), None)
    outcome = (("CHECK " + verdict.split("verdict: ", 1)[1].split(":")[0]) if verdict else "UNDO INCOMPLETE" if pick("!! UNDO INCOMPLETE") else "DONE" if pick("DONE: ") else "NOTHING TO DO" if pick("NOTHING TO DO") else
               "NOT DONE (everything put back)" if pick("NOT DONE: ") else "NOTHING WRITTEN" if any("nothing is written" in ln for ln in lines) else "UNKNOWN")
    problems = [ln for ln in lines if ln.startswith("!!")]
    design = STEP_DESIGN.get(WHICH)
    want = R.DESIGN_BUILD.get(design) if design else None
    if want:                                         # a level 36/37/38 library prints its design's build id after its first line
        got = next((ln[6:] for ln in lines if ln.startswith("build ") and len(ln) == 38), None)
        if got != want:
            problems.append("!! the library reports build %s, not %s: it is not the library this kit pins" % (got or "(none)", want))
            outcome = "NOT THE PINNED BUILD (" + outcome + ")"
    return {"bytes": len(data), "sha256": hashlib.sha256(data).hexdigest(), "header_ok": lines[0].startswith("readcheck 1 level %s" % STEP_LEVEL_NUM.get(WHICH, WHICH[1:])),
            "euid": "see the result", "sections": [ln for ln in lines if ln.startswith("== ")], "problems": len(problems),
            "complete": any(ln.startswith("== done") for ln in lines[-3:]),
            "s3": {"step": WHICH, "what": WRITE_STEPS[WHICH][2], "outcome": outcome, "ok": outcome in ("DONE", "NOTHING TO DO", "CHECK READY", "CHECK APPLIED"),
                   "outcome_line": verdict or pick("DONE: ") or pick("NOTHING TO DO") or pick("NOT DONE: ") or pick("!! UNDO INCOMPLETE"), "problem_lines": problems}}


def reference():
    return json.loads((S3 / "s3_reference.json").read_text(encoding="utf8"))


def expected():
    return json.loads((S3 / "s3_expected.json").read_text(encoding="utf8"))


# ------------------------------------------------------------ reading a result

def coherent_state(lines, facts):
    """Return 'stock', 'applied', or None from complete s3read_v9 evidence."""
    spec = expected()
    header = "s3read %s %s for ILCE-7SM3 5.01; read-only" % (spec["label"], WHICH)
    if not lines or lines[0] != header or lines[-3:].count("== done") != 1 or facts["problem_lines"]:
        return None
    verdicts = [line for line in lines if line.startswith("VERDICT ")]
    if verdicts == ["VERDICT READY (stock preflight)"]:
        mode = "stock"
    elif verdicts == ["VERDICT READY (open gate applied)"]:
        mode = "applied"
    else:
        return None
    hashes = re.findall(r" sha256 ([0-9a-f]{64})  SAME as the 5\.01 update$", "\n".join(lines), re.M)
    if facts["identity_differs"] or sorted(hashes) != sorted([*spec["id_files"].values(), *spec["id_pages"].values()]):
        return None

    # Match addresses as well as counts: a duplicate row cannot stand in for a missing read.
    if len(facts["coprocessor_sites"]) != sum(1 for ln in lines if ln.startswith("site ")):
        return None
    sensor = {int(row["address"], 16): row for row in spec["cp_sites"]}
    for row in facts["coprocessor_sites"]:
        want = sensor.pop(int(row["address"], 16), None)
        if not want or row["length"] != want["length"] or row["name"] != want["name"]:
            return None
        name, state, soft = want["name"], row["state"], want["soft"]
        runtime = state == "OTHER (not counted: filled at run time)"
        if not soft:
            if state not in ("STOCK", "TARGET"):
                return None
            if (mode == "stock" and state != "STOCK") or (mode == "applied" and state != "TARGET"):
                return None
        else:
            if state not in ("STOCK", "TARGET") and not runtime:
                return None
            if name == "stored_record":
                if mode == "stock" and state not in ("STOCK", "OTHER (not counted: filled at run time)"):
                    return None
                if mode == "applied" and state not in ("TARGET", "OTHER (not counted: filled at run time)"):
                    return None
            elif name == "outsize":
                if mode == "stock" and state not in ("STOCK", "OTHER (not counted: filled at run time)"):
                    return None
                if mode == "applied" and state != "TARGET":
                    return None
            elif name in ("outsize_guard0", "outsize_guard1"):
                if mode == "stock" and state not in ("STOCK", "OTHER (not counted: filled at run time)"):
                    return None
                if mode == "applied" and state != "STOCK":
                    return None
            else:
                return None
    if sensor:
        return None

    design_path = HERE.parents[1] / "modding/designs/ogfile2560_hs_s_s3_v2.json"
    try:
        design = json.loads(design_path.read_text(encoding="utf8"))
    except (OSError, ValueError):
        return None
    unseen = {("lm" if site["binary"] == "libmpr.so" else "av", int(site["file_off"], 16)): (site["old"], site["new"])
              for site in design["patches"]}
    if sum(kind == "lm" for kind, _ in unseen) != spec["lm_sites"] or len(unseen) != spec["lm_sites"] + spec["av_sites"]:
        return None
    hdr_offsets = (0x223CC4, 0x223D10)
    hdr_states = []
    for line in lines:
        if not line.startswith(("lm ", "av ")):
            continue
        row = re.fullmatch(r"(lm|av) (0x[0-9a-f]+)(?: at 0x[0-9a-f]+)? bytes ([0-9a-f]+)  (STOCK|TARGET)", line)
        if not row:
            return None
        key = (row[1], int(row[2], 16))
        pair = unseen.pop(key, None)
        if not pair:
            return None
        old_hex, new_hex = pair
        if row[3] != (old_hex if row[4] == "STOCK" else new_hex):
            return None
        if key[0] == "lm" and key[1] in hdr_offsets:
            if mode == "stock" and row[4] != "STOCK":
                return None
            hdr_states.append(row[4])
        else:
            if (mode == "stock" and row[4] != "STOCK") or (mode == "applied" and row[4] != "TARGET"):
                return None
    if unseen:
        return None
    if mode == "applied" and sorted(hdr_states) not in (["STOCK", "STOCK"], ["TARGET", "TARGET"]):
        return None
    guards = [line.split()[1] for line in facts["avcam_guards"] if line.endswith("  SAME")]
    if len(guards) != len(facts["avcam_guards"]) or sorted(guards) != sorted(spec["av_guards"]):
        return None
    return mode


def check_result(data):
    """The facts of a result file. Keys the A7 IV runner prints, plus this helper's own under "s3"."""
    if WHICH in WRITE_STEPS:
        return write_result(data)
    text = data.decode("utf8", "replace")
    lines = text.split("\n")
    head = lines[0] if lines else ""
    count = lambda pat: sum(1 for ln in lines if re.search(pat, ln))
    verdict = next((ln for ln in lines if ln.startswith("VERDICT ")), "no verdict line")
    pages = {}
    for ln in lines:
        if ln.startswith("cppage "):
            _, name, addr, hx = ln.split(" ", 3)
            pages[int(addr, 16)] = (name, bytes.fromhex(hx.strip()))
    sites = []
    for ln in lines:
        m = re.match(r"site (\S+) (0x[0-9a-f]+) len (\d+)(?: bytes (?:differing from stock )?(\S+))?  (STOCK|TARGET|OTHER.*|NOT READ)$", ln)
        if m:
            sites.append({"name": m.group(1), "address": m.group(2), "length": int(m.group(3)), "shown": m.group(4), "state": m.group(5)})
    s3 = {"header": head, "verdict": verdict,
          "identity_same": count(r"SAME as the 5\.01 update$"), "identity_differs": count(r"DIFFERS from the 5\.01 update$"),
          "coprocessor_sites": sites, "libmpr_sites": [ln for ln in lines if ln.startswith("lm ")],
          "avcam_stock": count(r"^av .*  STOCK$"), "avcam_target": count(r"^av .*  TARGET$"), "avcam_other": count(r"^av .*  OTHER$"),
          "avcam_guards": [ln for ln in lines if ln.startswith("guard ")], "problem_lines": [ln for ln in lines if ln.startswith("!!")],
          "pages": len(pages)}
    state = coherent_state(lines, s3)
    s3["state"] = state or "not_ready"
    s3["ready"] = state in ("stock", "applied")
    if not s3["ready"]:
        s3["verdict"] = "VERDICT NOT READY"
    cmd = re.search(r"== file /proc/cmdline\n(.*?)\n== end", text, re.S)
    ver = re.search(r"== file /proc/version\n(.*?)\n== end", text, re.S)
    s3["kernel_command_line"], s3["kernel_version"] = (cmd.group(1).strip() if cmd else None), (ver.group(1).strip() if ver else None)
    if pages:
        s3["decoded"] = decode_pages(pages)
    import hashlib
    return {"bytes": len(data), "sha256": hashlib.sha256(data).hexdigest(), "header_ok": head.startswith("s3read ") and "ILCE-7SM3 5.01" in head, "euid": "not read",
            "sections": [ln for ln in lines if ln.startswith("== ")], "problems": len(s3["problem_lines"]), "complete": "== done" in lines[-3:],
            "s3": s3, "_pages": pages}


def decode_pages(pages):
    """What the dump's coprocessor pages say, set against the firmware file's tables."""
    ref, out = reference(), {}

    def mem(addr, n):
        b = bytearray()
        while n:
            page = pages.get(addr & ~0xFFF)
            if page is None:
                return None
            take = min(n, 4096 - (addr & 0xFFF))
            b += page[1][addr & 0xFFF:(addr & 0xFFF) + take]
            addr, n = addr + take, n - take
        return bytes(b)

    # the sensor register shadow against each column of the register matrix
    rows = [(a, bytes.fromhex(h)) for a, h in ref["matrix"]]
    shadow = [(a, mem(a, 1)) for a, _ in rows]
    if all(v is not None for _, v in shadow):
        score = [sum(1 for (a, cols), (_, v) in zip(rows, shadow) if cols[k] == v[0]) for k in range(12)]
        best = max(range(12), key=lambda k: score[k])
        users = [ref["mode_ids"][i] for i, (col, _) in enumerate(ref["column_map"]) if col == best]
        out["sensor_registers"] = {"rows": len(rows), "rows_equal_per_column": score, "closest_column": best, "modes_using_it": users,
                                   "rows_differing_from_it": [[i, hex(a), cols[best], v[0]] for i, ((a, cols), (_, v)) in enumerate(zip(rows, shadow)) if cols[best] != v[0]][:64],
                                   "window_rows_6_7_24_42": [shadow[i][1][0] for i in (6, 7, 24, 42)]}
    # the matrix itself as the camera holds it
    m0 = int(ref["matrix_address"], 16)
    got = mem(m0, 16 * len(rows)) if (m0 & ~0xFFF) in pages else None
    if got is not None:
        want = b"".join(struct.pack("<I", a) + cols for a, cols in rows)
        out["matrix_equals_file"] = got == want
    # the stored drive-parameter records against the emulated ones
    r0, size = int(ref["records_address"], 16), ref["record_size"]
    recs = {}
    for i, mid in enumerate(ref["mode_ids"]):
        b = mem(r0 + i * size, size)
        if b is None:
            continue
        emu = bytes.fromhex(ref["emulated_stock_records"][mid])
        diff = [o for o in range(size) if b[o] != emu[o]]
        recs[mid] = {"index": i, "all_zero": not any(b), "bytes_differing_from_emulation": len(diff), "offsets": [hex(o) for o in diff[:48]], "record": b.hex()}
    out["stored_records"] = recs
    t = mem(int(ref["size_table_address"], 16), 128)
    if t is not None:
        out["size_table"] = [list(struct.unpack_from("<HHI", t, 8 * k)) for k in range(16)]
    # v3: the second scaler's state. The A7 IV's layouts at the addresses matched for this build; the three "predicted" addresses are the
    # A7 IV's distance from the division block and are NOT confirmed, so every place where a picture size of interest occurs is listed too.
    st = {}
    blk = mem(0x140043C, 0x20)                    # A7 IV 0x145091c: in w, in h, start x, y, w-1, h-1, start fractions, size fractions (q16)
    if blk is not None:
        w = struct.unpack_from("<10H", blk)
        st["second_scaler_block_0x140043c"] = {"words": list(w), "start": [round(w[2] + w[6] / 4096, 3), round(w[3] + w[7] / 4096, 3)],
                                                        "size": [round(w[4] + w[8] / 4096, 3), round(w[5] + w[9] / 4096, 3)]}
    inp = mem(0x1400478, 8)                       # A7 IV 0x1450958
    if inp is not None:
        st["second_scaler_input_0x1400478"] = list(struct.unpack_from("<4H", inp))
    ws = mem(0x11B5C40, 0xDC)                     # A7 IV 0x11e1510: pixel aspect +0x48, scales +0x4c / +0x50 (Q12), zoom +0x24 (Q16)
    if ws is not None:
        st["resize_work_0x11b5c40"] = {"pixel_aspect_q12": struct.unpack_from("<i", ws, 0x48)[0], "scale_h_q12": struct.unpack_from("<i", ws, 0x4C)[0],
                                       "scale_v_q12": struct.unpack_from("<i", ws, 0x50)[0], "zoom_q16": struct.unpack_from("<i", ws, 0x24)[0], "head": ws[:0x60].hex()}
    se = mem(0x1401FF8, 0x20)                     # A7 IV 0x1452488: +0x10 flags, +0x18 / +0x1a units
    if se is not None:
        st["resize_settings_0x1401ff8"] = se.hex()
    dv = mem(0x1400888, 0x5A0)                    # A7 IV 0x1450d70: per unit, stride 0x150: +0xc in start, +0x10 in width, +0x20 out width
    if dv is not None:
        st["division_units_0x1400888"] = [{"in_start": struct.unpack_from("<I", dv, k * 0x150 + 0xC)[0], "in_width": struct.unpack_from("<I", dv, k * 0x150 + 0x10)[0],
                                           "out_width": struct.unpack_from("<I", dv, k * 0x150 + 0x20)[0]} for k in range(4)]
    seen = {}
    pairs = {(4240, 2832), (4240, 2392), (4240, 2385), (4240, 2848), (4240, 2408), (3840, 2560), (3840, 2160), (1920, 1080), (2144, 2392), (2096, 2392), (2176, 2408),
             (4224, 2816), (4240, 2816), (4264, 2832), (2144, 2816), (2096, 2816), (2176, 2832), (2128, 2832)}      # the 4224x2816 state
    for addr, (name, blob) in sorted(pages.items()):
        if name not in ("context", "resizework", "resizestate"):
            continue
        for o in range(0, 4096 - 3, 2):
            p = struct.unpack_from("<HH", blob, o)
            if p in pairs:
                seen.setdefault("%dx%d" % p, []).append(hex(addr + o))
    st["where_sizes_occur"] = {k: v[:40] for k, v in sorted(seen.items())}
    if any(n in ("context", "resizework", "resizestate") for n, _ in pages.values()):
        out["scaler_state"] = st
    # v8: what the screen steps change, and what decides them. The panel's aspect code comes from a panel-type byte (0x1e58b8): type 2 is
    # a 4:3 panel, 3 a 3:2 panel, 1 a 16:9 one. A 16:9 picture on a 4:3 panel is letterboxed at width x n/d, n and d being the two constants.
    disp = {}
    types = mem(0x14B9600, 1), mem(0x14B9730, 1)
    if None not in types:
        name = {1: "16:9", 2: "4:3", 3: "3:2"}
        rear, finder = (1 if types[0][0] >= 4 else types[0][0]), min(types[1][0], 2)
        disp["panel_types"] = {"rear_0x14b9600": types[0][0], "rear_aspect": name.get(rear, "none"), "viewfinder_0x14b9730": types[1][0], "viewfinder_aspect": name.get(finder, "none")}
    fit, con = mem(0x1E4C78, 8), mem(0x1E4F98, 8)
    if fit is not None and con is not None:
        n, d = con[2], con[6]
        known = {(9, 16): "16:9, stock", (2, 3): "3:2", (1, 2): "2:1", (5, 12): "2.4:1"}
        disp["fit_16x9_picture"] = {"on_4x3_panel_0x1e4c78": struct.unpack_from("<I", fit, 0)[0], "on_3x2_panel_0x1e4c7c": struct.unpack_from("<I", fit, 4)[0]}
        disp["ratio_constants_0x1e4f98"] = {"words": con.hex(), "height": "width x %d/%d" % (n, d),
                                            "state": known.get((n, d), "unknown") if con[:2] + con[3:6] + con[7:] == bytes.fromhex("4ff00e08bf20") else "not the expected instructions"}
    rows = {}
    for t in (0xD4D744, 0xD4D7BC, 0xD4D834):
        b = mem(t, 0x78)
        if b is not None:
            rows[hex(t)] = {"row%d" % r: list(struct.unpack_from("<4H", b, 8 * (5 * r + 3))) for r in range(3)}
    if rows:
        disp["frame_rectangles_16x9_picture"] = rows
    if disp:
        out["display"] = disp
    # The camera core's periodic log record (0x1401064, filled at 0x4297d8 when its sensor readings update). It is the one place a dump
    # shows state from BEFORE the USB session: at dump time the sensor sleeps (drive mode 1) and the live state is the session's.
    # +4 a time count, +8 the drive mode id, +0xb [context+0x364], +0xc [context+0x368], +0xd a core state number, +0xe [context+0x2a4].
    # In the ten dumps read so far (modding/A7S3_PORT.md section 28): stills live view 0x5020 reads 2 / 7 / 8; a 4K mode sampled in
    # standby 2 / 7 / 1; sampled after a recording had started 1 / 9 / 1 (once 2 / 9 / 1). So the state number tells standby from
    # recording, not a right picture from a wrong one.
    rec = mem(0x1401064, 0x10)
    if rec is not None:
        out["core_log_record"] = {"time": struct.unpack_from("<I", rec, 4)[0], "drive_mode": hex(struct.unpack_from("<H", rec, 8)[0]), "context_0x364": rec[0xB],
                                  "context_0x368": rec[0xC], "state": rec[0xD], "context_0x2a4": rec[0xE]}
    return out


# ------------------------------------------------------------ the A7 IV runner, pointed at this camera

def known_answer(session, camera):
    want = (S3 / "DeviceInfo.xml").read_bytes()
    there, data = R.read_known(session, camera, R.KNOWN_PATH)
    if not there or data != want:
        raise c.StopTest("DeviceInfo.xml is not the file of the 5.01 update (%s); nothing else is sent"
                         % ("the camera returned no file" if not there else "%d bytes, SHA-256 %s" % (len(data), c.sha256(data)[:16])))
    session.say("Known-answer read: DeviceInfo.xml equals the 5.01 file (the A7 IV has the same file: the helper itself checks which camera this is)")


def run_helper(data):
    """What loading the uploaded bytes gives on a model A7S III: the real AArch64 code in Unicorn if it is installed, else a canned text."""
    if WHICH in WRITE_STEPS:                        # the write libraries are emulated by helper_s3/emu_s3_write.py; here only the session flow is simulated
        build = R.DESIGN_BUILD.get(STEP_DESIGN.get(WHICH, ""))
        text = "readcheck 1 level %s\n%seuid 0\n== level %s\nDONE: every site holds the target bytes (canned)\n== done, bytes written before this line: 0\n" % (
            STEP_LEVEL_NUM.get(WHICH, WHICH[1:]), "build %s\n" % build if build else "", STEP_LEVEL_NUM.get(WHICH, WHICH[1:]))
        return text.encode(), "canned"
    try:
        import emu_s3
    except Exception:
        text = "s3read s3read_v9 %s for ILCE-7SM3 5.01; read-only\n== file /proc/version\nLinux (simulated)\n\n== end 18 bytes\n== summary\nVERDICT NOT READY (simulated transport only)\n== done\n" % WHICH
        return text.encode(), "canned"
    r, text = emu_s3.run(bytes(data))
    if r.bad:
        raise AssertionError("the emulated helper stopped: %s" % r.bad)
    return text.encode(), "emulated"


def make_sim(lib, files=None, fault=None):
    sim = _make_sim(lib, files, fault)
    if "/usr/share/pmbp/DeviceInfo.xml" not in (files or {}):
        sim.fs["/usr/share/pmbp/DeviceInfo.xml"] = (S3 / "DeviceInfo.xml").read_bytes()
    return sim


def use(which):
    """Point the runner's module state at one of this camera's two libraries."""
    global WHICH
    WHICH = which
    name, sha = PINS[which]
    if not (S3 / name).is_file():
        raise SystemExit("%s is not in this kit%s. Nothing was sent." % (name, " (the write steps are not published yet)" if which in WRITE_STEPS else ""))
    R.LEVEL, R.DESIGN, R.LIB, R.LIB_SHA256 = LEVELS[which], "og4k_data_v1", S3 / name, sha
    R.check_result, R.known_answer, R.run_helper, R.make_sim = check_result, known_answer, run_helper, make_sim
    c.EXPECTED_FIRMWARE = FIRMWARE
    return R.library()


_make_sim = R.make_sim


def selftest(lib):
    done = []

    def check(cond, what):
        if not cond:
            raise AssertionError("self-test failed: " + what)
        done.append(what)

    W, D = "SET_FILE2", "FILE_DELETE2"
    s, sim, stopped = R.simulate(lib, R.body_run)
    r = s.results.get("ct6", {})
    check(not stopped and not sim.unexpected and R.sent(s).count(W) == 1 and R.sent(s).count(D) == 1, "normal run: one write, one delete, nothing off the list")
    check(R.sent(s).index(D) < len(R.sent(s)) - 2 and R.sent(s)[-1] == "GET_FILE2", "normal run: the delete comes before the result is read")
    check(R.LIB_PATH.decode() not in sim.fs and sim.loads == 1, "normal run: the library was loaded once and is gone afterwards")
    f = r.get("result", {}).get("s3", {})
    if WHICH in WRITE_STEPS:
        check(f.get("ok") and r["result"]["header_ok"], "normal run: the step's result is read as DONE")
    elif sim.how == "canned":
        check(not f.get("ready"), "canned transport result has no measured sites and cannot certify READY")
    else:
        check(f.get("ready") and not f.get("identity_differs"), "normal run: the %s helper reports a stock 5.01 camera as READY" % sim.how)
    if sim.how == "emulated":
        check(len(f["coprocessor_sites"]) == len(expected()["cp_sites"]) and f["avcam_stock"] == 101 and len(f["libmpr_sites"]) == expected()["lm_sites"], "normal run: every coprocessor site, %d libmpr and 101 av-cam sites are reported" % expected()["lm_sites"])
        if WHICH == "dump":
            d = f.get("decoded", {})
            check(d.get("matrix_equals_file") and len(d.get("stored_records", {})) == 40 and d.get("size_table"), "dump: the pages decode (matrix, 40 records, size table)")
            dp = d.get("display", {})
            check(dp.get("ratio_constants_0x1e4f98", {}).get("state") == "16:9, stock" and dp.get("fit_16x9_picture") == {"on_4x3_panel_0x1e4c78": 3, "on_3x2_panel_0x1e4c7c": 3}
                  and all(v == {"row0": [0, 60, 640, 360], "row1": [0, 38, 640, 404], "row2": [0, 60, 640, 360]} for v in dp.get("frame_rectangles_16x9_picture", {"x": 0}).values())
                  and "panel_types" in dp, "dump: the display pages decode (stock ratio 9/16, fit words, the three tables' rows, panel types)")
    s, sim, stopped = R.simulate(lib, R.body_run, files={R.LIB_PATH.decode(): b"someone else's"})
    check(stopped and W not in R.sent(s) and D not in R.sent(s), "a foreign libJit.so on the camera: stops, nothing written, nothing deleted")
    s, sim, stopped = R.simulate(lib, R.body_run, files={"/tmp_wbshd/readcheck_result.txt": b"old"})
    check(stopped and W not in R.sent(s), "a result already on the RAM disk: stops, nothing written")
    s, sim, stopped = R.simulate(lib, R.body_run, files={"/tmp/jbusy": b""})
    check(stopped and W not in R.sent(s), "/tmp/jbusy present: stops, nothing written")
    s, sim, stopped = R.simulate(lib, R.body_run, files={"/usr/share/pmbp/DeviceInfo.xml": b"<other camera/>"})
    check(stopped and len(R.sent(s)) == 2, "another DeviceInfo.xml: stops after the known-answer read")
    s, sim, stopped = R.simulate(lib, R.body_run, fault="load")
    check(stopped and R.sent(s).count(D) == 1 and R.LIB_PATH.decode() not in sim.fs, "a camera that cannot load the library: it is still deleted")
    check(len(R.refusals(lib)) == 15, "the guard refuses the 15 listed packets (changed library, other paths, backup, flash and debug writes ...)")
    s, sim, stopped = R.simulate(lib, R.body_run, fault="nomount")
    names = R.sent(s)
    check(not stopped and not sim.unexpected and names.count("JIRITSU_MOUNT") == 2 and sim.mount_log == ["0000", "0001"] and not sim.mounted
          and names.index("JIRITSU_MOUNT") < names.index(W) and names[-1] == "JIRITSU_MOUNT",
          "unit without /tmp/jiritsu: mounted once after 0x10000004, run completes, unmounted last")
    note = readonly_closing_note(s)
    check("/tmp/jiritsu" in note and "Nothing on the camera was changed." not in note,
          "unit without /tmp/jiritsu: read-only closing note mentions temporary /tmp/jiritsu")
    s, sim, stopped = R.simulate(lib, R.body_run, fault="mountfail")
    check(bool(stopped) and "JIRITSU_MOUNT" in stopped and sim.mount_log == ["0000"] and W not in R.sent(s)
          and R.sent(s) == ["SET_FILE_PATH", "GET_FILE2", "JIRITSU_MOUNT"],
          "unit without /tmp/jiritsu where mount fails: stops with mount status, nothing written, no unmount sent")
    s, sim, stopped = R.simulate(lib, R.body_run, fault="unmountfail")
    note = readonly_closing_note(s)
    check(not stopped and sim.mount_log == ["0000", "0001"] and "0x1000000e" in note and "/tmp/jiritsu may remain" in note,
          "unit without /tmp/jiritsu where unmount fails: read-only closing note warns /tmp/jiritsu may remain")
    s_pre = R.simulate(lib, R.body_run)[0]
    check(R.sent(s_pre).count("JIRITSU_MOUNT") == 0 and readonly_closing_note(s_pre).startswith("Nothing on the camera was changed."),
          "unit with /tmp/jiritsu: no JIRITSU_MOUNT is sent and closing note is unchanged")
    return done


def report(session, facts, which):
    f = facts["s3"]
    if which in WRITE_STEPS:
        lines = ["A7S III 5.01 step %s: %s" % (which, f["what"]), "OUTCOME: %s" % f["outcome"], str(f["outcome_line"])] + ["  " + ln for ln in f["problem_lines"]]
        session.save_bytes("s3_report.txt", ("\n".join(lines) + "\n").encode())
        for ln in lines:
            session.say(ln)
        return
    note = state_4224_note(f)
    lines = ["A7S III 5.01 %s, %s" % (which, time.strftime("%Y-%m-%d %H:%M:%S")), f["header"], f["verdict"]] + ([note] if note else []) + [

             "identity: %d same, %d differ" % (f["identity_same"], f["identity_differs"]),
             "kernel: %s" % f["kernel_version"], "command line: %s" % f["kernel_command_line"]]
    for s in f["coprocessor_sites"]:
        lines.append("  coprocessor %-16s %s len %-4d %s%s" % (s["name"], s["address"], s["length"], s["state"], "" if s["shown"] is None else "  (" + s["shown"] + ")"))
    lines += ["  " + ln for ln in f["libmpr_sites"]] + ["  " + ln for ln in f["avcam_guards"]]
    lines.append("  av-cam.bin sites: %d stock, %d target, %d other" % (f["avcam_stock"], f["avcam_target"], f["avcam_other"]))
    lines += ["problem lines:"] + ["  " + ln for ln in f["problem_lines"]] if f["problem_lines"] else ["no problem lines"]
    d = f.get("decoded")
    if d:
        sr = d.get("sensor_registers")
        if sr:
            lines.append("sensor register shadow: closest matrix column %d (%d of %d rows equal; modes %s); window rows 6/7/24/42 hold %s"
                         % (sr["closest_column"], sr["rows_equal_per_column"][sr["closest_column"]], sr["rows"], ", ".join(sr["modes_using_it"]), sr["window_rows_6_7_24_42"]))
        lines.append("register matrix equals the file: %s" % d.get("matrix_equals_file"))
        zero = [m for m, v in d.get("stored_records", {}).items() if v["all_zero"]]
        same = [m for m, v in d.get("stored_records", {}).items() if not v["bytes_differing_from_emulation"]]
        lines.append("stored drive-parameter records: %d read, %d equal to the emulated ones, %d all zero" % (len(d.get("stored_records", {})), len(same), len(zero)))
        v = d.get("stored_records", {}).get("0x8c0")
        if v:
            lines.append("  mode 0x8c0: %d bytes differ from the emulation at %s" % (v["bytes_differing_from_emulation"], ", ".join(v["offsets"])))
        if d.get("size_table"):
            lines.append("movie size table: " + "; ".join("%dx%d id %#x" % tuple(r) for r in d["size_table"]))
        ss = d.get("scaler_state")
        if ss:
            lines.append("second scaler state (addresses matched to the A7 IV's; the two 'predicted' ones are not confirmed):")
            b = ss.get("second_scaler_block_0x140043c")
            if b:
                lines.append("  block: words %s -> takes %s x %s from %s" % (b["words"], b["size"][0], b["size"][1], b["start"]))
                if b["words"][:2] == [4240, 2816]:       # the 4224x2816 state's front end (ogh2816_s3_v1)
                    lines.append("    the 4224x2816 state as designed: words %s = 4224 x 2816 from (8, 0), scale 1: %s"
                                 % (FIT_4224, "EQUAL" if b["words"] == FIT_4224 else "NOT equal"))
            if "second_scaler_input_0x1400478" in ss:
                lines.append("  input words: %s" % ss["second_scaler_input_0x1400478"])
            rw = ss.get("resize_work_0x11b5c40")
            if rw:
                lines.append("  resize work: pixel aspect %d/4096, scales %d and %d /4096, zoom %d/65536" % (rw["pixel_aspect_q12"], rw["scale_h_q12"], rw["scale_v_q12"], rw["zoom_q16"]))
            if "division_units_0x1400888" in ss:
                lines.append("  division units: %s" % ss["division_units_0x1400888"])
            for k, v in ss.get("where_sizes_occur", {}).items():
                lines.append("  %s at %s%s" % (k, ", ".join(v[:10]), " ..." if len(v) > 10 else ""))
        cl = d.get("core_log_record")
        if cl:
            lines.append("camera core's last log record before this session: time %d, drive mode %s, values %d / %d / %d (state 7 = standby, 9 = recording, as seen so far)"
                         % (cl["time"], cl["drive_mode"], cl["context_0x364"], cl["state"], cl["context_0x2a4"]))
        dp = d.get("display")
        if dp:
            lines.append("display (what the screen steps change):")
            if "panel_types" in dp:
                t = dp["panel_types"]
                lines.append("  panel types: rear %d (%s), viewfinder %d (%s)" % (t["rear_0x14b9600"], t["rear_aspect"], t["viewfinder_0x14b9730"], t["viewfinder_aspect"]))
            if "ratio_constants_0x1e4f98" in dp:
                r, ft = dp["ratio_constants_0x1e4f98"], dp["fit_16x9_picture"]
                lines.append("  a 16:9 picture: height = %s (%s); fit word on a 4:3 panel %d, on a 3:2 panel %d" % (r["height"], r["state"], ft["on_4x3_panel_0x1e4c78"], ft["on_3x2_panel_0x1e4c7c"]))
            for t, rw in dp.get("frame_rectangles_16x9_picture", {}).items():
                lines.append("  frame table %s: row 0 %s, row 1 %s, row 2 %s" % (t, rw["row0"], rw["row1"], rw["row2"]))
    session.save_bytes("s3_report.txt", ("\n".join(lines) + "\n").encode())
    for ln in lines[:8] + lines[-6:]:
        session.say(ln)


def state_4224_note(f):
    """One line when a check or dump was taken with the 4224x2816 state applied. This helper knows the 3840x2560 state's bytes only, so its
    verdict then reads NOT READY; the output-size word is the one place where it shows the other state's value."""
    oz = next((s for s in f.get("coprocessor_sites", []) if s["name"] == "outsize"), None)
    if not oz or oz.get("shown") != struct.pack("<HH", 4224, 2816).hex():
        return None
    return ("NOTE: the output size word holds 4224 x 2816: the 4224x2816 state is applied. This helper compares with the 3840x2560 state, so NOT READY is "
            "what it says here; each step of the apply checked its own bytes.")


def last_saved_sha():
    """The SHA-256 of the result the newest saved session of this kit fetched, or None."""
    root = c.PRIVATE_ROOT
    if not root.is_dir():
        return None
    for folder in sorted((p for p in root.iterdir() if p.is_dir() and p.name.startswith("CT6_")), reverse=True):
        try:
            return json.loads((folder / "manifest.json").read_text(encoding="utf8"))["results"]["ct6"]["result"]["sha256"]
        except (OSError, KeyError, TypeError, ValueError):
            continue
    return None


def readonly_closing_note(session):
    """Summary line printed after a read-only run (check / dump)."""
    tail = "Unplug and replug the USB cable before another run; a cold boot (battery out) clears the result file."
    jm = session.results.get("jiritsu_mount")
    if not jm:
        return "Nothing on the camera was changed. " + tail
    status = jm.get("status")
    if status != R.ST_OK:
        return ("JIRITSU_MOUNT (mount) did not succeed: status %s; no camera settings, firmware, or memory "
                "were modified. Unplug and replug the USB cable before another run." % R.text(status))
    if jm.get("unmount_status") == R.ST_OK and not jm.get("unmount_error"):
        return ("/tmp/jiritsu was temporarily created and removed to mount the service partition; "
                "no camera settings, firmware, or memory were modified. " + tail)
    if jm.get("unmount_error"):
        return ("No camera settings, firmware, or memory were modified, but JIRITSU_MOUNT (unmount) "
                "failed (%s); /tmp/jiritsu may remain on the camera. " % jm["unmount_error"] + tail)
    if "unmount_status" in jm:
        return ("No camera settings, firmware, or memory were modified, but JIRITSU_MOUNT (unmount) "
                "returned %s; /tmp/jiritsu may remain on the camera. " % R.text(jm.get("unmount_status")) + tail)
    return ("No camera settings, firmware, or memory were modified, but JIRITSU_MOUNT (unmount) "
            "did not run; /tmp/jiritsu may remain on the camera. " + tail)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("which", choices=sorted(PINS))
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--go", action="store_true")
    ap.add_argument("--remove-only", action="store_true")
    ap.add_argument("--clear-result", metavar="SHA256", help="first delete the result file of an earlier run from the RAM disk, only if its SHA-256 is this")
    ap.add_argument("--firmware-shown")
    ap.add_argument("--writes-memory", action="store_true", help="needed for a write step (L5, L6, L16, L17, L19, L20, N19, S16, S17, C19, C20, the 4224x2816 state's H, D, K, J, R steps, G37 / G38, and M16 / M17): it changes the running camera's memory")
    a = ap.parse_args()
    if a.which in WRITE_STEPS and a.go and not (a.dry_run or a.selftest) and not a.writes_memory:
        raise SystemExit("%s is a write step: %s. It needs --writes-memory as well. Use s3_apply.py. Nothing was sent." % (a.which, WRITE_STEPS[a.which][2]))
    lib = use(a.which)
    if a.dry_run or a.selftest:
        if a.selftest:                              # --dry-run and --selftest win over --go (the launchers always pass --go): nothing is sent
            for line in selftest(lib):
                print("PASS  " + line)
            print("all checks passed; nothing was sent to any device")
        else:
            print("\n".join(R.dry_run_lines(lib)))
        return
    if not a.go or a.firmware_shown != FIRMWARE:
        raise SystemExit("A live run needs --go and --firmware-shown %s (the version the camera's menu shows). Nothing was sent." % FIRMWARE)
    R.refusals(lib)
    selftest(lib)                                   # the flow must pass on the simulated camera on the day, before the real one
    import ct1_stage2_service as service
    # A result left on the RAM disk by the run before stops a new run (seen on the first A7S III session). Without --clear-result the newest
    # result saved on this PC is named: the runner deletes the camera's file only if its SHA-256 is that one, i.e. only a result already here.
    R.CLEAR_SHA = a.clear_result or last_saved_sha()
    body = R.body_remove_only if a.remove_only else R.body_run
    with c.Session("remove_only" if a.remove_only else "s3_%s" % a.which, test="CT6") as session:
        session.results.update(firmware_shown_on_camera=a.firmware_shown, model=MODEL, which=a.which, library_sha256=PINS[a.which][1],
                               pc={"platform": platform.platform(), "python": sys.version.split()[0]})
        inner = service.connect(session)
        try:
            R.service_session(session, inner, lambda cam: body(session, cam, lib), lib)
            facts = session.results.get("ct6", {}).get("result")
            if facts and not a.remove_only:
                pages = facts.pop("_pages", {})
                for addr, (name, blob) in sorted(pages.items()):
                    session.save_bytes("cp_%s_%08x.bin" % (name, addr), blob)
                report(session, facts, a.which)
        finally:
            time.sleep(3)
            c.print_pnp(session, "after the stop request")
            out = session.results.get("ct6", {})
            print("Library sent: %s. On the camera now: %s." % (
                "yes" if out.get("library_sent") else "no",
                {False: "no (confirmed)", True: "YES", None: "not sent" if not out.get("library_sent") and not a.remove_only else "UNKNOWN"}[out.get("library_on_camera_after")]))
            if a.which in WRITE_STEPS:
                print("This was a WRITE step. A cold boot (battery out for 10 seconds) undoes everything written. Keep the camera on between steps; a warm power switch can leave the encoder side applied (pull the battery for 10 seconds to return fully to stock).")
            else:
                print(readonly_closing_note(session))


if __name__ == "__main__":
    main()
