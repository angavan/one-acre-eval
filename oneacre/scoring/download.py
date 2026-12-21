"""Download the full logs of the published runs (they're too big for the repository).

    python run.py download-logs

The zip holds runs/<run folder>/log.jsonl for every published run. Only those files are taken
from it, and only into run folders that already exist here, so nothing else on your computer
can be touched by it.
"""
import re
import shutil
import tempfile
import urllib.request
import zipfile
from pathlib import Path

from oneacre.data import ROOT, load_config

NAME = re.compile(r"^runs/(\d{8}-\d{6}-[\w.\-]+)/log\.jsonl$")


def download_logs(url=None):
    url = url or load_config().get("results", {}).get("logs_url")
    if not url:
        raise SystemExit("No logs_url under [results] in config.toml.")
    runs = ROOT / "runs"
    with tempfile.TemporaryDirectory() as tmp:
        zpath = Path(tmp) / "logs.zip"
        print(f"Downloading {url} (about 60 MB)...", flush=True)
        try:
            with urllib.request.urlopen(url, timeout=120) as r, open(zpath, "wb") as fh:
                shutil.copyfileobj(r, fh)
        except OSError as e:
            raise SystemExit(f"Couldn't download the logs ({e}). Check your internet connection, or open {url} "
                             "in a browser to see if it's there.")
        added = skipped = 0
        with zipfile.ZipFile(zpath) as z:
            for item in z.infolist():
                m = NAME.match(item.filename)
                if not m or not (runs / m.group(1)).is_dir():
                    skipped += 1
                    continue
                dest = runs / m.group(1) / "log.jsonl"
                if dest.exists() and dest.stat().st_size == item.file_size:
                    continue
                with z.open(item) as src, open(dest, "wb") as out:
                    shutil.copyfileobj(src, out)
                added += 1
    print(f"Done: {added} logs added" + (f", {skipped} files in the zip ignored" if skipped else "") +
          ". The story viewer and reports now work for these runs.")
