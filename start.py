"""One Acre's starter: sets everything up the first time, then opens the home screen.

You don't need to run this by hand: double-click start-windows.bat, start-mac.command or start-linux.sh.
It only uses what comes with Python, and keeps everything inside this folder:
  1. makes a private Python environment in .venv (so nothing is installed system-wide),
  2. installs what One Acre needs into it (only the first time, or when requirements.txt changes),
  3. makes your .env file for API keys (you can paste the key on the home screen),
  4. opens the home screen in your browser (or just the browser, if it's already running).
"""
import hashlib
import os
import shutil
import subprocess
import sys
import urllib.request
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
VENV = ROOT / ".venv"
PORT = 8765
URL = f"http://127.0.0.1:{PORT}/"


def say(text):
    print(f"[One Acre] {text}", flush=True)


def venv_python():
    return VENV / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def already_running():
    try:
        with urllib.request.urlopen(URL, timeout=2) as r:
            return r.status == 200
    except OSError:
        return False


def main():
    if sys.version_info < (3, 12):
        say(f"One Acre needs Python 3.12 or newer; this is {sys.version.split()[0]}.")
        say("Get it from https://www.python.org/downloads/ and run this again.")
        return 1
    os.chdir(ROOT)

    if already_running():
        say("The home screen is already running: opening it in your browser.")
        webbrowser.open(URL)
        return 0

    py = venv_python()
    if not py.exists():
        say("First start: making a private Python environment in .venv (about a minute)...")
        shutil.rmtree(VENV, ignore_errors=True)            # a half-made one from an interrupted start
        subprocess.run([sys.executable, "-m", "venv", str(VENV)], check=True)

    req = (ROOT / "requirements.txt").read_bytes()
    stamp = VENV / "requirements.sha1"
    want = hashlib.sha1(req).hexdigest()
    if not stamp.exists() or stamp.read_text().strip() != want:
        say("Installing what One Acre needs (only this once)...")
        subprocess.run([str(py), "-m", "pip", "install", "--disable-pip-version-check", "-q",
                        "-r", str(ROOT / "requirements.txt")], check=True)
        stamp.write_text(want)

    env = ROOT / ".env"
    if not env.exists():
        shutil.copy(ROOT / ".env.example", env)
        say("Made your .env file. You can paste your API key on the home screen (New run).")

    say(f"Starting the home screen at {URL}  (close this window to stop it)")
    return subprocess.call([str(py), str(ROOT / "run.py"), "home"])


if __name__ == "__main__":
    try:
        code = main()
    except subprocess.CalledProcessError as e:
        say(f"Something went wrong while setting up ({e}). Check your internet connection and try again.")
        if os.name != "nt":
            say("On Ubuntu or Debian you may first need:  sudo apt install python3-venv")
        code = 1
    except KeyboardInterrupt:
        code = 0
    if code and os.name == "nt":
        input("Press Enter to close this window.")
    sys.exit(code)
