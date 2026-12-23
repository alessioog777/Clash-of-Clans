@echo off
rem Double-click: opens the control terminal of the bot (cocbot panel).
setlocal
title Cocbot
cd /d "%~dp0.."
set "PY=%CD%\.venv\Scripts\python.exe"
if not exist "%PY%" (
    echo Die Python-Umgebung fehlt: "%PY%"
    echo Bitte zuerst einrichten, siehe README.md, Abschnitt "Setup".
    pause
    exit /b 1
)
"%PY%" -m cocbot panel %*
if errorlevel 1 pause
