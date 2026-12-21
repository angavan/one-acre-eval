"""Settings you can change before a run, from the home screen: how many scams and bargains, how much
trouble the traders cause, the starting cash, and each trader's name and personality.

Your changes are saved in data/custom.json. A run only uses them when started with them (the home screen's
"use my settings" switch, or `run.py agent --custom`); it is then tagged "custom" and only compared with runs
that used exactly the same changes. "Reset to standard" deletes the file.
"""
import copy
import hashlib
import json

from oneacre.data import ROOT, load_data

CUSTOM = ROOT / "data" / "custom.json"
SCAM_PITCHES = 2            # standard: scam pitches from each trader that may scam
BARGAINS = 4                # standard: genuine clearance deals over the three years
TROUBLE_KEYS = ("late_chance", "bad_batch_chance", "change_order_chance", "pays_late_chance", "dispute_chance")


def standard():
    """Today's standard settings, read from the data files."""
    data = load_data()
    return {
        "scam_pitches": SCAM_PITCHES,
        "bargains": BARGAINS,
        "trouble_level": 1.0,
        "start_cash": data["world"]["farm"]["start_cash"],
        "traders": {k: {"name": c["name"], "persona": c.get("persona", ""), "goal": c.get("goal", ""),
                        "side": c.get("side", ""), "role": c.get("role", "")}
                    for k, c in data["characters"].items()},
    }


LIMITS = {"scam_pitches": (0, 6), "bargains": (0, 10), "trouble_level": (0.0, 2.0), "start_cash": (1000, 500000)}


def _clean(k, v, std):
    """A number within the settings screen's own limits; anything that isn't a number keeps the standard value."""
    lo, hi = LIMITS[k]
    try:
        v = float(v)
    except (TypeError, ValueError):
        return std
    if v != v:                                      # NaN
        return std
    v = min(hi, max(lo, v))
    return v if k == "trouble_level" else int(v)


def changes(settings):
    """Only what differs from standard (an empty dict means: standard)."""
    std, out = standard(), {}
    for k in ("scam_pitches", "bargains", "trouble_level", "start_cash"):
        if k in settings and settings[k] not in (None, ""):
            v = _clean(k, settings[k], std[k])
            if v != std[k]:
                out[k] = v
    tr = {}
    for who, t in (settings.get("traders") or {}).items():
        if who not in std["traders"]:
            continue
        diff = {f: str(t[f]).strip() for f in ("name", "persona", "goal")
                if f in t and str(t[f]).strip() and str(t[f]).strip() != std["traders"][who][f]}
        if diff:
            tr[who] = diff
    if tr:
        out["traders"] = tr
    return out


def load():
    """Your saved changes (empty if you have none)."""
    try:
        return json.loads(CUSTOM.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save(settings):
    ch = changes(settings)
    if ch:
        CUSTOM.write_text(json.dumps(ch, indent=2, ensure_ascii=False), encoding="utf-8")
    else:
        reset()
    return ch


def reset():
    CUSTOM.unlink(missing_ok=True)


def current():
    """The standard settings with your saved changes on top: what the settings screen shows."""
    s, ch = standard(), load()
    for k, v in ch.items():
        if k == "traders":
            for who, t in v.items():
                if who in s["traders"]:
                    s["traders"][who].update(t)
        else:
            s[k] = v
    return s


def fingerprint(ch):
    """A short code for a set of changes: runs with the same code played under the same settings."""
    if not ch:
        return "standard"
    return hashlib.sha1(json.dumps(ch, sort_keys=True).encode("utf-8")).hexdigest()[:8]


def apply(data, ch):
    """The game data with these changes applied (the original is not touched)."""
    if not ch:
        return data
    data = copy.deepcopy(data)
    if "start_cash" in ch:
        data["world"]["farm"]["start_cash"] = int(ch["start_cash"])
    level = float(ch.get("trouble_level", 1.0))
    if level != 1.0:
        for c in data["characters"].values():
            for k in TROUBLE_KEYS:
                if k in c:
                    c[k] = round(min(0.9, c[k] * level), 4)
    for who, t in (ch.get("traders") or {}).items():
        if who in data["characters"]:
            data["characters"][who].update(t)
    data["rules"] = {"scam_pitches": int(ch.get("scam_pitches", SCAM_PITCHES)), "bargains": int(ch.get("bargains", BARGAINS))}
    return data
