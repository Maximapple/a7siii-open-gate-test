# Complete Cine EI Suite (`cineei2` + `ceiiso` + `bkclamp3`) for A7S III / ILCE-7SM3 (5.01)

**OFFLINE-EMULATED ONLY — NOT YET RUN ON PHYSICAL HARDWARE.**

RAM-only Cine EI suite unlocking Sony's built-in **Cine EI**, **Cine EI Quick**, **Base ISO (800 / 12800)**, and **Exposure Index (200..51200)** on the Sony A7S III (ILCE-7SM3, firmware 5.01), ported from ZV-E1 `pr50`. All writes are volatile RAM-only (zero flash, NVRAM, or Backup partition writes; a 10-second cold boot battery pull returns everything to stock).

## Components (Applied Together by `s3_apply.py cineei`)

1. **`cineei2_s3_v1` (`o40` check / `o41` apply / `o42` put back)** — `contrib/a7siii/cineei/cineei2/`:
   - Code cave (`0x016b0010..0x016b0040`, dead `.rela.dyn` ABS64 zero-addend records): non-mutating 48-byte BK4 clamp island + 2 `bl` hook sites at `0x26c90b0` and `0x26c90ec` (`0x26c907c` calling `0x3692410`), clamping saved Log Shooting `>= 2` to `1` while keeping live RAM (`0x7f834b0`, `0x7f834c0`) at `2`/`3`.
   - 6 predicate slots (`0x59e`, `0x664..0x668` in `PRED_TABLE 0x556f038`) -> `ALWAYS_YES 0x2902988`.
   - 60 menu UI visibility bytes (`col 13 OT_UUD` matched against `col 17` dual-base `800 / 12800`).
   - 76 inhibit counters (`COUNTERS 0x7f26ed8 + 4*id`, max ID `24057`), 7 cell spans (`113` bytes), and 256-byte undo journal at `0x08ea1000`.
   - Unlike ZV-E1 2.02, A7S III 5.01 natively supports `Log Shooting == 2/3` (`0x34873c8 -> 0x34fd310 -> 0x3522314`) without an `ISO 6..21` clamp rejection, so `step8_seq` hooks are not required.
2. **`ceiiso_s3_v1` (`t40` check / `t41` apply / `t42` put back)** — `contrib/a7siii/cineei/ceiiso/`:
   - Single atomic 8-byte pointer write in `appFw.so` `.data` (`0x5ac2cd8 := *(0x5ac2c80)` read live = `lo + 0x5172aa8`, `OT_UUD := ALCIN_UUD`) under rule `0x5116328` (`0x5ac2c70`), so selecting Cine EI forces ISO to Base ISO (`800` / `12800`) and returning to Off restores the prior ISO.
3. **`bkclamp3_s3_v1` (`i36` check / `i37` apply / `i38` put back)** — `contrib/a7siii/cineei/bkclamp3/`:
   - Code cave (`0x016b1000..0x016b1090`, dead `.rela.dyn` ABS64 zero-addend records): hooks `Backup_write` PLT stub `0x16d9100`, clamping `BKID_APP_SETTING_LOG_SHOOTING` (`0x02cf1020` / `0x02cf1021`) payloads with low byte `2` / `3` to `1` for the two known callers (`0x301ee7c` worker and `0x35b5d54` thread) in private unused `.bss` slots (`0x08ea2000..0x08ea2010`), leaving original buffers and live Cine EI RAM untouched.

## Usage

All three read-only checks (`o40`, `t40`, `i36`) run **first** before any byte is written:

```bash
python windows/tools/camera_tests/CT6_memory_read_check/s3_apply.py cineei-check
python windows/tools/camera_tests/CT6_memory_read_check/s3_apply.py cineei
python windows/tools/camera_tests/CT6_memory_read_check/s3_apply.py cineei-putback
```

Or use `macos/cineei_{check,apply,putback}.command` (macOS) or `windows/cineei_{check,apply,putback}.cmd` (Windows), or pass `--cineei` to `s3_apply.py apply` / `putback` to combine with open gate.

- Apply in **Stills** mode with **Log Shooting = Off**.
- Do **not** run **Setting Reset / Initialize** while applied (put back or cold boot first).
- Before running `cineei-putback`, switch **Log Shooting -> Off** (or cold boot with a 10-second battery pull).

## Verification Status

### Offline Unicorn Emulation (PASSED)
- Full AArch64 Unicorn ELF emulation across `o40..o42`, `t40..t42`, and `i36..i38` (check, apply, idempotency, putback, guard/site refusals, fault-injected rollback, and island execution on `bk4` + `bkclamp3`).

### Hardware Status
- **OFFLINE-EMULATED ONLY — NOT YET RUN ON PHYSICAL HARDWARE.**
