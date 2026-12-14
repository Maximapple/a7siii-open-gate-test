@echo off
title A7S III Aspect Markers Apply
rem Sony A7S III (firmware 5.01): unlock all 8 stock-gated Aspect Marker options (16/16 ratios, AB37 clamp + AS37).
rem Variable Shutter (HIGH_RES_SS) is already 100%% enabled in stock A7S III 5.01 firmware.
rem OFFLINE-EMULATED ONLY - not yet tested on physical hardware.
cd /d "%~dp0"
echo ==== A7S III Aspect Markers Apply (16 ratios, RAM-only) ====
echo OFFLINE-EMULATED ONLY - not yet tested on physical hardware.
if not exist ".venv\Scripts\python.exe" (
  echo Python environment missing: run setup.cmd first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -I -B "tools\camera_tests\CT6_memory_read_check\s3_apply.py" aspect-markers %*
echo.
pause
