@echo off
rem A7S III (firmware 5.01): put back HDMI 3:2 Cinema OSD (hdmi32_pro_s3_v1). Restores hooks/sites and zeroes the cave (m48).
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Python environment missing: run setup.cmd first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -I -B "tools\camera_tests\CT6_memory_read_check\s3_apply.py" hdmi32-pro-putback %*
echo.
pause
