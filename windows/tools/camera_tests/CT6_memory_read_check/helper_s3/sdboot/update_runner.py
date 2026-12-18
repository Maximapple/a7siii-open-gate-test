# SPDX-License-Identifier: GPL-3.0-only
# Based on Arcane Lantern's FX30 sdboot (https://github.com/ArcaneLantern).
"""Write this build's loader steps into ../../s3_run.py (between the two marker lines), from s3boot_pins.json."""
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
RUN = HERE.parents[1] / "s3_run.py"
BEGIN, END = "# --- loader steps: begin (helper_s3/sdboot/update_runner.py writes this block)", "# --- loader steps: end"
pins = json.loads((HERE / "s3boot_pins.json").read_text(encoding="utf8"))
steps = {k: v for k, v in pins["steps"].items() if k.startswith("SD")}

lines = [
    BEGIN,
    '# The start-up loader, build %s ("sdboot": helper_s3/sdboot/, OFFLINE-EMULATED ONLY — NEVER installed on physical hardware).' % pins["build"],
    "# SD1..SD%d stage its files to RAM (/tmp_wbshd/s3boot), SD50..SD57/SD60 choose a RAM-run plan, SD30 runs from RAM, SD42 reads status;" % len(pins["stage_order"]),
    "# SD40 installs on flash (/etc/s3boot and /etc/ld.so.preload), SD41 uninstalls, SD58/SD59 toggle /etc/s3boot/off.",
    "# Any step in LOADER_FLASH can write flash and requires --writes-flash besides --writes-memory.",
    "LOADER_STEPS = {",
]
for k, v in steps.items():
    lines.append('    "%s": ("sdboot/%s", "%s", %s),' % (k, v["file"], v["sha256"], json.dumps(v["what"])))
lines += [
    "}",
    "LOADER_STAGE = (%s)" % ", ".join('"%s"' % s for s in pins["stage_order"]),
    "LOADER_PLANS = {%s}" % ", ".join(
        '"%s": "%s"' % (p, k)
        for k, v in steps.items()
        for p in pins["plans"]
        if v["what"].startswith("RAM only: choose the helper's plan for SD30: %s " % p)
    ),
    'LOADER_FLASH = ("SD40", "SD41", "SD58", "SD59")',
    'LOADER_BUILD = "%s"' % pins["build"],
    END,
]

text = RUN.read_bytes().decode("utf8")
nl = "\r\n" if "\r\n" in text else "\n"
block = nl.join(lines)
if BEGIN in text:
    a, b = text.index(BEGIN), text.index(END) + len(END)
    text = text[:a] + block + text[b:]
else:
    anchor = "PINS.update({k: v[:2] for k, v in WRITE_STEPS.items()})"
    assert text.count(anchor) == 1
    text = text.replace(anchor, block + nl + "WRITE_STEPS.update(LOADER_STEPS)" + nl + anchor)
RUN.write_bytes(text.encode("utf8"))
print("s3_run.py: %d loader steps of build %s written" % (len(steps), pins["build"]))
