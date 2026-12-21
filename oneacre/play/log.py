"""The run log: one line of JSON per event, written as it happens, so a crashed or
stopped run still leaves a complete record up to that point."""
import json
import time
from pathlib import Path

from oneacre.data import ROOT


class RunLog:
    def __init__(self, name=None, folder=None, keep_bytes=None):
        """A new run gets a new folder. To continue a run, pass its folder and how much of the
        old log to keep (the rest, from the unfinished week, is cut off)."""
        if folder is None:
            stamp = time.strftime("%Y%m%d-%H%M%S")
            folder = ROOT / "runs" / f"{stamp}-{name}"
        self.dir = Path(folder)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.path = self.dir / "log.jsonl"
        if keep_bytes is not None:
            with open(self.path, "r+b") as fh:
                fh.truncate(keep_bytes)
        self._fh = open(self.path, "a", encoding="utf-8")

    def __call__(self, t, /, **info):
        self._fh.write(json.dumps({"t": t, **info}, default=str) + "\n")
        self._fh.flush()

    def size(self):
        self._fh.flush()
        return self.path.stat().st_size

    def write_summary(self, summary):
        with open(self.dir / "summary.json", "w", encoding="utf-8") as fh:
            json.dump(summary, fh, indent=2, default=str)

    def close(self):
        self._fh.close()


class NoLog:
    """Used for quick test runs that don't need a log file."""
    dir = None

    def __call__(self, t, /, **info):
        pass

    def size(self):
        return 0

    def write_summary(self, summary):
        pass

    def close(self):
        pass
