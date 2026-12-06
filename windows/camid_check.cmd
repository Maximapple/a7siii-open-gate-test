@echo off
rem A7S III (firmware 5.01): read-only check for camid_s3_v1 (W18). OFFLINE-EMULATED ONLY (NOT YET RUN ON PHYSICAL HARDWARE).
rem Reads av-cam.bin guards, appFw.so support array / .rodata / .data.rel.ro sites, and 0x7f83a3e .bss inhibit byte. Writes nothing.
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Python environment missing: run setup.cmd first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -I -B "tools\camera_tests\CT6_memory_read_check\s3_apply.py" camid-check %*
echo.
pause
