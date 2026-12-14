@echo off
rem SPDX-License-Identifier: GPL-3.0-only. Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
set "VERSION=1.0"
title A7S III setup - kit %VERSION%
rem Creates windows\.venv with the two packages the launchers need (pyusb, pycryptodomex). Needs Python 3.10 or later (py launcher).
cd /d "%~dp0"
echo ==== A7S III setup, kit %VERSION% ====
echo A7S III open gate test kit %VERSION% (build 0a87f0ef7f662a9f6288584e93f0d6e8) - Copyright (C) 2026 Arcane Lantern, https://github.com/ArcaneLantern
echo GPL-3.0-only with additional terms (see NOTICE). No warranty: patching a camera is at your own risk.
py -3 -m venv .venv || (echo Python 3 not found: install it from python.org, with the py launcher. & pause & exit /b 1)
".venv\Scripts\python.exe" -m pip install --upgrade pip
".venv\Scripts\python.exe" -m pip install -r requirements.txt
rem The desktop window (open_gate_window.cmd) needs tkinter; the .cmd launchers do not. python.org's installer has it as an option.
".venv\Scripts\python.exe" -c "import tkinter" 2>nul || (
  echo.
  echo Note: this Python has no tkinter, so the desktop window ^(open_gate_window.cmd^) cannot start. The .cmd launchers work without it.
  echo For the window: run the python.org installer again, choose Modify, tick "tcl/tk and IDLE", then start the window.
)
echo.
echo Done. Also needed once: the libusb-win32 driver for the camera (Zadig), see README.md.
echo (A7S III setup, kit %VERSION%, finished)
pause
