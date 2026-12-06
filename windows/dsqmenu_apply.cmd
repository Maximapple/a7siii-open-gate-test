@echo off
rem A7S III (firmware 5.01): De-Squeeze Display menu (dsqmenu_s3_v1).
rem OFFLINE-EMULATED ONLY — NOT YET RUN ON PHYSICAL HARDWARE.
rem 100% volatile RAM-only (zero flash, NVRAM, or Backup writes): adds Setup -> Display Option -> De-Squeeze Display
rem (Off, 1.25x, 1.33x, 1.5x, 1.6x, 1.66x, 1.8x, 2.0x, 1.33x Turned), movie & stills, assignable to custom key.
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Python environment missing: run setup.cmd first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -I -B "tools\camera_tests\CT6_memory_read_check\s3_apply.py" dsqmenu %*
echo.
pause
