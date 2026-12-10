@echo off
rem A7S III (firmware 5.01): OFFLINE-EMULATED ONLY — not yet tested on physical A7S III hardware.
rem Put back 3840x2560 24p+30p open gate and screen steps (TO20, L17, TO6, C20, S17). Pass --si or --no-meta if applied with them.
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Python environment missing: run setup.cmd first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -I -B "tools\camera_tests\CT6_memory_read_check\s3_apply.py" putback30 %*
echo.
pause
