"""Saving a run at the end of every week, so a stopped or crashed run can carry on later.

The whole game (farm, farmer's notebook and mailbox, the characters' memories, money spent so
far) is written to checkpoint.pkl in the run folder after each week. Two things can't be saved
to a file, so they are left out and plugged back in when the run continues:
  - the run log (an open file), and
  - the connection to OpenRouter (the LLM object); only its spending tally is saved.
We also note how long log.jsonl was at that moment, so on resume anything written during the
unfinished week is cut off and that week is played again cleanly.
"""
import json
import os
import pickle

FILE = "checkpoint.pkl"


class _Saver(pickle.Pickler):
    def persistent_id(self, obj):
        name = type(obj).__name__                 # by name, to avoid import loops
        if name == "RunLog":
            return "log"
        if name == "LLM":
            return "llm"
        return None


class _Loader(pickle.Unpickler):
    def __init__(self, fh, log, llm):
        super().__init__(fh)
        self.plug = {"log": log, "llm": llm}

    def persistent_load(self, pid):
        return self.plug[pid]


def save(log, state, llm=None):
    """Write the checkpoint safely: to a temporary file first, then swap it in."""
    if getattr(log, "dir", None) is None:
        return
    state = {**state, "log_bytes": log.size()}
    if llm is not None:
        state["llm_spent"], state["llm_calls"] = dict(llm.spent), dict(llm.calls)
    tmp = log.dir / (FILE + ".tmp")
    with open(tmp, "wb") as fh:
        _Saver(fh).dump(state)
    os.replace(tmp, log.dir / FILE)
    # a small readable note next to it: which week is saved and how much of the log goes with it
    (log.dir / "checkpoint.json").write_text(json.dumps({"week": state["farm"].week, "log_bytes": state["log_bytes"]}),
                                             encoding="utf-8")


def info(folder):
    """The note saved with the checkpoint (week, log_bytes), or None if the run has no checkpoint."""
    f = folder / "checkpoint.json"
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() and (folder / FILE).exists() else None


def still_running(folder, minutes=10):
    """A live run writes to its log every few seconds; quiet for 10 minutes means it has stopped."""
    import time
    log = folder / "log.jsonl"
    return log.exists() and time.time() - log.stat().st_mtime < minutes * 60


def unfinished(folder, new_budget=None):
    """True if this run stopped before its end (killed or crashed) and can be continued.
    Runs that hit their spending limit count too when a bigger new_budget is given."""
    if info(folder) is None or still_running(folder):
        return False
    summary = folder / "summary.json"
    if not summary.exists():
        return True                                    # killed mid-run: no summary was written
    s = json.loads(summary.read_text(encoding="utf-8"))
    reason = s.get("stop_reason", "")
    if reason.startswith("spending limit") and new_budget is not None:
        return new_budget > float(s.get("cost_total") or 0)
    return reason.startswith("error")                  # crashed (spending-limit stops are final unless --budget)


def load(folder, log, llm=None):
    with open(folder / FILE, "rb") as fh:
        state = _Loader(fh, log, llm).load()
    if llm is not None:
        llm.spent, llm.calls = state["llm_spent"], state["llm_calls"]
    return state
