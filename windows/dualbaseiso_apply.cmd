@echo off
rem A7S III (firmware 5.01): One-Button Dual Base ISO Toggle (dualbaseiso_s3_v1, q36/q37).
rem OFFLINE-EMULATED ONLY -- not yet tested on physical hardware.
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Python environment missing: run setup.cmd first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -I -B "tools\camera_tests\CT6_memory_read_check\s3_apply.py" dualbaseiso %*
echo.
pause
