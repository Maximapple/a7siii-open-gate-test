@echo off
rem A7S III (firmware 5.01): apply HFR 50p/60p/120p 16:9 auto-fallback (hfr_fallback_s3_v3). OFFLINE-EMULATED ONLY — NOT YET RUN ON PHYSICAL HARDWARE.
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Python environment missing: run setup.cmd first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -I -B "tools\camera_tests\CT6_memory_read_check\s3_apply.py" hfr-fallback %*
echo.
pause
