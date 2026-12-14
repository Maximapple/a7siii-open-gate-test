@echo off
title A7S III Aspect Markers Put Back
rem Sony A7S III (firmware 5.01): put Aspect Markers (AS38) and Backup_write clamp (AB38) back to stock.
rem OFFLINE-EMULATED ONLY - not yet tested on physical hardware.
cd /d "%~dp0"
echo ==== A7S III Aspect Markers Put Back (RAM-only) ====
echo OFFLINE-EMULATED ONLY - not yet tested on physical hardware.
if not exist ".venv\Scripts\python.exe" (
  echo Python environment missing: run setup.cmd first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -I -B "tools\camera_tests\CT6_memory_read_check\s3_apply.py" aspect-markers-putback %*
echo.
pause
