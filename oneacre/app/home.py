"""The home screen: one page in your browser for everything.

    python run.py home        opens http://127.0.0.1:8765/ (only this computer can see it)

It lists every run (live ones first), shows each one's key results, compares the runs you tick,
and opens any run's story or live view. It reads the run logs as they are written, a little at a time.
"""
import functools
import json
import re
import secrets
import subprocess
import sys
import threading
import time
import webbrowser
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from oneacre.data import ROOT, load_config, load_data, same_rules
from oneacre.play import checkpoint
from oneacre.scoring import report
from oneacre.scoring import review
from oneacre.play import settings
from oneacre.app import viewer

RUNS = ROOT / "runs"
PAGE = Path(__file__).with_name("home_template.html")
LIVE_SECONDS = 180          # a run whose log changed this recently, without an ending, is still playing
# where the crew's hours went: each action's hours, from the hours left before and after it
HOUR_KINDS = {"plant": "planting", "order": "setup", "harvest": "harvesting", "deliver": "selling", "clear_plot": "clearing"}
PARTS = ["fund", "cash", "land", "equipment", "animals", "trees", "inventory", "owed_to_you"]
SUMMARY = "home.json"           # what the home screen knows about a finished run, so the log isn't needed
NO_LOG = ('<div style="font:16px/1.5 sans-serif;padding:30px;max-width:640px">'
          "<h2>This run's full log isn't on this computer</h2>"
          "<p>The repository holds every run's results, but not its full log (57 MB in all), which the story viewer "
          "and reports are built from. To get them, run this once in the One Acre folder:</p>"
          "<pre style='background:#eee;padding:10px'>python run.py download-logs</pre>"
          "<p>The ready-made report of the published runs is in <code>results/report.html</code>.</p>"
          '<p><a href="/">Back to the home screen</a></p></div>').encode()
TOKEN = secrets.token_hex(16)   # only the home page knows it: other websites can't start runs through this server


def _stamp(name):
    try:
        return datetime.strptime(name[:15], "%Y%m%d-%H%M%S").timestamp()
    except ValueError:
        return None


class RunInfo:
    """What the home screen shows about one run, read from its log a piece at a time."""

    def __init__(self, folder):
        self.folder, self.offset = folder, 0
        self.d = {"run": folder.name, "started": _stamp(folder.name), "sales": {}, "nw": [], "week": 0, "hours": {}}
        self.left = None                                       # crew hours still free this week

    def update(self):
        log = self.folder / "log.jsonl"
        if not log.exists():                                   # a published run without its log: the saved summary
            self.d = json.loads((self.folder / SUMMARY).read_text(encoding="utf-8"))
            return self.d
        size = log.stat().st_size
        if size < self.offset:                                 # a rewritten log: read it again
            self.__init__(self.folder)
        if size > self.offset:
            with open(log, "rb") as fh:
                fh.seek(self.offset)
                chunk = fh.read(size - self.offset)
            end = chunk.rfind(b"\n") + 1                       # only whole lines; the rest is still being written
            self.offset += end
            for line in chunk[:end].splitlines():
                self._line(line)
        d = self.d
        d["modified"] = log.stat().st_mtime
        reason = str((d.get("end") or {}).get("stop_reason") or "")
        if d.get("end") and not reason.startswith("error"):
            d["status"] = "finished"                           # played to the end (or to its spending limit)
            snap = self.folder / SUMMARY
            if not snap.exists() or snap.stat().st_mtime < d["modified"]:
                snap.write_text(json.dumps(d), encoding="utf-8")   # lets the home screen show it without the log
        elif d.get("end"):
            d["status"] = "crashed"                            # it ended with an error (a resume rewrites the log)
        elif time.time() - d["modified"] < LIVE_SECONDS:
            d["status"] = "live"
        else:
            d["status"] = "stopped"
        return d

    def _line(self, line):
        head = line[:40]
        if not (b'"config"' in head or b'"run_start"' in head or b'"run_end"' in head or b'"snapshot"' in head
                or b'"week_start"' in head or b'"action"' in head or b'"llm_call"' in head):
            return
        try:
            e = json.loads(line)
        except ValueError:
            return
        d, t = self.d, e["t"]
        if t == "llm_call":                                    # time actually running: the model calls, end to end
            d["active"] = d.get("active", 0) + (e.get("seconds") or 0)   # (a stop and resume adds nothing)
            return
        if t == "config":
            d.update(model=e.get("agent_model"), chars=e.get("character_model"), seed=e.get("seed"),
                     weeks=e.get("weeks"), budget=e.get("budget"), custom=e.get("custom"), settings_id=e.get("settings_id"))
        elif t == "run_start":
            d.setdefault("seed", e.get("seed"))
            d.setdefault("weeks", e.get("weeks"))
            d["start_nw"] = e["net_worth"]["total"]
            d["name"] = e.get("name")
            if e.get("started_at"):
                d["started"] = e["started_at"]
        elif t == "week_start":
            h = d["hours"]
            h["care"] = h.get("care", 0) + e.get("upkeep", 0)
            self.left = e.get("hours_left")
        elif t == "snapshot":
            hr = e.get("hours")
            if isinstance(hr, dict):
                h = d["hours"]
                h["total"] = h.get("total", 0) + hr.get("total", 0)
                d.setdefault("week_hours", hr.get("total"))
                h["unused"] = h.get("unused", 0) + hr.get("left", 0)
                self.left = None
            nw = e["net_worth"]["total"] if isinstance(e["net_worth"], dict) else e["net_worth"]
            d["week"], d["now_nw"] = e["week"], round(nw)
            d["nw"].append(round(nw))
        if t == "action" and e.get("ok") and self.left is not None and e.get("hours_left") is not None:
            used = self.left - e["hours_left"]
            if used > 0:
                k = HOUR_KINDS.get(e.get("action"), "other")
                d["hours"][k] = d["hours"].get(k, 0) + used
            self.left = e["hours_left"]
        if t == "action" and e.get("action") == "deliver" and e.get("ok"):
            m = re.search(r"for \$([\d,]+\.?\d*)", e.get("msg", ""))
            if m and len(e.get("args", [])) > 1:
                item = str(e["args"][1])
                d["sales"][item] = d["sales"].get(item, 0) + float(m.group(1).replace(",", ""))
        elif t == "run_end":
            d["end"] = {k: e.get(k) for k in ("final_net_worth", "gain", "breakdown", "checkpoints", "stop_reason",
                                              "cost_total", "weeks_played", "seconds", "ended_at")}


_infos, _fixed, _lock = {}, {}, threading.Lock()


def _tag(d):
    """Which runs can be fairly compared: same rules, same settings."""
    if d.get("custom"):
        return "custom"
    if d.get("start_nw") and not same_rules(d["start_nw"]):
        return "old rules"
    if d.get("week_hours") and d["week_hours"] != _crew_hours():       # before the crew went to 5 days a week
        return "old rules"
    return "standard"


@functools.lru_cache(maxsize=1)
def _crew_hours():
    f = load_data()["world"]["farm"]
    return f["crew_people"] * f["crew_hours_per_day"] * f["crew_days_per_week"]


@functools.lru_cache(maxsize=1)
def _best_known():
    return load_data()["world"].get("best_known", {})


def _plain_error(reason):
    """A crash reason in a few friendly words."""
    reason = str(reason or "")
    low = reason.lower()
    if "inappropriate content" in reason:
        return "the model's provider blocked a reply (content filter)"
    if "authenticationerror" in low or "error code: 401" in low or "no openrouter_api_key" in low or "api_key found" in low:
        return "your API key was refused: check it (New run, then change key)"
    if "error code: 402" in low or "insufficient credits" in low or "credit balance" in low:
        return "your account at the model's provider is out of credit"
    if "error code: 429" in low or "ratelimit" in low:
        return "the provider is rate-limiting you: wait a little and continue the run"
    if "error code: 404" in low or "notfounderror" in low:
        return "the provider doesn't know this model ID"
    if "apiconnectionerror" in low or "connection error" in low:
        return "couldn't reach the provider (internet connection?)"
    return reason.replace("error: ", "")[:120] or "it crashed"


def _fixed_for(seed, weeks):
    from oneacre.scoring.compare import fixed_result
    key = (seed, weeks)
    if key not in _fixed:
        _fixed[key] = round(fixed_result(seed, weeks))
    return _fixed[key]


def runs():
    """Every run, newest first, with what the home screen needs."""
    out = []
    with _lock:
        for f in sorted(RUNS.iterdir(), reverse=True):
            if not (f.is_dir() and ((f / "log.jsonl").exists() or (f / SUMMARY).exists()) and _stamp(f.name)):
                continue
            info = _infos.setdefault(f.name, RunInfo(f))
            try:
                d = dict(info.update())
            except OSError:
                continue
            r = {k: d.get(k) for k in ("run", "model", "chars", "seed", "weeks", "budget", "started", "status",
                                       "week", "now_nw", "start_nw", "end")}
            if r["status"] == "crashed":                        # a crash isn't a result: show it like a stopped run
                r["problem"] = _plain_error(r["end"].get("stop_reason"))
                r["end"] = None

            r["kind"] = "agent" if "-agent-" in f.name else "baseline"
            if r["status"] in ("crashed", "stopped"):
                r["resumable"] = checkpoint.unfinished(f)
            r["label"] = (d.get("model") or d.get("name") or f.name).split("/")[-1]
            r["tag"] = _tag(d)
            r["settings_id"] = d.get("settings_id") or r["tag"] if r["tag"] != "standard" else "standard"
            r["custom"] = d.get("custom")
            r["standin"] = d.get("chars") == "scripted stand-ins"
            nw = d["nw"]
            r["nw"] = list(nw)
            r["by_year"] = [nw[i] for i in (51, 103, 155) if i < len(nw)]
            sales = sorted(d["sales"].items(), key=lambda kv: -kv[1])
            r["sales_total"] = round(sum(v for _, v in sales))
            r["top_items"] = [[k, round(v)] for k, v in sales[:3]]
            r["items"] = {k: round(v) for k, v in sales[:12]}
            h = d["hours"]
            if h.get("total"):                                   # jobs we can't name (and anything else) are "other"
                named = sum(v for k, v in h.items() if k not in ("total", "other"))
                r["hours"] = {k: round(v) for k, v in h.items() if k != "other"}
                r["hours"]["other"] = round(max(0, h["total"] - named))
            end = d.get("end") or {}
            r["seconds"] = end.get("seconds") or (round((end.get("ended_at") or d["modified"]) - d["started"])
                                                  if d.get("started") and r["status"] != "live" else None)
            if r["status"] == "live":
                r["seconds"] = round(time.time() - d["started"]) if d.get("started") else None
            if d.get("active"):                                  # AI runs: only the time it was really playing
                r["seconds"] = round(d["active"])
            card = f / "scorecard.json"
            if end and card.exists():
                try:
                    c = json.loads(card.read_text(encoding="utf-8"))
                    t = c.get("trouble", {})
                    r["scams"] = [t.get("scams_fallen_for"), t.get("scams_pitched"), t.get("money_lost_to_scams")]
                    r["buyers"] = sorted((c.get("money", {}).get("revenue_by_buyer") or {}).items(), key=lambda kv: -kv[1])[:3]
                    r["cost"] = (c.get("ai_cost") or {}).get("total_usd")
                except (ValueError, OSError):
                    pass
            if r.get("cost") is None:
                r["cost"] = end.get("cost_total")
            if end and r["tag"] == "standard" and d.get("seed") is not None and end.get("weeks_played"):
                r["fixed"] = _fixed_for(d["seed"], end["weeks_played"])
                if end["weeks_played"] == 156:
                    r["best"] = _best_known().get(str(d["seed"]))      # an estimate; see [best_known] in world.toml
            out.append(r)
    # the seeds of one batch (same model, started within three minutes of each other) belong together
    for r in out:
        group = [o["run"] for o in out if o["label"] == r["label"] and o["started"] and r["started"]
                 and abs(o["started"] - r["started"]) < 180]
        r["batch"] = min(group, default=r["run"])
    return out


# ------------------------------------------------------------------ starting a run
_prices = {"at": 0, "models": {}}
_launches = []


def model_prices():
    """OpenRouter's public price list, fetched at most once an hour."""
    if time.time() - _prices["at"] > 3600:
        try:
            from oneacre.ai.llm import fetch_model_list
            _prices["models"], _prices["at"] = fetch_model_list(), time.time()
        except OSError:
            pass
    return _prices["models"]


def setup():
    """Everything the New run panel needs."""
    from oneacre.ai.llm import estimate_cost, suggested_budget
    from oneacre.ai.providers import has_key, pricing_for, provider_conf, split_model
    cfg = load_config()
    prices, cheap_up_to = model_prices(), cfg["limits"]["expensive_input_price_per_m"]
    done = [r for r in runs() if r["end"] and r["kind"] == "agent" and r.get("weeks") == 156 and r["tag"] == "standard"]
    models = []
    for mid in cfg["models"].get("choices", []) + [cfg["models"]["agent"]]:
        if any(m["id"] == mid for m in models):
            continue
        p = pricing_for(mid, cfg, prices) or {}
        inp, out = float(p.get("prompt", "nan")) * 1e6, float(p.get("completion", "nan")) * 1e6
        past = [r for r in done if r.get("model") == mid]
        avg = lambda xs: round(sum(xs) / len(xs), 2) if xs else None
        prov = provider_conf(cfg, split_model(mid, cfg)[0])
        models.append({"id": mid, "name": mid.split("/")[-1], "known": bool(p), "ready": has_key(mid, cfg),
                       "key_env": prov.get("key_env") if prov["kind"] == "openai" else None,
                       "input": inp if p else None,
                       "output": out if p else None, "expensive": bool(p) and inp > cheap_up_to,
                       "runs": len(past), "avg_cost": avg([r["cost"] for r in past if r.get("cost") is not None]),
                       "avg_seconds": avg([r["seconds"] for r in past if r.get("seconds")]),
                       "avg_final": avg([r["end"]["final_net_worth"] for r in past]),
                       "est_typical": estimate_cost(p or None), "est_heavy": estimate_cost(p or None, profile="heavy"),
                       "suggested_budget": suggested_budget(p or None, default=cfg["limits"]["budget_usd"])})
    return {"models": models, "default_model": cfg["models"]["agent"], "characters": cfg["models"]["characters"],
            "budget": cfg["limits"]["budget_usd"], "weeks": cfg["run"]["weeks"], "cheap_up_to": cheap_up_to,
            "settings": settings.current(), "standard": settings.standard(), "changes": settings.load(),
            "key": has_key(cfg["models"]["agent"], cfg),
            "launches": launches()}


def seed_overviews(seeds, weeks, use_custom):
    from oneacre.sim.seeds import overviews
    ch = settings.load() if use_custom else {}
    data = settings.apply(load_data(), ch) if ch else None
    return overviews(seeds, weeks, data, settings.fingerprint(ch))


def start(req):
    """Start a batch of seeds in the background, exactly like `run.py agent --seeds ...`."""
    cfg = load_config()
    model = str(req.get("model") or "").strip()
    seeds = sorted({int(x) for x in req.get("seeds", []) if 1 <= int(x) <= 99})
    weeks = max(1, min(156, int(req.get("weeks") or 156)))
    budget = max(0.05, min(5000.0, float(req.get("budget") or cfg["limits"]["budget_usd"])))
    if not re.fullmatch(r"[\w.\-]+[/:][\w.:/\-]+", model):
        return {"ok": False, "error": "Pick a model."}
    if not seeds:
        return {"ok": False, "error": "Pick at least one seed."}
    if model == cfg["models"]["characters"]:
        return {"ok": False, "error": "The farmer can't be the same model as the traders."}
    from oneacre.ai.providers import pricing_for
    p = pricing_for(model, cfg, model_prices())
    if not p:
        return {"ok": False, "error": f"No price known for '{model}': check its ID, or add it under [prices] in config.toml."}
    from oneacre.ai.llm import budget_problem
    problem = budget_problem(model_prices(), model, budget, weeks, cfg)
    if problem:
        return {"ok": False, "error": problem.split("\n")[0] + " Raise the spending limit."}
    expensive = bool(p) and float(p["prompt"]) * 1e6 > cfg["limits"]["expensive_input_price_per_m"]
    if expensive and not req.get("allow_expensive"):
        return {"ok": False, "error": "This is an expensive model: tick 'I OK the cost' first."}
    args = [sys.executable, "-u", "run.py", "agent", "--model", model, "--seeds", ",".join(map(str, seeds)),
            "--weeks", str(weeks), "--budget", f"{budget:.2f}"]
    args += ["--allow-expensive"] * bool(expensive) + ["--custom"] * bool(req.get("custom") and settings.load())
    stamp = time.strftime("%Y%m%d-%H%M%S")
    out = RUNS / f"home-start-{stamp}.txt"
    fh = open(out, "w", encoding="utf-8")
    proc = subprocess.Popen(args, cwd=ROOT, stdout=fh, stderr=subprocess.STDOUT)
    _launches.append({"model": model, "seeds": seeds, "weeks": weeks, "budget": budget, "started": time.time(),
                      "proc": proc, "out": out, "custom": "--custom" in args})
    return {"ok": True, "message": f"Started {model.split('/')[-1]} on seed{'s' * (len(seeds) > 1)} {', '.join(map(str, seeds))}."}


def resume(req):
    """Continue a stopped or crashed run from its last saved week, like `run.py resume <folder>`."""
    name = str(req.get("run") or "")
    folder = RUNS / name
    if not re.fullmatch(r"[\w.\-]+", name) or not checkpoint.unfinished(folder):
        return {"ok": False, "error": "This run can't be continued (it has no saved week, or it's still running)."}
    out = RUNS / f"home-resume-{time.strftime('%Y%m%d-%H%M%S')}-{name[-12:]}.txt"
    fh = open(out, "w", encoding="utf-8")
    proc = subprocess.Popen([sys.executable, "-u", "run.py", "resume", str(folder)], cwd=ROOT, stdout=fh, stderr=subprocess.STDOUT)
    d = _infos.get(name).d if name in _infos else {}
    _launches.append({"model": d.get("model") or name, "seeds": [d.get("seed")], "weeks": d.get("weeks"), "budget": d.get("budget"),
                      "started": time.time(), "proc": proc, "out": out, "custom": False, "resume": name})
    return {"ok": True, "message": f"Continuing seed {d.get('seed')} from week {checkpoint.info(folder)['week']}."}


def launches():
    """Batches started from the home screen in this session, with any early problem they printed."""
    out = []
    for l in _launches:
        code = l["proc"].poll()
        text = l["out"].read_text(encoding="utf-8", errors="replace") if l["out"].exists() else ""
        problem = None
        if code not in (None, 0) or ("Traceback" in text) or ("SystemExit" in text):
            problem = text.strip().splitlines()[-1] if text.strip() else "stopped"
        elif code == 0 and "finished:" not in text and not l.get("resume"):
            reasons = re.findall(r"DID NOT FINISH: (.+)", text)
            problem = reasons[0] if reasons else (text.strip().splitlines() or ["stopped"])[-1]
        if problem:
            plain = _plain_error(problem)
            problem = plain if plain != problem.replace("error: ", "")[:120] else problem
        out.append({"model": l["model"], "seeds": l["seeds"], "weeks": l["weeks"], "started": l["started"],
                    "running": code is None, "problem": problem, "custom": l["custom"]})
    return out


def _viewer_page(folder):
    """A finished run's story viewer, built once and rebuilt only when the run or the design changes."""
    out = folder / "viewer.html"
    newest = max((folder / "log.jsonl").stat().st_mtime, viewer.TEMPLATE.stat().st_mtime)
    if not out.exists() or out.stat().st_mtime < newest:
        viewer.build(folder)
    return out.read_bytes().replace(b"/*HOME*/false", b"true")


def _finished(names):
    """Run folders that exist and finished with a scorecard; anything else (or a made-up name) is left out."""
    out = []
    for n in names:
        f = RUNS / n
        if re.fullmatch(r"[\w.\-]+", n or "") and (f / "scorecard.json").exists() and f not in out \
                and not checkpoint.unfinished(f) and _ended_ok(f):
            out.append(f)
    return out


def _ended_ok(folder):
    """True if the run played to its end (or its spending limit), not if it crashed or was cut off."""
    try:
        reason = json.loads((folder / "summary.json").read_text(encoding="utf-8")).get("stop_reason", "")
    except (OSError, ValueError):
        return False
    return not str(reason).startswith("error")


_estimates = {}
def review_status(folders):
    key = tuple(sorted(f.name for f in folders))
    st = review.STATUS.get(review._key(list(key)))
    if st and st["state"] == "done":
        review.STATUS.pop(review._key(list(key)))                  # the page reloads once to show it
        _estimates.pop(key, None)
    if not st or st["state"] != "writing":
        if key not in _estimates:
            _estimates[key] = review.estimate(folders)
        return {**_estimates[key], "status": st}
    return {"status": st}


_reports = {}
def report_page(names):
    """The full report for the runs picked on the home screen, with the strategy review and a way home."""
    folders = _finished(names)
    if not folders:
        return '<p style="font:16px sans-serif;padding:30px">None of these runs has finished yet, so there is no report. <a href="/">Back home</a></p>'.encode()
    if any(not (f / "log.jsonl").exists() for f in folders):
        return NO_LOG
    stamp = tuple(f.name for f in folders) + review.stamp(folders)
    if stamp not in _reports:
        _reports[stamp] = report.build(folders, review=review.section(folders, home=True))
    page = _reports[stamp]
    skipped = [n for n in names if n and n not in {f.name for f in folders}]
    back = ("#compare=" + ",".join(names)) if len(names) > 1 else ""
    top = (f'<a class="homelink" href="/{back}">← Back to the home screen</a>' +
           (f'<p class="lede">Left out, not finished: {", ".join(report.esc(n) for n in skipped)}</p>' if skipped else ""))
    script = """<script>
(() => {
  const TOKEN = "%s", RUNS = %s, box = document.getElementById("reviewBox");
  if (!box) return;
  const note = document.getElementById("reviewNote"), btn = document.getElementById("reviewBtn");
  async function poll() {
    const d = await (await fetch("/api/review?runs=" + RUNS.join(","), { cache: "no-store" })).json(), st = d.status;
    if (st && st.state === "writing") { btn.style.display = "none";
      note.textContent = `✍ Writing… ${st.done} of ${st.of} done. It takes a minute or two; the page fills in by itself.`; return setTimeout(poll, 3000); }
    if (st && st.state === "done") return location.reload();
    const what = `${d.missing.length} model review${d.missing.length === 1 ? "" : "s"}` + (d.verdict ? (d.missing.length ? " and" : "") + " the verdict comparing them" : "");
    note.innerHTML = (st && st.state === "error" ? `⚠ It stopped: ${st.error}<br>` : "") +
      `Not written yet: ${what.replace(/^0 model reviews and /, "")}. ${d.model.split("/").pop()} would write it for about <b>$${d.cost.toFixed(2)}</b>. It's saved, so it's paid only once.`;
    btn.textContent = `✍ Write it (about $${d.cost.toFixed(2)})`; btn.style.display = "inline-block"; btn.disabled = false;
  }
  btn.onclick = async () => { btn.disabled = true;
    await fetch("/api/review", { method: "POST", headers: { "Content-Type": "application/json", "X-OneAcre-Token": TOKEN }, body: JSON.stringify({ runs: RUNS }) });
    poll(); };
  poll();
})();
</script>""" % (TOKEN, json.dumps([f.name for f in folders]))
    return page.replace("<main>", "<main>" + top, 1).replace("</body>", script + "</body>", 1).encode("utf-8")


class Handler(viewer.LiveHandler):
    home = True                                               # viewer pages get a button back to this screen

    def do_GET(self):
        if not _local_host(self):
            return self.send_error(403)
        url = urlparse(self.path)
        path, q = url.path, parse_qs(url.query)
        if path in ("/", "/index.html"):
            return self.send(PAGE.read_bytes().replace(b"__TOKEN__", TOKEN.encode()), "text/html; charset=utf-8")
        if path == "/api/runs":
            return self.send(json.dumps({"runs": runs(), "launches": launches(), "now": time.time()}).encode("utf-8"), "application/json")
        if path == "/api/setup":
            return self.json(setup())
        if path == "/api/seeds":
            seeds = [int(x) for x in q.get("seeds", ["1,2,3"])[0].split(",") if x.strip().isdigit()][:20]
            weeks = int(q.get("weeks", ["156"])[0])
            return self.json(seed_overviews(seeds, max(1, min(156, weeks)), q.get("custom", ["0"])[0] == "1"))
        if path == "/report":
            return self.send(report_page(q.get("runs", [""])[0].split(",")), "text/html; charset=utf-8")
        if path == "/api/review":
            return self.json(review_status(_finished(q.get("runs", [""])[0].split(","))))
        m = re.match(r"^/view/([\w.\-]+)/?$", path)
        if m:
            folder = RUNS / m.group(1)
            if not (folder / "log.jsonl").exists():
                if (folder / SUMMARY).exists():
                    return self.send(NO_LOG, "text/html; charset=utf-8")
                return self.send_error(404)
            if not (folder / "summary.json").exists():              # not finished: the live view instead
                return self.redirect(f"/run/{m.group(1)}/")
            return self.send(_viewer_page(folder), "text/html; charset=utf-8")
        if path == "/mosaic":
            batch = q.get("run", [None])[0]
            all_runs = runs()
            pick = next((r["batch"] for r in all_runs if r["run"] == batch), None) or next(
                (r["batch"] for r in all_runs if r["status"] == "live"), None)
            names = sorted((r["run"] for r in all_runs if pick and r["batch"] == pick), key=lambda n: n.rsplit("-s", 1)[-1])
            page = viewer.MOSAIC.replace("__RUNS__", json.dumps(names)).replace(
                "<header>", '<header><a href="/" style="color:#f6eedb;text-decoration:none;opacity:.8">⌂ Home</a>')
            return self.send(page.encode("utf-8"), "text/html; charset=utf-8")
        return super().do_GET()


def _local_host(handler):
    """True if the request was addressed to this computer by name (127.0.0.1 or localhost)."""
    host = (handler.headers.get("Host") or "").rsplit(":", 1)[0].strip("[]").lower()
    return host in ("127.0.0.1", "localhost", "::1")


def _post(self):
    if not _local_host(self) or self.headers.get("X-OneAcre-Token") != TOKEN:              # only the home page itself may change things
        return self.send_error(403)
    try:
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
    except ValueError:
        return self.send_error(400)
    path = urlparse(self.path).path
    if path == "/api/settings":
        return self.json({"changes": settings.save(body), "settings": settings.current()})
    if path == "/api/settings/reset":
        settings.reset()
        return self.json({"changes": {}, "settings": settings.current()})
    if path == "/api/start":
        return self.json(start(body))
    if path == "/api/key":
        from oneacre.ai import keys
        err = keys.save(load_config(), str(body.get("env", "")), str(body.get("value", "")))
        return self.json({"ok": not err, "error": err})
    if path == "/api/resume":
        return self.json(resume(body))
    if path == "/api/review":
        folders = _finished(body.get("runs", []))
        return self.json(review.write(folders) if folders else {"state": "error", "error": "No finished runs picked."})
    self.send_error(404)


Handler.do_POST = _post
Handler.json = lambda self, obj: self.send(json.dumps(obj).encode("utf-8"), "application/json")


def serve(port=8765, open_browser=True):
    threading.Thread(target=runs, daemon=True).start()               # read every run once now, so the page opens quickly
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)        # only this computer can see it
    url = f"http://127.0.0.1:{port}/"
    print(f"One Acre home screen at {url}  (Ctrl+C to stop)")
    if open_browser:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
