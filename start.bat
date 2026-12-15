@echo off
cd /d "%~dp0"
chcp 65001 > nul
title TELEGRAM FILE HUB — Production Launcher
echo ========================================================
echo  TELEGRAM FILE HUB 4.6.0 — Ultimate Enterprise Launcher
echo ========================================================

if not exist .env (
    echo [WARNING] .env file not found! Checking .env.example...
    if exist .env.example (
        copy .env.example .env
        echo [INFO] Created .env from .env.example. Please configure your TELEGRAM_BOT_TOKEN and OWNER_ID.
    )
)

if exist venv\Scripts\python.exe (
    set PYTHON_EXE=venv\Scripts\python.exe
) else (
    set PYTHON_EXE=python
)

echo [INFO] Running with Python: %PYTHON_EXE%
%PYTHON_EXE% main.py


if %ERRORLEVEL% NEQ 0 (
    echo [ERROR] Application exited with code %ERRORLEVEL%.
    pause
)
