"""Guard for the Cine EI 2 put back on ILCE-7SM3 (A7S III) 5.01:
reads the SAVED (Backup) Log Shooting value out of a Backup readout file and says whether a put back is allowed.

Why: while Cine EI is selected, without bkclamp3 the saved Log Shooting value can read 03. The safe routine is to switch
Log Shooting to Off in the camera menu (or confirm the readout says 00 or stock 01 via bkclamp3) before put back.
Pure standard library, never talks to a camera, never writes anything. Every doubt means "refuse".

  python backup_guard.py --parse-only FILE
  python backup_guard.py --list PRIVATE_DIR
  python backup_guard.py --private PRIVATE_DIR --before LISTFILE

Exit codes: 0 = saved value is 00, a put back is allowed;  3 = saved value is not 00;
            4 = no usable value;  2 = wrong use.
"""
import argparse
import re
import sys
from pathlib import Path

LOG_SHOOTING_ID = 0x02CF1020
LOG_SHOOTING_NAME = "BKID_APP_SETTING_LOG_SHOOTING"
READOUT_DIR_SUFFIX = "_s3_backup_read"
READOUT_FILE = "backup_read.txt"
_LINE = re.compile(r"^\s*(?:(0x[0-9a-fA-F]{8})\s+)?" + LOG_SHOOTING_NAME + r"(?:\s+(\S.*?))?\s*$")
_ONE_BYTE = re.compile(r"^[0-9a-fA-F]{2}$")

EXIT_OK, EXIT_USAGE, EXIT_NOT_OFF, EXIT_UNKNOWN = 0, 2, 3, 4


def parse_log_shooting(text):
    """Return saved Log Shooting value from a Backup readout as an int, or None if ambiguous/unreadable."""
    if not isinstance(text, str):
        return None
    found = []
    for line in text.splitlines():
        if LOG_SHOOTING_NAME not in line:
            continue
        m = _LINE.match(line)
        if m is None:
            found.append(None)
            continue
        pid, value = m.group(1), m.group(2)
        if pid is not None and int(pid, 16) != LOG_SHOOTING_ID:
            found.append(None)
            continue
        found.append(int(value, 16) if value is not None and _ONE_BYTE.match(value) else None)
    if len(found) != 1:
        return None
    return found[0]


def list_readouts(private):
    """Names of readout session folders in private folder, oldest first."""
    p = Path(private)
    if not p.is_dir():
        return []
    return sorted(d.name for d in p.iterdir() if d.is_dir() and d.name.startswith("CT6_") and d.name.endswith(READOUT_DIR_SUFFIX))


def newest_new_readout(private, before_names):
    """The newest readout folder that did not exist before, or None."""
    new = [n for n in list_readouts(private) if n not in set(before_names)]
    return Path(private) / new[-1] if new else None


def verdict_for_file(path):
    """(exit code, message) for one readout file."""
    try:
        text = Path(path).read_text(encoding="utf-8", errors="strict")
    except (OSError, UnicodeError) as e:
        return EXIT_UNKNOWN, "REFUSED: cannot read %s (%s)." % (path, e.__class__.__name__)
    v = parse_log_shooting(text)
    if v is None:
        return EXIT_UNKNOWN, "REFUSED: the readout has no single, readable Log Shooting value (%s)." % path
    if v != 0:
        return EXIT_NOT_OFF, "REFUSED: the saved Log Shooting value is %02x, not 00. Set Log Shooting to Off in the camera menu, then run this again." % v
    return EXIT_OK, "OK: the saved Log Shooting value is 00."


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--parse-only", metavar="FILE", help="check one backup_read.txt (nothing else is touched)")
    ap.add_argument("--list", metavar="PRIVATE_DIR", help="print the existing s3_backup_read session folder names")
    ap.add_argument("--private", metavar="PRIVATE_DIR", help="the camera_private folder (with --before)")
    ap.add_argument("--before", metavar="LISTFILE", help="the output of --list taken before the readout (with --private)")
    a = ap.parse_args(argv)
    if a.list is not None and a.parse_only is None and a.private is None and a.before is None:
        for n in list_readouts(a.list):
            print(n)
        return EXIT_OK
    if a.parse_only is not None and a.list is None and a.private is None and a.before is None:
        code, msg = verdict_for_file(a.parse_only)
        print(msg)
        return code
    if a.private is not None and a.before is not None and a.parse_only is None and a.list is None:
        try:
            before_names = Path(a.before).read_text(encoding="utf-8", errors="strict").splitlines()
        except (OSError, UnicodeError) as e:
            print("REFUSED: cannot read the before-list %s (%s)." % (a.before, e.__class__.__name__))
            return EXIT_UNKNOWN
        folder = newest_new_readout(a.private, before_names)
        if folder is None:
            print("REFUSED: no new Backup readout was saved in %s." % a.private)
            return EXIT_UNKNOWN
        code, msg = verdict_for_file(folder / READOUT_FILE)
        print(msg)
        return code
    ap.print_usage(sys.stderr)
    return EXIT_USAGE


if __name__ == "__main__":
    raise SystemExit(main())
