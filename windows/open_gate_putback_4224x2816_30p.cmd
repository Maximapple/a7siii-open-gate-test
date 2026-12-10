@echo off
rem A7S III (firmware 5.01): OFFLINE-EMULATED ONLY — not yet tested on physical A7S III hardware.
rem Put back 4224x2816 24p+30p open gate and screen steps (TW20, K17, TW6, N17, C20, S17). Pass --rate300 or --no-meta if applied with them.
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Python environment missing: run setup.cmd first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -I -B "tools\camera_tests\CT6_memory_read_check\s3_apply.py" putback4224-30 %*
echo.
pause
