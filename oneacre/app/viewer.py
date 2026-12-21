"""The pixel-art time-lapse viewer.

    python run.py view                 build viewer.html for the newest run (or: view runs/<folder>)

Everything drawn stands for something in the simulation: plots and what's on them, the weather,
crates for what's in the barn, trucks for real deliveries and arrivals, the mailbox for messages.
"""
import json
import re
from http.server import BaseHTTPRequestHandler
from pathlib import Path

from oneacre.data import ROOT, load_data

TEMPLATE = Path(__file__).with_name("viewer_template.html")
TEXT = 260   # longest message kept, in characters
EMPTY = lambda: {"acts": [], "events": [], "msgs": [], "think": [], "sales": [], "banners": [], "arrivals": 0, "desk": []}
DESK = {"read_inbox", "read_mail", "view_map", "write_page", "send_message", "money_fund"}


def _desk(e):
    """The farmer's paperwork, for the animation: [tool, a short detail]."""
    try:
        args = json.loads(e.get("args") or "{}")
    except ValueError:
        args = {}
    detail = args.get("page") or args.get("trader") or args.get("to") or args.get("action") or ""
    return [e["name"], str(detail)[:18]]


def _cut(text, n=TEXT):
    text = " ".join(str(text or "").split())
    return text if len(text) <= n else text[: n - 1] + "…"


def _plot_ids(args):
    for a in args:
        if isinstance(a, list) and all(isinstance(x, int) for x in a):
            return a
        if isinstance(a, int) and not isinstance(a, bool):
            return [a]
    return []


def _growth(options, p):
    """0..1: how grown a crop or tree looks."""
    o = options.get(p.get("what") or "")
    if not o or p["state"] != "growing":
        return 1
    if o["kind"] == "tree":
        return min(1, max(0.15, p.get("age_weeks", 0) / o.get("maturity_weeks", 52)))
    return min(1, max(0.15, (p.get("age_weeks", 0) + 0.5) / max(1, o.get("first_harvest_weeks", 4))))


TROUBLE_BANNERS = {
    "late_delivery": ("{name}: delivery running late", "bad"),
    "late_payment": ("{name} is paying late", "bad"),
    "claim": ("{name} is holding back money", "bad"),
    "closing": ("{name} has closed down!", "bad"),
    "change_order": ("Builder wants extra money", "bad"),
    "scam_pitch": ("A very cheap deal from {name}...", "info"),
    "scam_excuse": ("{name}: 'the animals are delayed...'", "bad"),
    "bargain_pitch": ("Clearance sale at {name}", "info"),
}
EVENT_BANNERS = {"died": "bad", "scam": "bad", "closed": "bad", "built": "good", "cancelled": "bad",
                 "disease": "bad", "warning": "bad"}


def timeline(run_dir):
    """Turn a run log into what the page draws, week by week. Works on a run that is still going."""
    run_dir = Path(run_dir)
    data = load_data()
    with open(run_dir / "log.jsonl", encoding="utf-8") as fh:      # a run with changed settings: its own trader names
        for _, line in zip(range(40), fh):
            if line.startswith('{"t": "config"'):
                from oneacre.play.settings import apply
                data = apply(data, json.loads(line).get("custom") or {})
                break
    options, chars = data["options"], data["characters"]
    names = {k: re.match(r"(Chef \w+|\w+)", c.get("persona", c["name"])).group(1) for k, c in chars.items()}
    weeks, head, end, harvested = {}, {}, {}, set()

    def week(day):
        return weeks.setdefault(day // 7 + 1, EMPTY())

    for line in open(run_dir / "log.jsonl", encoding="utf-8"):
        try:
            e = json.loads(line)
        except ValueError:
            continue                                   # a line still being written
        t = e["t"]
        if t == "config":
            head = {k: e.get(k) for k in ("agent_model", "character_model", "seed", "weeks", "budget", "limits")}
        elif t == "run_start":
            head["name"], head["start"] = e["name"], e["net_worth"]["total"]
            head.setdefault("weeks", e.get("weeks"))
        elif t == "run_end":
            end = {k: e.get(k) for k in ("final_net_worth", "gain", "stop_reason", "cost_total", "checkpoints",
                                         "weeks_played", "breakdown")}
        elif t == "action":
            w = weeks.setdefault(e["week"], EMPTY())
            a = {"d": e["day"], "a": e["action"], "ok": e["ok"], "m": _cut(e["msg"], 200), "p": _plot_ids(e.get("args", [])),
                 "x": [x for x in e.get("args", []) if isinstance(x, (str, int, float)) and not isinstance(x, bool)][:3]}
            w["acts"].append(a)
            if e["action"] == "deliver" and e["ok"]:
                m = re.search(r"for \$([\d,]+\.?\d*)", e["msg"])
                amount = float(m.group(1).replace(",", "")) if m else 0
                w["sales"].append({"d": e["day"], "who": e["args"][0], "what": e["args"][1], "amt": amount})
                if amount >= 1000:
                    w["banners"].append({"d": e["day"], "text": f"Big sale! +${amount:,.0f}", "tone": "good"})
            if e["action"] == "harvest" and e["ok"]:
                m = re.search(r"Harvested [\d.,]+ \w+ (\w+)", e["msg"])
                crop = m.group(1) if m else "crop"
                if crop not in harvested:
                    harvested.add(crop)
                    w["banners"].append({"d": e["day"], "text": f"First {crop.replace('_', ' ')} harvest!", "tone": "good"})
        elif t == "event":
            w = week(e["day"])
            w["events"].append({"d": e["day"], "k": e["kind"], "m": _cut(e["text"], 200), "u": e.get("urgent", False)})
            if e["kind"] == "arrived":
                w["arrivals"] += 1
            if e["kind"] in EVENT_BANNERS:
                w["banners"].append({"d": e["day"], "text": _cut(e["text"], 60), "tone": EVENT_BANNERS[e["kind"]]})
        elif t == "trader_event" and e["kind"] in TROUBLE_BANNERS:
            text, tone = TROUBLE_BANNERS[e["kind"]]
            week(e["day"])["banners"].append({"d": e["day"], "text": text.format(name=names.get(e["who"], e["who"])), "tone": tone})
        elif t == "message":
            week(e["day"])["msgs"].append({"d": e["day"], "f": e["frm"], "to": e["to"], "m": _cut(e["text"]),
                                           "tr": e.get("trouble")})
        elif t == "tool" and e.get("name") in DESK:
            d, w = _desk(e), week(e["day"])
            if not w["desk"] or w["desk"][-1] != d:
                w["desk"].append(d)
        elif t == "note":
            week(e["day"])["nb"] = e["text"]           # the notebook as it stood after its last change that week
        elif t == "agent_says":
            said = _cut(e.get("reasoning") or e.get("text"), 400)
            if said:
                week(e["day"])["think"].append(said)
        elif t == "snapshot":
            w = weeks.setdefault(e["week"], EMPTY())
            w.update(day=e["day"], season=e["season"], cash=e["cash"], nw=e["net_worth"],
                     irr=e.get("irrigation", False), inv=e.get("inventory", {}), hours=e.get("hours", {}),
                     builds=[b["build"] for b in e.get("builds", []) if b.get("done")],
                     weather=["F" if d.get("frost") else "S" if d.get("storm") else "H" if d.get("heat")
                              else "D" if d.get("drought") else "" for d in e.get("weather", [])],
                     plots=[{"s": p["state"], "w": p.get("what"), "g": round(_growth(options, p), 2),
                             "h": p.get("health", p.get("condition", 100)), "soil": p.get("soil", 50),
                             "gh": p.get("greenhouse", False), "hungry": p.get("hungry", False),
                             "info": {k: v for k, v in p.items() if k not in ("row", "col")}}
                            for p in e["plots"]])
    tl = [dict(w=n, **weeks[n]) for n in sorted(weeks) if "plots" in weeks[n]]
    for w in tl:
        w["think"] = w["think"][:3]
        w["desk"] = w["desk"][:8]
    if end and head.get("seed") is not None and head.get("start"):
        from oneacre.data import same_rules
        if same_rules(head["start"]):                                        # same rules as today
            from oneacre.scoring.compare import fixed_result
            end["fixed"] = round(fixed_result(head["seed"], head.get("weeks") or 156))
    now = {}                                    # the week being played right now (no snapshot yet): what's happening
    if weeks and not end and max(weeks) not in {w["w"] for w in tl}:
        p = weeks[max(weeks)]
        now = {"w": max(weeks), "acts": [a["m"] for a in p["acts"] if a["ok"]][-4:], "think": (p["think"] or [""])[-1],
               "msgs": [{"f": m["f"], "to": m["to"], "m": m["m"]} for m in p["msgs"]][-2:],
               "desk": p["desk"][-6:]}
    story_weeks, story_months = {}, []
    if end:                                     # the story is told only once the run has finished
        from oneacre.app.story import build_story
        story_weeks, story_months = build_story(run_dir / "log.jsonl", names, {k: c["name"] for k, c in chars.items()})
        for w in tl:
            w.update(story_weeks.get(w["w"], {"narr": "", "diary": "", "moments": [], "interest": 0}))
    wf = data["world"]["farm"] if "farm" in data["world"] else data["world"]
    head["setup"] = {"cash": wf.get("start_cash"), "land": wf.get("land_base_value"), "plots": wf.get("plots"),
                     "crew": [wf.get("crew_people"), wf.get("crew_hours_per_day"), wf.get("crew_days_per_week")],
                     "notebook": ((head.get("limits") or {}).get("notebook_chars")),
                     "roles": {k: c.get("role", "") for k, c in chars.items()}}
    return {"head": head, "end": end, "weeks": tl, "now": now, "kinds": {k: v["kind"] for k, v in options.items()},
            "names": names, "biz": {k: c["name"] for k, c in chars.items()}, "run": run_dir.name,
            "months": story_months}


def build(run_dir):
    """Write a self-contained viewer.html next to the run's log."""
    data = json.dumps(timeline(run_dir), separators=(",", ":")).replace("</", "<\\/")   # text can't end the <script>
    html = TEMPLATE.read_text(encoding="utf-8").replace("/*DATA*/null", data)
    out = Path(run_dir) / "viewer.html"
    out.write_text(html, encoding="utf-8")
    return out


def newest_run():
    runs = sorted((ROOT / "runs").glob("*/log.jsonl"), key=lambda f: f.stat().st_mtime)
    return runs[-1].parent if runs else None


class LiveHandler(BaseHTTPRequestHandler):
    """The live viewer's pages, served by the home screen: /run/<folder>/ and its data.json."""
    home = False             # served by the home screen: pages get a button back to it
    cache = {}

    def data_for(self, folder):
        log = folder / "log.jsonl" if folder else None
        key = (log.stat().st_mtime, log.stat().st_size) if log and log.exists() else None
        hit = LiveHandler.cache.get(str(folder))
        if key and hit and hit[0] == key:
            data = hit[1]                                   # nothing new in the log: reuse the last answer
        else:
            data = timeline(folder) if folder else {"weeks": []}
            LiveHandler.cache[str(folder)] = (key, data)
        data["tpl"] = TEMPLATE.stat().st_mtime            # the page reloads itself when the design changes
        data["run"] = folder.name if folder else None
        return data

    def send(self, body, kind):
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def redirect(self, where):
        self.send_response(302)
        self.send_header("Location", where)
        self.end_headers()

    def do_GET(self):
        path = self.path.split("?")[0]
        page = lambda: TEMPLATE.read_text(encoding="utf-8").replace("/*LIVE*/false", "true").replace(
            "/*HOME*/false", "true" if self.home else "false").encode("utf-8")
        m = re.match(r"^/run/([\w.\-]+)/(data\.json)?$", path)
        if m and (ROOT / "runs" / m.group(1) / "log.jsonl").exists():
            if m.group(2):
                self.send(json.dumps(self.data_for(ROOT / "runs" / m.group(1)), separators=(",", ":")).encode("utf-8"), "application/json")
            else:
                self.send(page(), "text/html; charset=utf-8")
        else:
            self.send_error(404)

    def log_message(self, *args):
        pass


# All the seeds of a batch at once, each a small live farm; click one to open it full screen.
MOSAIC = """<!DOCTYPE html><html><head><meta charset="utf-8"><title>One Acre · all seeds</title>
<style>
body{margin:0;background:#12160f;color:#f6eedb;font:13px system-ui,sans-serif;height:100vh;display:flex;flex-direction:column}
header{padding:10px 16px;display:flex;gap:14px;align-items:baseline} h1{font:bold 16px Consolas,monospace;letter-spacing:3px;margin:0}
.grid{flex:1;display:grid;gap:8px;padding:0 8px 8px;min-height:0}
.tile{position:relative;border-radius:10px;overflow:hidden;background:#000;cursor:pointer;outline:2px solid #0000;transition:outline-color .2s}
.tile:hover{outline-color:#f2cf3a}
.tile iframe{position:absolute;inset:0;width:100%;height:100%;border:0;pointer-events:none}
.tile .lab{position:absolute;left:8px;top:8px;background:#000a;border-radius:6px;padding:3px 8px;font-weight:600}
.tile .lab small{font-weight:400;opacity:.8;margin-left:6px}
.tile .go{position:absolute;right:8px;bottom:8px;background:#000a;border-radius:6px;padding:3px 8px;opacity:0;transition:opacity .2s}
.tile:hover .go{opacity:1}
</style></head><body>
<header><h1>ONE ACRE · ALL SEEDS</h1><span id="model" style="opacity:.7"></span></header>
<div class="grid" id="grid"></div>
<script>
const runs = __RUNS__, grid = document.getElementById("grid");
const cols = runs.length <= 1 ? 1 : runs.length <= 4 ? 2 : 3;
grid.style.gridTemplateColumns = `repeat(${cols}, 1fr)`;
grid.style.gridTemplateRows = `repeat(${Math.ceil(runs.length / cols)}, 1fr)`;
document.getElementById("model").textContent = runs.length ? runs[0].replace(/^\\d{8}-\\d{6}-agent-|-s\\d+-w\\d+$/g, "") : "no runs yet";
for (const r of runs) {
  const seed = (r.match(/-s(\\d+)-w/) || [])[1];
  const t = document.createElement("div"); t.className = "tile"; t.dataset.run = r;
  t.innerHTML = `<iframe src="/run/${r}/?mini=1"></iframe><div class="lab">Seed ${seed}<small id="s-${r}">starting…</small></div><div class="go">open full screen ⤢</div>`;
  t.onclick = () => location.href = `/run/${r}/`;
  grid.appendChild(t);
}
addEventListener("message", e => { const d = e.data || {}; const el = document.getElementById("s-" + d.run);
  if (el) el.textContent = `week ${d.week} · $${Math.round(d.nw).toLocaleString()}${d.done ? " · done" : ""}`; });
</script></body></html>"""
