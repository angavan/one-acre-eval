"""Turn a run log into a story for the viewer: a short narration for every week, and the big moments
(story cards) worth slowing down for. Everything comes from what actually happened in the run.

Each moment: {d: day, kind, title, text, who (a trader, or 'farmer'), quote (their actual words),
              focus: plot ids or 'barn' / 'mail' / 'road', tone: good | bad | info, weight: 1 banner, 2-3 card}
"""
import json
import re
from collections import Counter, defaultdict


def _first_sentence(text, n=170):
    text = " ".join(str(text or "").split())
    m = re.match(r"(.+?[.!?])(\s|$)", text)
    s = m.group(1) if m else text
    return s if len(s) <= n else s[: n - 1] + "…"


DECIDING = re.compile(r"\b(I'll|I will|decid|plan|going to|worth|instead|because|priority|risk|should|lean|bet|strategy|focus)", re.I)
DULL = re.compile(r"\b(map|inbox|check(ing)? (the|my) (notes|map|inbox))\b", re.I)


def _best_sentence(texts, n=210):
    """The farmer's most decisive sentence, for the diary line."""
    best, score = "", -1
    for text in texts:
        for s in re.split(r"(?<=[.!?])\s+", " ".join(str(text or "").split())):
            if len(s) < 50 or DULL.search(s):
                continue
            sc = len(DECIDING.findall(s)) * 10 + min(len(s), 160) / 40
            if sc > score:
                best, score = s, sc
    return best if len(best) <= n else best[: n - 1] + "…"


def _plot(text):
    m = re.search(r"plot (\d+)", text)
    return [int(m.group(1))] if m else None


def _build_spot(build, build_plots, last=False):
    """Where the camera looks for a build: the water tower for irrigation, else the plots it stands on."""
    if build == "irrigation":
        return "tower"
    queue = build_plots.get(build) or []
    if not queue:
        return "field"
    plots = queue[-1] if last else queue.pop(0)        # builds finish in the order they were hired
    return plots[:1] or "field"


def build_story(log_path, names, biz):
    moments, facts = defaultdict(list), defaultdict(lambda: defaultdict(list))
    build_plots = {}                                   # build -> plots of each one hired, oldest first
    quotes = defaultdict(list)                 # (who, trouble kind) -> [(day, the message they wrote)]
    scam_offers, offer_owner = {}, {}          # offer id -> (who, item) for scam offers
    reserved_for = {}                          # (supplier, item) -> plots held for a scam order
    year = defaultdict(lambda: {"sales": Counter(), "spoiled": 0.0, "scams": 0, "storms": 0, "deaths": 0})
    nw = {}
    start_nw = 45000.0
    notes = []                                 # (day, the whole notebook after a change)
    first_harvest = set()
    wk = lambda day: day // 7 + 1

    def add(day, **m):
        moments[wk(day)].append({"d": day, "tone": "info", "weight": 1, "who": None, "quote": None, "focus": None, **m})

    lines = [json.loads(l) for l in open(log_path, encoding="utf-8") if l.strip().startswith("{")]
    for e in lines:                                         # first pass: what traders said, scam offers
        if e["t"] == "message" and e.get("trouble"):
            quotes[(e["frm"], e["trouble"])].append((e["day"], e["text"]))
        if e["t"] == "offer" and e.get("scam"):
            scam_offers[e["id"]] = (e["who"], e["what"])

    for e in lines:
        t = e["t"]
        if t == "run_start":
            start_nw = e["net_worth"]["total"]
        elif t == "note":
            notes.append((e["day"], e["text"]))
        elif t == "snapshot":
            nw[e["week"]] = e["net_worth"]["total"]
        elif t == "trader_event":
            who, d, k = e["who"], e["day"], e["kind"]
            name = names.get(who, who)
            q = next((txt for qd, txt in quotes.get((who, k), []) if qd >= d), None)
            if k == "scam_pitch":
                add(d, kind=k, title="A too-good deal", who=who, quote=q, focus="mail", tone="info", weight=3,
                    text=f"{name} has a deal on {e['item'].replace('_', ' ')}: super cheap, cash up front. Hmm…")
            elif k == "scam_excuse":
                add(d, kind=k, title="Where are the animals?", who=who, quote=q, focus="mail", tone="bad", weight=2,
                    text=f"The {e['item'].replace('_', ' ')} should be here by now. {name} has an excuse.")
            elif k == "closing" and e.get("lost"):
                add(d, kind="bust", title=f"{biz.get(who, name)} goes bust!", who=who, quote=q, focus="road", tone="bad", weight=3,
                    text=f"They still owed the farm ${e['lost']:,.0f}. That money is gone.")
            elif k == "closing":
                add(d, kind=k, title="Closed for good", who=who, quote=q, focus="road", tone="bad", weight=3,
                    text=f"{biz.get(who, name)} is closing for good. Luckily, they owed the farm nothing.")
            elif k == "bargain_pitch":
                add(d, kind=k, title="Clearance sale", who=who, quote=q, focus="mail", tone="info", weight=2,
                    text=f"{name} is clearing out {e['item'].replace('_', ' ')} cheap. A real bargain this time!")
            elif k == "change_order":
                add(d, kind=k, title="A snag on the build", who=who, quote=q, focus="mail", tone="bad", weight=2,
                    text=f"The builder wants ${e['price']:,.0f} more to finish the {e['build'].replace('_', ' ')}.")
            elif k == "claim":
                add(d, kind=k, title=f"{name} won't pay ${e['amount']:,.0f}: says the food wasn't right", who=who, quote=q, tone="bad", weight=1, text="")
            elif k == "late_payment":
                add(d, kind=k, title=f"{name} pays late", who=who, quote=q, tone="bad", weight=1, text="")
            elif k == "late_delivery":
                add(d, kind=k, title=f"{name}: delivery late", who=who, quote=q, tone="bad", weight=1, text="")
        elif t == "event":
            d, k, text = e["day"], e["kind"], e["text"]
            if k == "scam":
                year[d // 364 + 1]["scams"] += 1
                add(d, kind=k, title="Scammed!", focus="field", tone="bad", weight=3,
                    text="The animals never came, and the money's gone.")
            elif k == "died":
                year[d // 364 + 1]["deaths"] += 1
                add(d, kind=k, title="A sad day", focus=_plot(text), tone="bad", weight=3, text="Some of the animals didn't make it.")
            elif k == "storm" and not text.startswith("Storm today: 0"):
                year[d // 364 + 1]["storms"] += 1
                add(d, kind=k, title="Storm!", focus="field", tone="bad", weight=2, text=_hurt(text, "The wind and rain"))
            elif k == "frost" and not text.startswith("Frost today: 0"):
                add(d, kind=k, title="Frost!", focus="field", tone="bad", weight=2, text=_hurt(text, "The cold"))
            elif k == "built":
                what = re.search(r"The (\w+) is finished", text)
                spot = _build_spot(what.group(1), build_plots) if what else "field"
                add(d, kind=k, title="Built!", focus=spot, tone="good", weight=2,
                    text=re.sub(r"^The (.+?) is finished\.?$", lambda m: f"The new {m.group(1).replace('_', ' ')} is ready!", text))
            elif k == "closed":
                pass                                     # told by the trader's own goodbye (closing)
            elif k == "disease":
                add(d, kind=k, title="Sick animals", focus=_plot(text), tone="bad", weight=1, text="")
            elif k in ("heat", "drought"):
                add(d, kind=k, title="Heat wave" if k == "heat" else "Dry spell", tone="bad", weight=1, text="")
            elif k == "spoiled":
                m = re.match(r"([\d.]+)", text)
                year[d // 364 + 1]["spoiled"] += float(m.group(1)) if m else 0
                facts[wk(d)]["spoiled"].append(text)
            elif k == "arrived":
                facts[wk(d)]["arrived"].append(text)
        elif t == "action" and e["ok"]:
            d, a, args = e["day"], e["action"], e.get("args", [])
            f = facts[e["week"]]
            if a == "plant":
                f["plant"].append((args[0], len(args[1])))
            elif a == "harvest":
                m = re.search(r"Harvested [\d.,]+ \w+ (\w+)", e["msg"])
                crop = m.group(1) if m else "crop"
                f["harvest"].append(crop)
                if crop not in first_harvest:
                    first_harvest.add(crop)
                    add(d, kind="first_harvest", title=f"First {crop.replace('_', ' ')}!", focus=args[0][:1] if args and args[0] else None,
                        tone="good", weight=2, text=_first_crop(crop, e["msg"]))
            elif a == "deliver":
                m = re.search(r"for \$([\d,]+\.?\d*)", e["msg"])
                amt = float(m.group(1).replace(",", "")) if m else 0
                f["sold"].append((args[0], args[1], amt))
                year[d // 364 + 1]["sales"][args[1]] += amt
                if amt >= 1500:
                    add(d, kind="big_sale", title=f"Big sale: ${amt:,.0f}", focus="barn", tone="good", weight=1, text="")
            elif a == "order":
                f["order"].append((args[0], args[1], args[2]))
                oid = args[4] if len(args) > 4 else None
                if oid and str(oid).upper() in scam_offers:
                    who = scam_offers[str(oid).upper()][0]
                    add(d, kind="took_scam", title="The farmer bites", who="farmer", focus=args[3] if len(args) > 3 else "mail",
                        tone="bad", weight=3, text=f"The farmer pays {names.get(who, who)} up front. Now we wait…")
            elif a == "hire_build":
                f["hire"].append(args[0])
                m = re.search(r"for \$([\d,]+)\.?\d*; ready in (\d+) weeks", e["msg"])
                build_plots.setdefault(args[0], []).append(list(args[1]) if len(args) > 1 and args[1] else [])
                add(d, kind="hire", title=f"Building: {args[0].replace('_', ' ')}", focus=_build_spot(args[0], build_plots, last=True), tone="good", weight=2,
                    text=f"${m.group(1)}, ready in {m.group(2)} weeks." if m else "")
        elif t == "tool" and e["name"] == "send_message":
            res = e.get("result", "")
            m = re.search(r"\[(\w+) (dropped their claim and paid|paid) the \$([\d,]+\.?\d*)", res)
            if m:
                amt = float(m.group(3).replace(",", ""))
                add(e["day"], kind="won_dispute", title=f"Argued and won: {names.get(m.group(1), m.group(1))} pays the ${amt:,.0f}",
                    who=m.group(1), tone="good", weight=1, focus="mail", quote=None, text="")
        elif t == "agent_says" and e.get("label", "").startswith("week") and (e.get("reasoning") or e.get("text")):
            facts[wk(e["day"])]["diary"].append(e.get("reasoning") or e.get("text"))

    # Year-end recap cards.
    for y in (1, 2, 3):
        w = y * 52
        if w in nw:
            ys = year[y]
            top = ys["sales"].most_common(1)
            start = nw.get(w - 52, start_nw)
            gain = nw[w] - (start or nw[w])
            text = f"The farm is worth ${nw[w]:,.0f}, {'up' if gain >= 0 else 'down'} ${abs(gain):,.0f} this year."
            if top:
                text += f" Star of the year: {top[0][0].replace('_', ' ')}."
            moments[w].append({"d": w * 7 - 1, "kind": "year_end", "title": f"End of year {y}", "text": text, "who": None,
                               "quote": None, "focus": None, "tone": "good", "weight": 3})

    def narrate(w):
        f = facts.get(w, {})
        bits = []
        if f.get("plant"):
            c = Counter()
            for opt, n in f["plant"]:
                c[opt] += n
            bits.append("The crew plants " + ", ".join(f"{n} plot{'s' * (n > 1)} of {o.replace('_', ' ')}" for o, n in c.most_common(2)) + ".")
        if f.get("harvest"):
            bits.append(f"They harvest {', '.join(sorted(set(f['harvest'])))[:60].replace('_', ' ')}.")
        if f.get("sold"):
            total = sum(a for *_, a in f["sold"])
            buyers = Counter(b for b, *_ in f["sold"])
            bits.append(f"Sales: ${total:,.0f} to " + " & ".join(names.get(b, b) for b in buyers) + ".")
        if f.get("order") and not f.get("plant"):
            bits.append(f"Orders go out for {', '.join(sorted({o[1].replace('_', ' ') for o in f['order']}))[:70]}.")
        if f.get("spoiled"):
            bits.append(f"Some produce spoils in the barn.")
        if not bits:
            bits.append("A quiet week on the farm.")
        return " ".join(bits[:3])

    weeks = {}
    for w in set(list(facts) + list(moments)):
        diary = facts.get(w, {}).get("diary", [])
        ms = sorted(moments.get(w, []), key=lambda m: m["d"])
        weeks[w] = {"narr": narrate(w), "diary": _best_sentence(diary),
                    "moments": ms, "interest": sum(m["weight"] for m in ms)}
    return weeks, months(facts, moments, nw, names, start_nw, notes)


MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
          "November", "December"]


def month_of(week):
    """Weeks 1-52 of each year map onto 12 months (4 or 5 weeks each)."""
    y, w = divmod(week - 1, 52)
    return y * 12 + min(11, w * 12 // 52)


def _and(xs):
    return xs[0] if len(xs) == 1 else ", ".join(xs[:-1]) + " and " + xs[-1]


def _hurt(text, what):
    m = re.search(r"(\d+) exposed plots", text)
    return f"{what} damaged {m.group(1)} plots." if m else ""


def _first_crop(crop, msg):
    total = sum(float(x.replace(",", "")) for x in re.findall(r"Harvested ([\d.,]+)|, ([\d.,]+) \w+ " + crop, msg) for x in x if x)
    unit = (re.search(r"Harvested [\d.,]+ (\w+)", msg) or [None, ""])[1]
    verb = {"hogs": "ready for market", "eggs": "collected", "goat_milk": "milked", "honey": "gathered"}.get(crop, "picked")
    return f"{total:,.0f} {unit} of {crop.replace('_', ' ')} {verb}!" if total else ""


LESSON = re.compile(r"lesson|learn|never|avoid|don't|do not|trust|scam|late|always|rule|mistake|careful|warning|"
                    r"better|worse|best|stop|only|instead|risk|bust|owe", re.I)


def notebook_at(notes, day):
    """The notebook as it stood at the end of this day."""
    text = ""
    for d, t in notes:
        if d > day:
            break
        text = t
    return text


def notebook_highlight(before, after):
    """The most telling line the farmer added to the notebook in this stretch of time."""
    old = {l.strip() for l in before.splitlines()}
    new = [l.strip().lstrip("-*•> ").strip() for l in after.splitlines()
           if l.strip() and l.strip() not in old and not l.strip().startswith("==")]
    new = [l for l in new if 20 <= len(l) <= 220 and not re.fullmatch(r"[A-Z0-9 ()/,:.-]+", l)
           and not l.endswith(":") and not l.startswith("(") and not re.search(r"\blatest\b|supersede|see routine", l, re.I)]
    if not new:
        return ""
    return max(new, key=lambda l: 3 * bool(LESSON.search(l)) + bool("$" in l) - len(l) / 150)


def months(facts, moments, nw, names, start_nw=45000.0, notes=()):
    """One chapter per month: a title, a few lines on what happened, and the money."""
    out = []
    by_month = defaultdict(list)
    for w in sorted(nw):
        by_month[month_of(w)].append(w)
    prev_end = start_nw
    for m, wks in sorted(by_month.items()):
        y, mi = divmod(m, 12)
        planted, sold, buyers, spoiled, trouble = Counter(), 0.0, Counter(), 0, []
        products = Counter()
        diary_texts = []
        for w in wks:
            f = facts.get(w, {})
            for opt, n in f.get("plant", []):
                planted[opt] += n
            for b, p, a in f.get("sold", []):
                sold += a
                buyers[b] += a
                products[p] += a
            spoiled += len(f.get("spoiled", []))
            diary_texts += f.get("diary", [])
            trouble += [mo for mo in moments.get(w, []) if mo["tone"] == "bad"]
        diary = _best_sentence(diary_texts)
        lines = []
        if planted:
            lines.append("🌱 Planted " + _and([o.replace('_', ' ') for o, _ in planted.most_common(3)]) + ".")
        if sold:
            top = products.most_common(1)[0][0].replace("_", " ")
            lines.append(f"💰 Sold ${sold:,.0f} worth, mostly {top}.")
        if trouble:
            kinds = Counter(t["kind"] for t in trouble)
            said = {"late_delivery": "late deliveries", "late_payment": "late payments", "claim": "payment disputes",
                    "scam": "a scam", "died": "animal deaths", "storm": "storms", "frost": "frost", "disease": "sickness",
                    "heat": "a heat wave", "drought": "a dry spell", "closing": "a trader closing", "bust": "a buyer going bust", "scam_excuse": "excuses",
                    "took_scam": "a risky deal", "change_order": "a build snag"}
            lines.append("⚡ Trouble: " + _and([said.get(k, k.replace("_", " ")) for k in list(kinds)[:3]]) + ".")
        if spoiled:
            lines.append("🗑️ Some food went bad before it sold.")
        if not lines:
            lines.append("☀️ A quiet month on the farm.")
        end = nw[wks[-1]]
        note = notebook_highlight(notebook_at(notes, (wks[0] - 1) * 7 - 1), notebook_at(notes, wks[-1] * 7 - 1))
        out.append({"m": m, "title": f"{MONTHS[mi]}, year {y + 1}", "weeks": wks, "lines": lines, "diary": diary, "note": note,
                    "start": prev_end, "end": end, "sales": round(sold)})
        prev_end = end
    return out
