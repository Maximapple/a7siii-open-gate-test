@echo off
rem A7S III (firmware 5.01): read-only coprocessor RAM probe (h15) for hfr_fallback_s3_v3. Zero writes.
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Python environment missing: run setup.cmd first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -I -B "tools\camera_tests\CT6_memory_read_check\s3_apply.py" hfr-probe %*
echo.
pause
