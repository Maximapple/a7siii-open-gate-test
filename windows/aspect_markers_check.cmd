@echo off
title A7S III Aspect Markers Check (read-only)
rem Sony A7S III (firmware 5.01): read-only check for Backup_write clamp (AB36) and 16-ratio Aspect Markers (AS36).
rem Variable Shutter (HIGH_RES_SS) is already 100%% enabled in stock A7S III 5.01 firmware.
rem OFFLINE-EMULATED ONLY - not yet tested on physical hardware.
cd /d "%~dp0"
echo ==== A7S III Aspect Markers Check (read-only, zero writes) ====
echo OFFLINE-EMULATED ONLY - not yet tested on physical hardware.
if not exist ".venv\Scripts\python.exe" (
  echo Python environment missing: run setup.cmd first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -I -B "tools\camera_tests\CT6_memory_read_check\s3_apply.py" aspect-markers-check %*
echo.
pause
