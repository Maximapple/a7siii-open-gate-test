@echo off
rem A7S III (firmware 5.01): Put back One-Button Dual Base ISO Toggle (q38).
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Python environment missing: run setup.cmd first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -I -B "tools\camera_tests\CT6_memory_read_check\s3_apply.py" dualbaseiso-putback %*
echo.
pause
