#!/usr/bin/env bash
# =====================================================================
# TELEGRAM FILE HUB — Linux Production Start Script
# =====================================================================

set -e

DIR="$( cd "$( dirname "${BASH_SOURCE[0]}" )" >/dev/null 2>&1 && pwd )"
cd "$DIR"

echo "========================================================"
echo " TELEGRAM FILE HUB 4.6.0 — Linux Production Launcher"
echo "========================================================"

if [ ! -f .env ]; then
    echo "[WARNING] .env file not found. Copying .env.example..."
    if [ -f .env.example ]; then
        cp .env.example .env
        echo "[INFO] Created .env. Please update your TELEGRAM_BOT_TOKEN and OWNER_ID."
    fi
fi

if [ -f "venv/bin/python" ]; then
    PYTHON_EXE="venv/bin/python"
elif [ -f "../venv/bin/python" ]; then
    PYTHON_EXE="../venv/bin/python"
else
    PYTHON_EXE="python3"
fi

echo "[INFO] Using Python: $($PYTHON_EXE --version)"
exec "$PYTHON_EXE" main.py
