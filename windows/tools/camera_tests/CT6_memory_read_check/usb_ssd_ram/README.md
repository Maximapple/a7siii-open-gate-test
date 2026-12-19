# RAM-Only USB-C 3.0 SSD Slot-2 Redirection (`ILCE-7SM3 5.01`)

> **Status: OFFLINE-EMULATED ONLY — not yet tested on physical hardware.**

Clean, hardened, **100% RAM-only** port of USB-C 3.0 SuperSpeed Host + Slot-2 (`0x1010 -> /nondev/rm2`) redirection to `/dev/sda` for Sony **ILCE-7SM3 (Ver. 5.01)**, audited from `SonyHax/fx3-open-gate-research/usb-ssd-standalone/`.

## Safety Hardening vs Upstream
- **Zero `/dev/mem` RW mapping** and **zero `/proc/udm/*` writes**. Logs go to `/tmp_wbshd/usb_ssd_ram.log` (re-run over USB to fetch and clear).
- **Stock-only `ensure_stock_usb_kmods()`**: loads only the 7 allowlisted Sony `/usr/kmod/*.ko` modules if absent from `/proc/modules` (`lstat` regular-file + `<= 4 MB` check).
- **Strict old-value guards & ordering:** validates unique Slot-2 `devinfo` match (refuses Slot-1 collision), verifies `old_fn == mcmn_drv_rm_open` (or already `mcmn_drv_scsi_open`), preflights all 5 `mcmn_drv_scsi_open` words before any write, and reads back all 5 before flipping `devinfo[i].open`.
- **Exclusive `flock()` lockfile** in RAM (no substring `SIGKILL`).
- **Tally IPC disabled** on A7S III (queue ID not independently verified on `5.01`).
- **`O_RDONLY` `/dev/sda` detection** (daemon performs zero writes to `/dev/sda`).
- **Hardened `ptrace` remote `ioctl` cleanup** (aligned `svc #0`, bounds-checked stack scratch, unconditional restore & detach).

## Limitations & Recovery
- **100% RAM-only:** zero flash writes (`/usr`, `/etc`, `/var`, `/setting`, `Backup.bin` untouched). Pulling the battery reverts everything to factory stock.
- **No suspend/hibernation re-arm:** power-switch suspend/resume may drop USB host mode.

## Build & Offline Verification
```bash
python build_usb_ssd_ram.py
python run_usb_ssd_ram.py --selftest
python -m pytest test_usb_ssd_ram.py -v
```
