@echo off
rem A7S III (firmware 5.01): put back camid_s3_v1 (W20). Switch File Name Format back to Standard on camera first.
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Python environment missing: run setup.cmd first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -I -B "tools\camera_tests\CT6_memory_read_check\s3_apply.py" camid-putback %*
echo.
pause
