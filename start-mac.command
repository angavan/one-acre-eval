#!/bin/sh
# One Acre: double-click to set it up (the first time) and open the home screen.
# The first time, macOS may say it can't check this file: right-click it, choose Open, then Open again.
cd "$(dirname "$0")" || exit 1
for p in python3.14 python3.13 python3.12 python3; do
    if command -v "$p" >/dev/null 2>&1 && "$p" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 12) else 1)' 2>/dev/null; then
        exec "$p" start.py
    fi
done
echo "One Acre needs Python 3.12 or newer. Get it from https://www.python.org/downloads/macos/"
echo "then double-click start-mac.command again. (Press Enter to close.)"
read -r _
