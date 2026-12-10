@echo off
rem A7S III (firmware 5.01): OFFLINE-EMULATED ONLY — not yet tested on physical A7S III hardware.
rem Apply 4224x2816 open gate at 24p (23.98p) and 30p (29.97p), including SteadyShot Active modes (0x8c0, 0x28c0, 0x820, 0x2820) (N16, TW5, K16, TW19, S16, C19).
rem WRITES into the camera's memory (not firmware, not settings). A cold boot (battery out for 10 seconds) returns it to stock.
rem Record only at 23.98p/25p/29.97p in XAVC S 4K or XAVC HS 4K (pass --rate300 for 300 Mbps). Do NOT record at 50p/60p/120p.
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Python environment missing: run setup.cmd first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -I -B "tools\camera_tests\CT6_memory_read_check\s3_apply.py" apply4224-30 %*
echo.
pause
