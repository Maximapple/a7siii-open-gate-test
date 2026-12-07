@echo off
REM A7S III (5.01): Apply (n36 check + n37) for nrmenu_s3_v1 (Video NR native menu + Custom Key + 2560p playback classifier).
REM OFFLINE-EMULATED ONLY — NOT YET RUN ON PHYSICAL HARDWARE.
cd /d "%~dp0"
set "OK="
python -m pip --version >nul 2>&1 && (python "%~dp0tools\camera_tests\CT6_memory_read_check\s3_apply.py" nrmenu %* && set OK=1)
if not defined OK py -3 -m pip --version >nul 2>&1 && (py -3 "%~dp0tools\camera_tests\CT6_memory_read_check\s3_apply.py" nrmenu %* && set OK=1)
if not defined OK (
    echo Running setup first...
    call "%~dp0setup.cmd"
)
pause
