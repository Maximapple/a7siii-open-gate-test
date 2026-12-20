@echo off
rem A7S III (firmware 5.01): unlock Cine EI / Cine EI Quick, Base ISO (800 / 12800), and Exposure Index (cineei2 + ceiiso + bkclamp3).
rem OFFLINE-EMULATED ONLY -- NOT YET RUN ON PHYSICAL HARDWARE. 100% volatile RAM-only (zero flash/NVRAM/Backup writes).
rem Runs read-only checks (o40, t40, i36) first, then applies o41, t41, i37. Apply in Stills with Log Shooting = Off.
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Python environment missing: run setup.cmd first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -I -B "tools\camera_tests\CT6_memory_read_check\s3_apply.py" cineei %*
echo.
pause
