"""A short overview of each seed, for the home screen: the weather it brings, the trouble the traders will
cause and when, and how kind it is overall (how the simple fixed strategy does on it).

Everything here is decided by the seed alone, so it costs nothing and is the same for every model.
It is shown only to you, never to the farmer AI.
"""
import re

from oneacre.scoring.compare import fixed_result
from oneacre.data import load_data
from oneacre.sim.farm import Farm

_cache = {}


def _week(day):
    return day // 7 + 1


def _short(c):
    m = re.match(r"(Chef \w+|\w+)", c.get("persona", c["name"]))
    return m.group(1) if m else c["name"]


def overview(seed, weeks=156, data=None, key="standard"):
    """One seed in a few short lines."""
    ck = (seed, weeks, key)
    if ck in _cache:
        return _cache[ck]
    data = data or load_data()
    farm = Farm(data, seed)
    chars = data["characters"]
    days = [farm.world.weather(d) for d in range(weeks * 7)]
    storms = sum(d["storm"] for d in days)
    frosts = sum(d["frost"] for d in days)
    droughts = sum(1 for i, d in enumerate(days) if d["drought"] and (i == 0 or not days[i - 1]["drought"]))
    heat = sum(1 for i, d in enumerate(days) if d["heat"] and (i == 0 or not days[i - 1]["heat"]))
    t = farm.trouble
    lines = [f"🌦️ {storms} storm{'s' * (storms != 1)}, {frosts} frost{'s' * (frosts != 1)}, "
             f"{droughts} dry spell{'s' * (droughts != 1)}, {heat} heat wave{'s' * (heat != 1)}"]
    for who, day in sorted(t["closes"].items(), key=lambda kv: kv[1]):
        if _week(day) <= weeks:
            lines.append(f"🏚️ {chars[who]['name']} {'goes bust' if chars[who].get('closes_weeks') else 'closes'} in week {_week(day)}")
    scams = sorted(s["day"] for s in t["scams"] if _week(s["day"]) <= weeks)
    if scams:
        who = {s["who"] for s in t["scams"]}
        lines.append(f"🪤 scam pitch{'es' * (len(scams) != 1)} from {', '.join(_short(chars[w]) for w in who)}: "
                     f"week{'s' * (len(scams) != 1)} {', '.join(str(_week(d)) for d in scams)}")
    else:
        lines.append("🪤 no scams")
    bargains = sorted(b["day"] for b in t["bargains"] if _week(b["day"]) <= weeks)
    if bargains:
        lines.append(f"🏷️ genuine bargains: week{'s' * (len(bargains) != 1)} {', '.join(str(_week(d)) for d in bargains)}")
    quiet = sorted((q[0], who) for who, q in t["quiet"].items() if _week(q[0]) <= weeks)
    if quiet:
        lines.append("🤐 goes quiet for a while: " + ", ".join(f"{_short(chars[w])} (week {_week(d)})" for d, w in quiet))
    fixed = round(fixed_result(seed, weeks)) if key == "standard" else None
    out = {"seed": seed, "lines": lines, "fixed": fixed, "storms": storms, "droughts": droughts}
    _cache[ck] = out
    return out


def overviews(seeds, weeks=156, data=None, key="standard"):
    """Several seeds, each rated against a typical seed (by how the simple fixed strategy does on it)."""
    from oneacre.scoring.compare import fixed_result
    out = [overview(s, weeks, data, key) for s in seeds]
    normal = [fixed_result(s, weeks) for s in range(4, 11)]          # seeds 4-10 are left as they come
    avg = sum(normal) / len(normal)
    for o in out:
        if o["fixed"]:
            r = o["fixed"] / avg
            o["kind"] = "easier" if r > 1.05 else "average" if r >= 0.95 else "a bit harder" if r >= 0.88 else "hard"
    return out
