#!/bin/sh
# One Acre: run  sh start-linux.sh  to set it up (the first time) and open the home screen.
cd "$(dirname "$0")" || exit 1
for p in python3.14 python3.13 python3.12 python3; do
    if command -v "$p" >/dev/null 2>&1 && "$p" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 12) else 1)' 2>/dev/null; then
        exec "$p" start.py
    fi
done
echo "One Acre needs Python 3.12 or newer (and its venv module). On Ubuntu or Debian:"
echo "  sudo apt install python3 python3-venv"
echo "or get it from https://www.python.org/downloads/ , then run this again."
