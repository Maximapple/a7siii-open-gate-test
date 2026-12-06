@echo off
rem A7S III (firmware 5.01): read-only check for De-Squeeze Display menu (dsqmenu_s3_v1).
rem OFFLINE-EMULATED ONLY — NOT YET RUN ON PHYSICAL HARDWARE.
rem READ-ONLY (zero memory, flash, NVRAM, or Backup writes): checks M36 sites, guards, pointers, RB-trees, and block.
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Python environment missing: run setup.cmd first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -I -B "tools\camera_tests\CT6_memory_read_check\s3_apply.py" dsqmenu-check %*
echo.
pause
