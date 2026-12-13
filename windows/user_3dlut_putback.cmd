@echo off
rem A7S III (firmware 5.01): Put back Native 17^3 User 3D-LUT (UA38+LC38).
rem OFFLINE-EMULATED ONLY — not yet tested on physical hardware.
cd /d "%~dp0"
echo ==== A7S III Put Back Native 17^3 User 3D-LUT (OFFLINE-EMULATED ONLY) ====
if not exist ".venv\Scripts\python.exe" (
  echo Python environment missing: run setup.cmd first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -I -B "tools\camera_tests\CT6_memory_read_check\s3_apply.py" --user-3dlut-putback %*
pause
