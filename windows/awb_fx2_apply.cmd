@echo off
rem SPDX-License-Identifier: GPL-3.0-only. Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
set "VERSION=1.0"
title A7S III FX2 AWB Priority apply - kit %VERSION%
rem A7S III (firmware 5.01): FX2-style AWB Priority tuning (awb_fx2_s3_v1, O15 check + O16 apply). OFFLINE-EMULATED ONLY (NOT yet run on a physical A7S III).
rem WRITES into the camera's memory (not firmware, not settings). Tunes cpapp-b.bin AWB White (+88) and Ambience (-1); Standard untouched.
cd /d "%~dp0"
echo ==== A7S III FX2 AWB Priority apply, kit %VERSION% ====
echo A7S III open gate test kit %VERSION% (build 0a87f0ef7f662a9f6288584e93f0d6e8) - Copyright (C) 2026 Arcane Lantern, https://github.com/ArcaneLantern
echo GPL-3.0-only with additional terms (see NOTICE). No warranty: patching a camera is at your own risk.
if not exist ".venv\Scripts\python.exe" (
  echo Python environment missing: run setup.cmd first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -I -B "tools\camera_tests\CT6_memory_read_check\s3_apply.py" awb-fx2 %*
echo.
echo (A7S III FX2 AWB Priority apply, kit %VERSION%, finished)
pause
