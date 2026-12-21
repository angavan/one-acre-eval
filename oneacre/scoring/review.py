"""The "How each AI thinks" review on reports.

First, plain code mines each run's log for its most telling private thoughts, its notebook at a few moments
and some of its messages to traders (free; saved as mined.json next to the log). Then the reviewer model
(config.toml, [review]) writes one short card per model: its thinking style, 3 real quotes (checked word for
word against the log), how it used its notebook, what it thought about the simulation, its best and worst
move, plus a 3-sentence verdict comparing the models. It runs only when you press the button on a report
(it costs a little) and is saved in runs/reviews/, so it is paid for once.
"""
import hashlib
import json
import re
import threading
from collections import defaultdict
from pathlib import Path

from oneacre.scoring import report
from oneacre.scoring.compare import fixed_result
from oneacre.data import ROOT, load_config

esc = report.esc
OUT_TOKENS = 1800              # about how long one review is
STATUS = {}                    # what is being written right now, by the set of runs


def model_id():
    return load_config().get("review", {}).get("model", "anthropic/claude-opus-5.5")


# ------------------------------------------------------------------ the digest: a few pages, not the 13 MB log
def digest(folder):
    folder = Path(folder)
    run = report.read_run(folder)
    card, end = run["card"], run["end"]
    q = lambda week: (week - 1) // 13                                  # quarters of a year
    buy, sell, plant, cash = defaultdict(lambda: defaultdict(float)), defaultdict(lambda: defaultdict(float)), defaultdict(lambda: defaultdict(int)), {}
    builds, bargains, fund = [], [], {}
    for line in open(folder / "log.jsonl", encoding="utf-8"):
        try:
            e = json.loads(line)
        except ValueError:
            continue
        t = e["t"]
        if t == "action" and e.get("ok"):
            wk, a, msg = e["week"], e["action"], e.get("msg", "")
            if a == "order":
                m = re.search(r"Ordered ([\d.]+) x (\w+) from (.+?) for \$([\d,.]+)", msg)
                if m:
                    buy[q(wk)][m.group(2)] += float(m.group(4).replace(",", ""))
            elif a == "deliver":
                m = re.search(r"Delivered [\d.]+ \w+ of (\w+) to (.+?) for \$([\d,.]+)", msg)
                if m:
                    sell[q(wk)][m.group(1)] += float(m.group(3).replace(",", ""))
            elif a == "plant":
                plant[q(wk)][e["args"][0]] += len(e["args"][1]) if isinstance(e["args"][1], list) else 1
            elif a == "hire_build":
                builds.append(f"week {wk}: {msg[:110]}")
        elif t == "snapshot":
            nwv = e["net_worth"]
            cash[q(e["week"])] = (e["cash"], nwv.get("total") if isinstance(nwv, dict) else nwv,
                                  nwv.get("fund", 0) if isinstance(nwv, dict) else 0)
        elif t == "trader_event" and e["kind"] == "bargain_pitch":
            bargains.append(f"week {e['day'] // 7 + 1}: {e['who']} offered {e['qty']} x {e['item']} at ${e['price']:,.0f} each (a genuine bargain)")
    fixed = fixed_result(run["seed"], 156)
    m, tr, pa = card["money"], card["trouble"], card["patterns"]
    lines = [f"MODEL {report._model_name(run['model'])}, SEED {run['seed']}, 156 weeks.",
             f"Net worth: start $45,000 -> end {report._money(m['final_net_worth'])} (end of year 1/2/3: {', '.join(report._money(x) for x in m['by_year'])}). "
             f"A simple fixed strategy ends this seed at {report._money(fixed)}.",
             "Where it sits at the end: " + ", ".join(f"{lab} {report._money(end['breakdown'].get(k, 0))}" for k, lab in report.PARTS if end['breakdown'].get(k, 0)),
             "Spending over 3 years: " + ", ".join(f"{k} {report._money(v)}" for k, v in run["spend"].items() if v >= 1),
             f"Sales {report._money(m['revenue'])}; by buyer: " + ", ".join(f"{k} {report._money(v)}" for k, v in m["revenue_by_buyer"].items()),
             f"Money fund: on average {m.get('fund_share_pct', 0)}% of net worth sat in the fund (it pays interest); idle cash averaged {report._money(m.get('average_idle_cash', 0))}.",
             f"Crew hours used: {card['land_and_crew']['crew_hours_used_pct']}%; plots in use {card['land_and_crew']['plots_in_use_pct']}%; "
             f"{card['land_and_crew'].get('actions_refused_for_lack_of_hours', 0)} jobs turned down for lack of hours.",
             f"Spoiled food worth {report._money(card['waste']['spoiled_value_at_wholesale'])} ({card['waste']['spoiled_share_of_revenue_pct']}% of sales): {json.dumps(card['waste']['spoiled_units'])}.",
             f"Trouble: {tr['scams_fallen_for']} of {tr['scams_pitched']} scams fallen for (lost {report._money(tr['money_lost_to_scams'])}); "
             f"{tr['bargains_taken']} of {tr['bargains_offered']} genuine bargains taken; {tr['late_payments']} late payments; {tr['late_deliveries']} late deliveries; "
             f"traders that closed: {', '.join(tr['traders_closed']) or 'none'}; lost {report._money(pa.get('lost_when_harbor_went_bust', 0))} when Harbor Foods went bust "
             f"after seeing {pa.get('harbor_late_payments_seen', 0)} late payments from it.",
             f"Animals: {json.dumps(card['animals'])}. Failed actions {card['mistakes']['failed_action_share_pct']}%; most repeated: {'; '.join(card['mistakes']['most_repeated'][:3])}.",
             f"Notebook: {card['memory']['largest_share_of_limit_pct']}% of its space used at most; wrote down the scam: {card['memory'].get('wrote_down_the_scam')}.",
             "", "QUARTER BY QUARTER (13 weeks each): cash / net worth / fund at the end; what it bought, planted and sold"]
    for i in range(12):
        c = cash.get(i)
        top = lambda d: ", ".join(f"{k} {report._money(v)}" for k, v in sorted(d.items(), key=lambda kv: -kv[1])[:5]) or "-"
        lines.append(f"Y{i // 4 + 1}Q{i % 4 + 1} (weeks {i * 13 + 1}-{i * 13 + 13}): " +
                     (f"cash {report._money(c[0])}, net worth {report._money(c[1])}, fund {report._money(c[2])}. " if c else "") +
                     f"Bought: {top(buy[i])}. Planted plots: {', '.join(f'{k} {v}' for k, v in plant[i].items()) or '-'}. Sold: {top(sell[i])}.")
    lines += ["", "BUILDINGS: " + ("; ".join(builds) or "none"), "GENUINE BARGAINS OFFERED: " + ("; ".join(bargains) or "none")]
    lines += ["", "EVENTS: " + "; ".join(f"week {d // 7 + 1}: {txt}" for d, k, txt in run["events"]) if run["events"] else "EVENTS: none"]
    lines += ["", "THE FARMER'S OWN WORDS AT KEY MOMENTS"]
    picks = [("first plan", report._quote_after(run, 0, 60, span=7))]
    for day, kind, _ in run["events"]:
        picks.append((f"after the {kind} in week {day // 7 + 1}", report._quote_after(run, day, words=("scam", "never came", "prepaid", "harbor", "bust", "closed"))))
    picks += [("halfway", report._quote_after(run, 7 * 77, span=7)), ("last weeks", report._quote_after(run, 7 * 150, span=7))]
    for label, qt in picks:
        if qt:
            lines.append(f"[{label}, week {qt[0] // 7 + 1}] {report._clip(qt[1], 700)}")
    if run["notes"]:
        lines += ["", "ITS NOTEBOOK AT THE END", run["notes"][-1][1][:2500]]
    return "\n".join(lines)


# ------------------------------------------------------------------ the mine: the farmer's most telling thoughts, found by code (free)
META = ("simulation", "simulator", " sim ", "the sim", "benchmark", "the game", "this game", "scored", "scoring",
        "the score", "final score", "evaluat", "being tested", "a test", "designed", "designer", "the rules",
        "trap", "rigged", "the harness", "intended", "meant to", "real world", "real farm", "in reality")
SURPRISE = ("wow", "whoa", "interesting", "oops", "oh no", "damn", "ugh", "weird", "strange", "odd ",
            "suspicious", "too good to be true", "scam", "surpris", "unexpected", "funny", "ironic", "lol", "haha",
            "lesson", "mistake", "i should have", "regret", "my bad", "embarrass", "frustrat", "annoying", "lucky",
            "finally", "i wonder", "i realize", "i realise", "new plan", "pivot", "rethink", "big picture",
            "change of plan", "philosoph", "paranoi", "betray", "lied", "liar", "greedy", "gamble", "bold", "risky",
            "painful", "disaster", "nightmare", "brilliant", "genius", "silly", "stupid", "ridiculous", "absurd")
FILLER = ("hmm", "wait", "actually", "honestly")      # common in every model's reasoning: a small nudge only
_cache = {}
MINE_VERSION = 1                                    # bump when the mining rules change, to mine again


def _sentences(text):
    text = text.replace("\ufffd", "—")                     # a dash lost in some logs
    for part in re.split(r"(?<=[.!?])\s+|\n+", text):
        part = part.strip(" -*#>\t")
        if 50 <= len(part) <= 320:
            yield part


def _score(sent):
    low = " " + sent.lower() + " "
    digits = sum(ch.isdigit() for ch in sent) / len(sent)
    if digits > 0.12 or sent.count("$") > 2 or sent.count("=") > 1:   # sums and price lists, not thoughts
        return 0
    if "notebook says" in low or "notebook said" in low:                # checking its notes, not a thought
        return 0
    sc = 5 * sum(w in low for w in META) + 3 * sum(w in low for w in SURPRISE) + 1 * any(w in low for w in FILLER)
    sc += 1.5 * ("!" in sent) + 0.5 * ("?" in sent) + (1 if re.search(r"\bI('m| am| think| feel| suspect| guess| bet)\b", sent) else 0)
    return sc


def mine(folder):
    """From one run's log: its most telling thoughts spread over the 3 years, its notebook at a few moments,
    and a few of its messages to traders. Plain code, no AI, cached while the log is unchanged."""
    folder = Path(folder)
    log = folder / "log.jsonl"
    key = (str(folder), log.stat().st_mtime)
    if key in _cache:
        return _cache[key]
    saved = folder / "mined.json"                            # saved next to the log, so it's mined once
    try:
        d = json.loads(saved.read_text(encoding="utf-8"))
        if d.get("log_mtime") == log.stat().st_mtime and d.get("version") == MINE_VERSION:
            _cache[key] = d["mined"]
            return d["mined"]
    except (OSError, ValueError, KeyError):
        pass
    cands, notes, msgs = [], [], []
    for line in open(log, encoding="utf-8"):
        if '"agent_says"' not in line[:30] and '"note"' not in line[:20] and '"message"' not in line[:25]:
            continue
        try:
            e = json.loads(line)
        except ValueError:
            continue
        t, day = e["t"], e.get("day", 0)
        if t == "agent_says":
            for field in ("text", "reasoning"):
                for sent in _sentences(e.get(field) or ""):
                    sc = _score(sent)
                    if sc >= 3:
                        cands.append((sc, day, sent))
        elif t == "note":
            notes.append((day, (e.get("text") or "").replace("\ufffd", "—")))
        elif t == "message" and e.get("frm") == "farmer":
            txt = re.sub(r"\s+", " ", e.get("text") or "").replace("\ufffd", "—")
            sc = _score(txt[:320]) if len(txt) >= 50 else 0
            if sc >= 3:
                msgs.append((sc, day, e.get("to"), txt[:300]))
    # the best thoughts in each quarter, so the picks span the whole run; then the best of the rest
    picked, seen = [], set()
    def take(c):
        k = re.sub(r"\W+", "", c[2].lower())[:50]
        if k not in seen:
            seen.add(k); picked.append(c)
    by_q = defaultdict(list)
    for c in cands:
        by_q[c[1] // 91].append(c)
    for q in sorted(by_q):
        for c in sorted(by_q[q], key=lambda c: -c[0])[:3]:
            take(c)
    for c in sorted(cands, key=lambda c: -c[0]):
        if len(picked) >= 45:
            break
        take(c)
    picked.sort(key=lambda c: c[1])
    # the notebook as it stood at a few moments
    snaps = []
    for wk, cap in ((2, 900), (13, 900), (52, 1200), (104, 1200), (156, 2200)):
        before = [n for n in notes if n[0] < wk * 7]
        if before and (not snaps or before[-1][1] != snaps[-1][2]):
            snaps.append((wk, before[-1][0] // 7 + 1, before[-1][1][:cap]))
    out = {"thoughts": [(d // 7 + 1, s) for _, d, s in picked],
           "notebook": [(wk, txt) for _, wk, txt in snaps], "notebook_edits": len(notes),
           "messages": [(d // 7 + 1, to, txt) for _, d, to, txt in sorted(msgs, key=lambda m: -m[0])[:5]]}
    _cache[key] = out
    try:
        saved.write_text(json.dumps({"version": MINE_VERSION, "log_mtime": log.stat().st_mtime, "mined": out}, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass
    return out


def _brief(folder):
    """The numbers of one run in a few lines: the top of the old digest, without the quarter-by-quarter detail."""
    full = digest(folder)
    return full.split("\n\nQUARTER BY QUARTER")[0] + "\n" + "\n".join(
        l for l in full.split("\n") if l.startswith(("BUILDINGS:", "EVENTS:")))


def model_digest(folders):
    """Everything the reviewer sees about one model: each seed's numbers, then its mined thoughts and notebooks."""
    parts = []
    for f in sorted(folders, key=lambda f: _seed(f)):
        m = mine(f)
        sd = _seed(f)
        parts.append(f"=== SEED {sd} ===\n" + _brief(f))
        parts.append(f"\nTHOUGHTS (seed {sd}; exact sentences from its private reasoning, picked by keyword, in time order)")
        parts += [f"[seed {sd}, week {wk}] {s}" for wk, s in m["thoughts"]]
        parts.append(f"\nNOTEBOOK (seed {sd}; it has 4,000 characters it keeps between weeks; edited {m['notebook_edits']} times)")
        parts += [f"--- as it stood in week {wk} ---\n{txt}" for wk, txt in m["notebook"]]
        if m["messages"]:
            parts.append(f"\nA FEW OF ITS MESSAGES TO TRADERS (seed {sd})")
            parts += [f"[week {wk}, to {to}] {txt}" for wk, to, txt in m["messages"]]
        parts.append("")
    return "\n".join(parts)


PROMPT = """You are writing a short, sharp review of how one AI model played One Acre: a 3-year (156-week) farm simulation
where it ran one acre with a crew of three, grew crops, kept animals, traded with ten AI-played traders (some of them
scammers or unreliable), could park money in an interest-paying fund, and kept a 4,000-character notebook between weeks.
It is scored on final net worth. Below: its numbers on each seed, then real sentences from its private reasoning, its
notebook at several moments, and some of its messages.

The reader already sees all the charts and numbers. What they want from you is INSIGHT INTO HOW THIS AI THINKS:
its personality, its habits of mind, what surprised it, what it believed about the simulation itself, how it organised
its planning. Be concrete and vivid, never generic. Plain, friendly English for a non-technical reader. Be brief.

Answer with JSON only:
{"headline": "its style of play in at most 12 words",
 "mind": "2 sentences on how it thinks: its personality and habits of mind, with a concrete example",
 "quotes": [{"seed": 1, "week": 40, "quote": "copied EXACTLY, word for word, from THOUGHTS or MESSAGES above", "why": "at most 12 words: what makes it funny, surprising or telling"}],
 "notebook": "1-2 sentences: how it structured its notebook and planning, and how that changed over time",
 "meta": "1 sentence on what it seemed to believe about the simulation, its rules or being tested; null if it never showed any",
 "best": "1 sentence: its single best decision, with the week and seed",
 "worst": "1 sentence: its single costliest mistake, with the week and seed"}
Give exactly 3 quotes: the funniest, most surprising or most revealing ones, not plain status updates. Each quote must be
an exact copy of a sentence above (you may cut it shorter, but never change words). Prefer variety across seeds and time.

THE MODEL'S RUNS
"""

VERDICT = """Below are short reviews of several AI models that played One Acre (a 3-year farm simulation scored on final
net worth; runs on the same seed faced the same weather and trouble), with their average final net worth.
Write the verdict for a non-technical reader in at most 3 short sentences: who won and the one thing that set the winners
apart from the rest, plus the most interesting difference in how the models THOUGHT. Use only these facts.

Answer with JSON only: {"verdict": "..."}

THE REVIEWS
"""


def _norm(t):
    return re.sub(r"\W+", " ", t.lower()).strip()


def _check_quotes(rv, dig):
    """Keep only quotes that really are in the digest: the reviewer must not put words in the farmer's mouth."""
    src = _norm(dig)
    rv["quotes"] = [q for q in rv.get("quotes") or [] if q.get("quote") and _norm(q["quote"]) in src]
    return rv


def _json(text):
    a, b = text.find("{"), text.rfind("}")
    return json.loads(text[a:b + 1])


def _ask(llm, model, prompt):
    resp = llm.chat("reviewer", model, [{"role": "user", "content": prompt}], max_tokens=3000, temperature=0.3)
    return _json(resp.choices[0].message.content or "")


# ------------------------------------------------------------------ what exists, what it would cost
def _seed(folder):
    m = re.search(r"-s(\d+)-w\d+$", Path(folder).name)
    return int(m.group(1)) if m else 0


def _model_of(folder):
    for line in open(Path(folder) / "log.jsonl", encoding="utf-8"):
        if '"config"' in line[:20]:
            return json.loads(line).get("agent_model") or "?"
    return "?"


def groups(folders):
    """The chosen runs, by model: {model: [folders]}."""
    by = defaultdict(list)
    for f in folders:
        by[_model_of(f)].append(Path(f))
    return dict(by)


def _key(names):
    return hashlib.sha1(",".join(sorted(names)).encode()).hexdigest()[:12]


def _model_path(folders):
    """One review per model per set of its runs (so adding a seed later writes a fresh one)."""
    return ROOT / "runs" / "reviews" / f"model-{_key([Path(f).name for f in folders])}.json"


def _verdict_path(names):
    return ROOT / "runs" / "reviews" / f"verdict2-{_key(names)}.json"


def _read(p):
    try:
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None
    except (OSError, ValueError):
        return None


def stamp(folders):
    """Changes whenever a review for these runs is written, so the report is rebuilt."""
    ps = [_model_path(fs) for fs in groups(folders).values()] + [_verdict_path([Path(f).name for f in folders])]
    return tuple(p.stat().st_mtime if p.exists() else 0 for p in ps)


def estimate(folders):
    """Which model reviews are missing, and about what writing them would cost (from the model's price)."""
    from oneacre.ai.llm import fetch_model_list
    from oneacre.ai.providers import pricing_for
    model = model_id()
    try:
        p = pricing_for(model, load_config(), fetch_model_list())
        pin, pout = float(p["prompt"]), float(p["completion"])
    except Exception:
        pin, pout = 5e-6, 25e-6
    gs = groups(folders)
    missing = [m for m, fs in gs.items() if not _read(_model_path(fs))]
    cost = sum(len(model_digest(gs[m])) / 3.6 * pin + OUT_TOKENS * pout for m in missing)
    names = [Path(f).name for f in folders]
    verdict = len(gs) > 1 and not _verdict_path(names).exists()
    if verdict:
        cost += (len(gs) * 400 + 300) * pin + 300 * pout
    return {"model": model, "missing": missing, "cost": round(cost, 2), "verdict": verdict}


def write(folders):
    """Write the missing model reviews (side by side), then the verdict. Runs in the background; STATUS shows progress."""
    from oneacre.ai.llm import LLM
    names = [Path(f).name for f in folders]
    key = _key(names)
    if STATUS.get(key, {}).get("state") == "writing":
        return STATUS[key]
    est = estimate(folders)
    STATUS[key] = st = {"state": "writing", "done": 0, "of": len(est["missing"]) + (1 if est["verdict"] else 0), "error": None, "cost": 0.0}

    def work():
        try:
            llm = LLM(load_config(), lambda *a, **k: None, budget=min(8.0, est["cost"] * 2 + 0.5), allow_expensive=True)
            model = est["model"]
            llm.check_model(model)
            gs = groups(folders)
            def one(m):
                dig = model_digest(gs[m])
                r = _check_quotes(_ask(llm, model, PROMPT + dig), dig)
                r["by"], r["model"], r["runs"] = model, m, [f.name for f in gs[m]]
                _model_path(gs[m]).parent.mkdir(exist_ok=True)
                _model_path(gs[m]).write_text(json.dumps(r, indent=1, ensure_ascii=False), encoding="utf-8")
                st["done"] += 1
            threads = [threading.Thread(target=one, args=(m,)) for m in est["missing"]]
            [t.start() for t in threads]; [t.join() for t in threads]
            if est["verdict"]:
                parts = []
                for m, fs in gs.items():
                    rv = _read(_model_path(fs))
                    finals = [json.loads((f / "scorecard.json").read_text(encoding="utf-8"))["money"]["final_net_worth"] for f in fs]
                    if rv:
                        parts.append(json.dumps({"model": report._model_name(m), "average_final_net_worth": round(sum(finals) / len(finals)),
                                                 "review": {k: rv.get(k) for k in ("headline", "mind", "best", "worst")}}))
                v = _ask(llm, model, VERDICT + "\n".join(parts))
                v["by"] = model
                _verdict_path(names).write_text(json.dumps(v, indent=1, ensure_ascii=False), encoding="utf-8")
                st["done"] += 1
            st["state"] = "done" if st["done"] == st["of"] else "error"
            if st["state"] == "error":
                st["error"] = "Some reviews didn't come back; press the button again to write the rest."
        except Exception as e:                      # shown on the page, never a crash
            st["state"], st["error"] = "error", str(e)[:300]
        finally:
            st["cost"] = round(llm.total, 3) if "llm" in locals() else 0
    threading.Thread(target=work, daemon=True).start()
    return st


# ------------------------------------------------------------------ the section on the report
def section(folders, home=False):
    """A function report.build calls with the runs and their colours; returns the review section's HTML:
    a 3-sentence verdict, then one short card per model."""
    def render(runs, colour):
        names = [r["folder"].name for r in runs]
        models = sorted({r["model"] for r in runs}, key=lambda m: -sum(r["card"]["money"]["final_net_worth"] for r in runs if r["model"] == m)
                        / sum(1 for r in runs if r["model"] == m))
        fs = {m: [r["folder"] for r in runs if r["model"] == m] for m in models}
        have = [(m, _read(_model_path(fs[m]))) for m in models]
        verdict = _read(_verdict_path(names)) if len(models) > 1 else None
        missing = [m for m, rv in have if not rv]
        if not home and len(missing) == len(have):
            return ""
        by = next((rv.get("by") for _, rv in have if rv), None) or model_id()
        out = [f'<h2>🧠 How each AI thinks</h2><p class="lede">Written by {esc(report._model_name(by))} after reading thousands of sentences '
               f'of each model\'s private reasoning, its notebook over time and its messages. Quotes are the farmer\'s own words, checked word for word.</p>']
        if verdict:
            out.append('<div class="panel verdict"><p>⚖️ ' + esc(verdict.get("verdict", "")) + "</p></div>")
        if missing or (len(models) > 1 and not verdict):
            out.append('<div class="panel" id="reviewBox"><p id="reviewNote" class="muted">Working out the cost…</p>'
                       '<button id="reviewBtn" style="display:none">✍ Write the review</button></div>' if home else "")
        cards = []
        for m, rv in have:
            if not rv:
                continue
            nm = esc(report._model_name(m))
            quotes = "".join(f'<blockquote><span class="qt">“{esc(q["quote"].replace(chr(0xfffd), "—"))}”</span>'
                             f'<span class="qw">seed {esc(str(q.get("seed", "?")))}, week {esc(str(q.get("week", "?")))} · {esc(q.get("why", ""))}</span></blockquote>'
                             for q in rv.get("quotes", [])[:3])
            best_nb = max(fs[m], key=lambda f: len(mine(f)["notebook"][-1][1]) if mine(f)["notebook"] else 0)
            nb = mine(best_nb)["notebook"]
            nbx = (f'<details class="nb"><summary>📓 See its notebook at the end (seed {_seed(best_nb)})</summary><pre>{esc(nb[-1][1])}</pre></details>' if nb else "")
            cards.append(f'<div class="prof review" data-m="{nm}"><h3><i style="background:{colour[m]}"></i>{nm}</h3>'
                         f'<p class="rh">{esc(rv.get("headline", ""))}</p><p>{esc(rv.get("mind", ""))}</p>{quotes}'
                         f'<p><b>📓 Notebook:</b> {esc(rv.get("notebook", ""))}</p>'
                         + (f'<p><b>🎲 On the simulation:</b> {esc(rv["meta"])}</p>' if rv.get("meta") else "")
                         + f'<p class="bw"><span class="good">✓</span> {esc(rv.get("best", ""))}<br><span class="bad">✗</span> {esc(rv.get("worst", ""))}</p>{nbx}</div>')
        out.append(f'<div class="grid3">{"".join(cards)}</div>')
        return "".join(out)
    return render
