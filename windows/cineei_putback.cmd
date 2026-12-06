@echo off
rem A7S III (firmware 5.01): put Cine EI suite (i38, t42, o42) back to stock.
rem OFFLINE-EMULATED ONLY -- NOT YET RUN ON PHYSICAL HARDWARE. Switch Log Shooting to Off first or cold boot (10s battery pull).
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Python environment missing: run setup.cmd first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -I -B "tools\camera_tests\CT6_memory_read_check\s3_apply.py" cineei-putback %*
echo.
pause
