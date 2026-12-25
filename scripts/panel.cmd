@echo off
rem Double-click: opens the control window of the bot (cocbot panel).
setlocal
title Cocbot
cd /d "%~dp0.."
set "PY=%CD%\.venv\Scripts\python.exe"
if not exist "%PY%" (
    echo The Python environment is missing: "%PY%"
    echo Set it up first, see "Setup" in README.md.
    pause
    exit /b 1
)
"%PY%" -m cocbot panel %*
if errorlevel 1 pause
