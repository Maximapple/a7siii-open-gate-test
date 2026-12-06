@echo off
rem A7S III (firmware 5.01): Camera ID, Reel Number, Camera Position, and Cam ID + Reel# file naming (camid_s3_v1).
rem OFFLINE-EMULATED ONLY (NOT YET RUN ON PHYSICAL HARDWARE). 100% volatile RAM-only (zero flash/NVRAM/Backup writes).
rem Runs W18 check first, then W19 apply (36 sites in appFw.so). Switch File Name Format back to Standard before cold boot or camid_putback.
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Python environment missing: run setup.cmd first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -I -B "tools\camera_tests\CT6_memory_read_check\s3_apply.py" camid %*
echo.
pause
