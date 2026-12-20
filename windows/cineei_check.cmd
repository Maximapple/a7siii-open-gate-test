@echo off
rem A7S III (firmware 5.01): READ-ONLY check (o40, t40, i36) for Cine EI suite (cineei2 + ceiiso + bkclamp3).
rem OFFLINE-EMULATED ONLY -- NOT YET RUN ON PHYSICAL HARDWARE. Zero memory writes.
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Python environment missing: run setup.cmd first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -I -B "tools\camera_tests\CT6_memory_read_check\s3_apply.py" cineei-check %*
echo.
pause
