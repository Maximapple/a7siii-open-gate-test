@echo off
REM A7S III (5.01): READ-ONLY check (n36) for nrmenu_s3_v1 (Video NR menu + Custom Key + 2560p playback classifier). Zero writes.
cd /d "%~dp0"
set "OK="
python -m pip --version >nul 2>&1 && (python "%~dp0tools\camera_tests\CT6_memory_read_check\s3_apply.py" nrmenu-check %* && set OK=1)
if not defined OK py -3 -m pip --version >nul 2>&1 && (py -3 "%~dp0tools\camera_tests\CT6_memory_read_check\s3_apply.py" nrmenu-check %* && set OK=1)
if not defined OK (
    echo Running setup first...
    call "%~dp0setup.cmd"
)
pause
