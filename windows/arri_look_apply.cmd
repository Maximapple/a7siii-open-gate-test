@echo off
set "VERSION=1.0"
title A7S III ARRI LogC4 + AWG4 apply - kit %VERSION%
rem A7S III (firmware 5.01): ARRI LogC4 + AWG4 (LC16 + AW16). OFFLINE-EMULATED ONLY -- not yet tested on physical hardware.
cd /d "%~dp0"
echo ==== A7S III ARRI LogC4 + AWG4 apply, kit %VERSION% ====
echo A7S III open gate test kit %VERSION% (build 0a87f0ef7f662a9f6288584e93f0d6e8) - Copyright (C) 2026 Arcane Lantern, https://github.com/ArcaneLantern
echo GPL-3.0-only with additional terms (see NOTICE). No warranty: patching a camera is at your own risk.
if not exist ".venv\Scripts\python.exe" (
  echo Python environment missing: run setup.cmd first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -I -B "tools\camera_tests\CT6_memory_read_check\s3_apply.py" arri-look %*
echo.
echo (A7S III ARRI LogC4 + AWG4 apply, kit %VERSION%, finished)
pause
