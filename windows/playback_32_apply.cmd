@echo off
rem A7S III (firmware 5.01): apply in-camera 3:2 playback fix for 3840x2560 10-bit clips (a29, avdec32_s3_v2; offline-emulated only, NOT yet run on a physical A7S III).
rem WRITES into the camera's memory (not firmware, not settings). A cold boot (battery out for 10 seconds) returns it to stock.
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Python environment missing: run setup.cmd first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -I -B "tools\camera_tests\CT6_memory_read_check\s3_apply.py" playback %*
echo.
pause
