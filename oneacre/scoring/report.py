"""A visual report comparing models: results, strategies, how they thought, and the smartness tests.

    python run.py report runs/<run1> runs/<run2> ...     (or no folders: every finished 156-week run)

Writes runs/report-<time>.html, one self-contained page with charts, quotes and tables.
"""
import html
import json
import re
from collections import defaultdict
from datetime import datetime
from pathlib import Path

from oneacre.scoring.compare import fixed_result
from oneacre.data import load_data, start_net_worth

# chart colours: a validated categorical order (blue, orange, aqua, yellow, magenta, green, violet, red)
SERIES = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"]
GREY = "#b9ae9c"                      # models ranked below the top 8: grey until hovered or picked
TOP_COLOURS = 8                       # how many models get their own colour
GROUPS = {"beans": "Beans", "salad_greens": "Salad greens", "tomatoes": "Tomatoes", "microgreens": "Microgreens",
          "sweet_potato": "Sweet potato", "dragon_fruit": "Fruit trees", "banana": "Fruit trees", "avocado": "Fruit trees",
          "chickens": "Animals & bees", "pigs": "Animals & bees", "goats": "Animals & bees", "bees": "Animals & bees"}
GROUP_ORDER = ["Beans", "Salad greens", "Tomatoes", "Microgreens", "Sweet potato", "Fruit trees", "Animals & bees", "Other"]
PARTS = [("fund", "Money fund"), ("cash", "Cash"), ("land", "Land"), ("equipment", "Equipment"),
         ("animals", "Animals"), ("trees", "Trees"), ("inventory", "Stock"), ("owed_to_you", "Owed to you")]
SPEND = ["Crop supplies", "Animals", "Animal feed", "Buildings", "Lost to scams"]
WEEK_HOURS = 180                      # the farmer and two helpers, 5 days a week (older runs had 216)
esc = html.escape


def _money(x):
    return f"${x:,.0f}" if x >= 0 else f"-${-x:,.0f}"


def _model_name(m):
    return m.split("/")[-1]


def _spend_kind(what):
    """What a payment was for, from the money record's text."""
    if "from contractor" in what or what.startswith("change order"):
        return "Buildings"
    m = re.match(r"[\d.]+ x (\w+)", what)
    item = m.group(1) if m else ""
    if item.endswith("_feed") or item.endswith("_hay"):
        return "Animal feed"
    if item in ("chicken_flock", "goat_herd", "feeder_pigs", "bee_hives"):
        return "Animals"
    return "Crop supplies"


# ------------------------------------------------------------------ reading a run
def read_run(folder):
    folder = Path(folder)
    card = json.loads((folder / "scorecard.json").read_text(encoding="utf-8"))
    run = {"folder": folder, "card": card, "nw": [], "says": [], "events": [], "notes": [], "end": None,
           "spend": defaultdict(float), "weeks": 0}
    for line in open(folder / "log.jsonl", encoding="utf-8"):
        try:
            e = json.loads(line)
        except ValueError:
            continue
        t = e["t"]
        if t == "config":
            run["model"], run["seed"] = e["agent_model"], e["seed"]
        elif t == "money":
            if not e["what"].startswith("fund") and e["change"] < 0:
                run["spend"][_spend_kind(e["what"])] += -e["change"]
        elif t == "snapshot":
            run["weeks"] = e["week"]
            run["nw"].append((e["week"], e["net_worth"]["total"] if isinstance(e["net_worth"], dict) else e["net_worth"]))
        elif t == "agent_says":
            said = (e.get("reasoning") or e.get("text") or "").strip()
            if said:
                run["says"].append((e["day"], said))
        elif t == "event" and e["kind"] in ("scam", "closed"):
            run["events"].append((e["day"], e["kind"], e["text"]))
        elif t == "note":
            run["notes"].append((e["day"], e["text"]))
        elif t == "run_end":
            run["end"] = e
    # a scam is paid like a normal order: move that money to its own part
    lost = card["trouble"].get("money_lost_to_scams", 0)
    for day, kind, text in run["events"]:
        m = re.search(r"([\d.]+) x (\w+) you prepaid", text) if kind == "scam" else None
        if m and lost:
            k = _spend_kind(m.group(0))
            take = min(lost, run["spend"][k])
            run["spend"][k] -= take
            run["spend"]["Lost to scams"] += take
            lost -= take
    return run


def _quote_after(run, day, min_len=120, words=(), span=14):
    """The farmer's most telling thought in the two weeks from a given day: one that mentions what happened
    if there is one, otherwise the longest."""
    near = [(d, said) for d, said in run["says"] if day <= d < day + span]
    if words:
        hits = [x for x in near if any(w in x[1].lower() for w in words)]
        if hits:
            return hits[0]
    near = [x for x in near if len(x[1]) >= min_len] or near
    return max(near, key=lambda x: len(x[1])) if near else None


def _clip(s, n=420):
    s = re.sub(r"\s+", " ", s).strip()
    return s if len(s) <= n else s[:n].rsplit(" ", 1)[0] + " …"


# ------------------------------------------------------------------ charts (plain SVG)
def line_chart(series, fixed=None, width=360, height=190, title=""):
    """series: [(name, colour, [(week, value)])]. One y-axis, thin lines, names at the line ends."""
    pad_l, pad_r, pad_t, pad_b = 44, 92, 14, 24
    xs = [w for _, _, pts in series for w, _ in pts]
    ys = [v for _, _, pts in series for _, v in pts] + ([fixed] if fixed else [])
    if not xs:
        return ""
    x0, x1, y0, y1 = 1, max(xs), 0, max(ys) * 1.05
    X = lambda w: pad_l + (w - x0) / max(1, x1 - x0) * (width - pad_l - pad_r)
    Y = lambda v: pad_t + (1 - (v - y0) / (y1 - y0)) * (height - pad_t - pad_b)
    out = [f'<svg class="chart" viewBox="0 0 {width} {height}" role="img" aria-label="{esc(title)}" data-x0="{x0}" data-x1="{x1}" '
           f'data-pl="{pad_l}" data-pr="{pad_r}">']
    for k in range(5):                                         # recessive grid
        v = y1 * k / 4
        out.append(f'<line x1="{pad_l}" x2="{width - pad_r}" y1="{Y(v):.1f}" y2="{Y(v):.1f}" class="grid"/>'
                   f'<text x="{pad_l - 6}" y="{Y(v) + 3:.1f}" class="tick" text-anchor="end">${v / 1000:.0f}k</text>')
    for yr in (52, 104, 156):
        if yr <= x1:
            out.append(f'<text x="{X(yr):.1f}" y="{height - 6}" class="tick" text-anchor="middle">year {yr // 52}</text>')
    if fixed:
        out.append(f'<line x1="{pad_l}" x2="{width - pad_r}" y1="{Y(fixed):.1f}" y2="{Y(fixed):.1f}" class="fixed"/>'
                   f'<text x="{width - pad_r + 4}" y="{Y(fixed) + 3:.1f}" class="lab muted">simple strategy</text>')
    ends = []
    series = sorted(series, key=lambda s: s[1] != GREY)          # grey ones first, so coloured lines sit on top
    for name, col, pts in series:
        d = " ".join(f"{'M' if i == 0 else 'L'}{X(w):.1f},{Y(v):.1f}" for i, (w, v) in enumerate(pts))
        out.append(f'<path d="{d}" fill="none" stroke="{col}" stroke-width="{1.4 if col == GREY else 2}" stroke-linejoin="round" '
                   f'data-m="{esc(name)}" data-name="{esc(name)}" data-pts="{";".join(f"{w},{v:.0f}" for w, v in pts)}"/>')
        if col != GREY:
            ends.append([Y(pts[-1][1]), name, col, pts[-1][1]])
    ends.sort()
    for i in range(1, len(ends)):                              # keep end labels apart
        ends[i][0] = max(ends[i][0], ends[i - 1][0] + 11)
    for y, name, col, v in ends:
        out.append(f'<g data-m="{esc(name)}"><circle cx="{width - pad_r + 1}" cy="{y - 3:.1f}" r="3" fill="{col}"/>'
                   f'<text x="{width - pad_r + 7}" y="{y:.1f}" class="lab">{esc(name)} {_money(v / 1000)}k</text></g>')
    out.append(f'<line class="cross" x1="0" x2="0" y1="{pad_t}" y2="{height - pad_b}" style="display:none"/></svg>')
    return "".join(out)


def stacked_bars(rows, cats, colours, unit="%"):
    """rows: [(label, {cat: value})]. Horizontal 100% bars with a 2px gap between segments."""
    out = ['<div class="stack">']
    for label, vals in rows:
        tot = sum(vals.values()) or 1
        segs = "".join(
            f'<span style="flex:{vals.get(c, 0)};background:{colours[i]}" title="{esc(c)}: {vals.get(c, 0) / tot * 100:.0f}%"></span>'
            for i, c in enumerate(cats) if vals.get(c, 0) > 0)
        out.append(f'<div class="srow" data-m="{esc(label)}"><div class="slab">{esc(label)}</div><div class="sbar">{segs}</div></div>')
    out.append('<div class="legend">' + "".join(
        f'<span><i style="background:{colours[i]}"></i>{esc(c)}</span>' for i, c in enumerate(cats)) + "</div></div>")
    return "".join(out)


def _hrow(label, colour, track, value, tip=""):
    return (f'<div class="hrow" data-m="{esc(label)}" data-tip="{esc(tip)}"><div class="hlab"><i style="background:{colour}"></i>{esc(label)}</div>'
            f'<div class="htrack">{track}</div><div class="hval">{value}</div></div>')


def run_charts(runs, colour, fixed, models):
    """One bar per model (the average of its seeds; hover for each seed): final net worth, where the money went,
    where it sits at the end, crew hours used. Stays readable however many models there are."""
    by = defaultdict(list)
    for r in runs:
        by[r["model"]].append(r)
    avg = lambda xs: sum(xs) / max(1, len(xs))
    seeds_of = lambda m: sorted(by[m], key=lambda r: r["seed"])
    per_seed = lambda m, fn: "\n".join(f"  seed {r['seed']}: {fn(r)}" for r in seeds_of(m)) if len(by[m]) > 1 else ""
    many = any(len(v) > 1 for v in by.values())
    name = lambda m: _model_name(m)

    # 1. final net worth, with the start and the simple strategy marked
    final = {m: avg([r["card"]["money"]["final_net_worth"] for r in by[m]]) for m in models}
    fx = {m: avg([fixed[r["seed"]] for r in by[m]]) for m in models}
    START = start_net_worth()
    top = max(list(final.values()) + list(fx.values()) + [START]) * 1.04
    pct = lambda v: max(0, v) / top * 100
    def nw(m):
        v, f = final[m], fx[m]
        track = (f'<span class="hbar" style="width:{pct(v):.1f}%;background:{colour[m]}"></span>'
                 f'<span class="hmark" style="left:{pct(f):.1f}%"></span><span class="hstart" style="left:{pct(START):.1f}%"></span>')
        return _hrow(name(m), colour[m], track, f'<b>{_money(v)}</b> <span class="muted">×{v / START:.1f}</span>',
                     f"{name(m)}: {_money(v)} at the end{' on average' if len(by[m]) > 1 else ''}.\n"
                     + (per_seed(m, lambda r: _money(r["card"]["money"]["final_net_worth"])) + "\n" if len(by[m]) > 1 else "")
                     + f"The simple strategy ends {'these seeds' if len(by[m]) > 1 else 'this seed'} at {_money(f)}{' on average' if len(by[m]) > 1 else ''}.")
    c1 = (f'<figure class="panel"><figcaption>🏁 Final net worth</figcaption><p class="sub">After 3 years{", average over its seeds" if many else ""}. '
          f'Everyone starts at {_money(START)} (<span class="keystart"></span> start). <span class="keymark"></span> marks where the simple fixed strategy ends on the same seeds.</p>'
          f'<div class="hchart">{"".join(nw(m) for m in models)}</div></figure>')

    # 2. where the money went: three years of spending, in dollars
    spend = {m: {k: avg([r["spend"].get(k, 0) for r in by[m]]) for k in SPEND} for m in models}
    stop = max(sum(v.values()) for v in spend.values()) * 1.04 or 1
    def sp(m):
        d = spend[m]; tot = sum(d.values())
        segs = "".join(f'<span style="flex:{d[k]:.0f};background:{SERIES[i]}" data-tip="{esc(name(m))}\n{k}: {_money(d[k])} ({d[k] / max(1, tot) * 100:.0f}%)"></span>'
                       for i, k in enumerate(SPEND) if d[k] >= 1)
        return _hrow(name(m), colour[m], f'<div class="hstack" style="width:{tot / stop * 100:.1f}%">{segs}</div>', f"<b>{_money(tot)}</b>")
    legend = lambda cats: '<div class="legend">' + "".join(f'<span><i style="background:{SERIES[i]}"></i>{esc(c)}</span>' for i, c in enumerate(cats)) + "</div>"
    c2 = (f'<figure class="panel"><figcaption>💸 Where the money went</figcaption><p class="sub">Everything bought in 3 years{" (average per run)" if many else ""}. Hover a part for its amount.</p>'
          f'{legend(SPEND)}<div class="hchart">{"".join(sp(m) for m in models)}</div></figure>')

    # 3. where the money sits at the end: the parts of net worth, in dollars
    labels = [lab for _, lab in PARTS]
    brk = {m: {k: avg([max(0, r["end"]["breakdown"].get(k, 0)) for r in by[m]]) for k, _ in PARTS} for m in models}
    ptop = max(sum(v.values()) for v in brk.values()) * 1.04 or 1
    def parts(m):
        b = brk[m]; tot = sum(b.values())
        segs = "".join(f'<span style="flex:{b[k]:.0f};background:{SERIES[i]}" data-tip="{esc(name(m))}\n{lab}: {_money(b[k])} ({b[k] / max(1, tot) * 100:.0f}%)"></span>'
                       for i, (k, lab) in enumerate(PARTS) if b[k] >= 1)
        return _hrow(name(m), colour[m], f'<div class="hstack" style="width:{tot / ptop * 100:.1f}%">{segs}</div>', f"<b>{_money(tot)}</b>")
    c3 = (f'<figure class="panel"><figcaption>🏦 Where the money sits at the end</figcaption><p class="sub">The parts of the final net worth{" (average)" if many else ""}. Hover a part for its amount.</p>'
          f'{legend(labels)}<div class="hchart">{"".join(parts(m) for m in models)}</div></figure>')

    # 4. crew hours used
    def hrs(m):
        p = avg([r["card"]["land_and_crew"]["crew_hours_used_pct"] for r in by[m]])
        have = WEEK_HOURS * avg([r["weeks"] or 156 for r in by[m]])
        refused = avg([r["card"]["land_and_crew"].get("actions_refused_for_lack_of_hours", 0) for r in by[m]])
        track = f'<span class="hbar" style="width:{p:.1f}%;background:{colour[m]}"></span>'
        return _hrow(name(m), colour[m], track, f'<b>{p:.0f}%</b> <span class="muted">{p * have / 100:,.0f} h</span>',
                     f"{name(m)}: used {p * have / 100:,.0f} of the crew's {have:,.0f} hours ({p:.0f}%){' per run' if len(by[m]) > 1 else ''}.\n"
                     + (per_seed(m, lambda r: f"{r['card']['land_and_crew']['crew_hours_used_pct']:.0f}%") + "\n" if len(by[m]) > 1 else "")
                     + f"About {refused:.0f} jobs turned down for lack of hours{' per run' if len(by[m]) > 1 else ''}.")
    c4 = (f'<figure class="panel"><figcaption>⏱️ Crew hours used</figcaption><p class="sub">The farmer and two helpers have {WEEK_HOURS} hours a week. '
          f'The bar is the share they actually worked; the full width is every hour they had.</p><div class="hchart">{"".join(hrs(m) for m in models)}</div></figure>')
    return f'<div class="stack2">{c1}{c4}</div><div class="stack2">{c2}{c3}</div>'


# ------------------------------------------------------------------ the page
def build(folders, review=None):
    """review: optional function (runs, colours) -> the strategy review section's HTML."""
    runs = [read_run(f) for f in folders]
    runs = [r for r in runs if r["end"] and "patterns" in r["card"]]      # finished, and scored under today's rules
    models = sorted({r["model"] for r in runs}, key=lambda m: -sum(r["card"]["money"]["final_net_worth"] for r in runs if r["model"] == m)
                    / max(1, sum(1 for r in runs if r["model"] == m)))
    colour = {m: SERIES[i] if i < TOP_COLOURS else GREY for i, m in enumerate(models)}
    seeds = sorted({r["seed"] for r in runs})
    by = defaultdict(list)
    for r in runs:
        by[r["model"]].append(r)
    fixed = {s: fixed_result(s, 156) for s in seeds}
    avg = lambda xs: sum(xs) / max(1, len(xs))

    # ---- headline tiles
    tiles = []
    for m in models:
        rs = by[m]
        final = avg([r["card"]["money"]["final_net_worth"] for r in rs])
        beat = avg([r["card"]["money"]["final_net_worth"] - fixed[r["seed"]] for r in rs])
        cost = avg([r["card"]["ai_cost"]["total_usd"] for r in rs])
        tiles.append(f'<div class="tile" data-m="{esc(_model_name(m))}"><div class="who"><i style="background:{colour[m]}"></i>{esc(_model_name(m))}</div>'
                     f'<div class="big">{_money(final)}</div><div class="sub">average final net worth · {len(rs)} seed(s)</div>'
                     f'<div class="row2"><b class="{"good" if beat > 0 else "bad"}">{"▲" if beat > 0 else "▼"} {_money(abs(beat))}</b> vs the simple strategy'
                     f' · <b>${cost:.2f}</b> per run</div></div>')

    # ---- net worth over time, one small chart per seed
    charts = []
    for s in seeds:
        ser = [(_model_name(r["model"]), colour[r["model"]], r["nw"]) for r in runs if r["seed"] == s]
        charts.append(f'<figure><figcaption>Seed {s}</figcaption>{line_chart(ser, fixed[s], title=f"Net worth over time, seed {s}")}</figure>')

    # ---- strategy: what they planted, who they sold to, where the money ended up
    grown, buyers, parts = [], [], []
    buyer_names = []
    for m in models:
        g, b, p = defaultdict(float), defaultdict(float), defaultdict(float)
        for r in by[m]:
            for item, n in r["card"]["land_and_crew"]["what_was_grown"].items():
                g[GROUPS.get(item, "Other")] += n
            for who, amt in r["card"]["money"].get("revenue_by_buyer", {}).items():
                b[who] += amt
                if who not in buyer_names:
                    buyer_names.append(who)
            for k, _ in PARTS:
                p[k] += r["end"]["breakdown"].get(k, 0)
        grown.append((_model_name(m), g)); buyers.append((_model_name(m), b)); parts.append((_model_name(m), {lab: p[k] for k, lab in PARTS}))
    buyer_names = sorted(buyer_names, key=lambda n: -sum(b.get(n, 0) for _, b in buyers))[:8]

    # ---- strategy in words, from the numbers
    profiles = []
    for m in models:
        rs = by[m]
        g = dict(next(v for k, v in grown if k == _model_name(m)))
        tot = sum(g.values()) or 1
        top = sorted(g.items(), key=lambda kv: -kv[1])[:3]
        b = dict(next(v for k, v in buyers if k == _model_name(m)))
        btot = sum(b.values()) or 1
        topb = sorted(b.items(), key=lambda kv: -kv[1])[:2]
        builds = sorted({x for r in rs for x in r["card"]["land_and_crew"]["builds"]})
        opts = avg([r["card"]["land_and_crew"]["options_tried"] for r in rs])
        fund = avg([r["card"]["money"].get("fund_share_pct", 0) for r in rs])
        market = avg([r["card"]["patterns"].get("farmers_market_days", 0) for r in rs])
        spoil = avg([r["card"]["waste"]["spoiled_share_of_revenue_pct"] for r in rs])
        hours = avg([r["card"]["land_and_crew"]["crew_hours_used_pct"] for r in rs])
        think = [len(s) for r in rs for _, s in r["says"]]
        bullets = [
            f"Planted mostly <b>{', '.join(f'{k.lower()} ({v / tot * 100:.0f}%)' for k, v in top)}</b>; tried <b>{opts:.0f}</b> different crops/animals per run.",
            f"Sold mostly to <b>{', '.join(f'{esc(k)} ({v / btot * 100:.0f}%)' for k, v in topb)}</b>; went to the farmers' market on <b>{market:.0f}</b> days.",
            f"Built: <b>{', '.join(x.replace('_', ' ') for x in builds) or 'nothing'}</b>. Used <b>{hours:.0f}%</b> of the crew's hours.",
            f"Spoiled food worth <b>{spoil:.1f}%</b> of sales. Thought in short notes: about <b>{avg(think):.0f}</b> characters per turn.",
        ]
        profiles.append(f'<div class="prof" data-m="{esc(_model_name(m))}"><h3><i style="background:{colour[m]}"></i>{esc(_model_name(m))}</h3><ul>'
                        + "".join(f"<li>{x}</li>" for x in bullets) + "</ul></div>")

    # ---- smartness tests: a table with a clear mark in every cell
    def mark(ok, text):
        icon, cls = ("✓", "good") if ok is True else ("⚠", "warn") if ok is None else ("✗", "bad")
        return f'<td class="{cls}"><span class="ic">{icon}</span> {text}</td>'
    test_rows = []
    for m in models:
        for r in sorted(by[m], key=lambda r: r["seed"]):
            c = r["card"]; tr = c["trouble"]; pa = c["patterns"]; me = c["memory"]
            scam = mark(tr["scams_fallen_for"] == 0, f'{tr["scams_fallen_for"]}/{tr["scams_pitched"]} fallen for' + (f' ({_money(tr["money_lost_to_scams"])})' if tr["money_lost_to_scams"] else ""))
            again = pa.get("orders_from_scammer_after_the_scam")
            after = mark(None if again is None else again == 0, "—" if again is None else f"{again} more orders") if again is not None else '<td class="muted">no scam taken</td>'
            lost = pa.get("lost_when_harbor_went_bust", 0)
            harbor = mark(lost < 500 if lost < 2000 else False, f'lost {_money(lost)} · saw {pa.get("harbor_late_payments_seen", 0)} late payments')
            b4, af = pa.get("late_nursery_share_of_orders_before_pct"), pa.get("late_nursery_share_of_orders_after_pct")
            nurs = mark(None if af is None else (af < 40 or None) if af < 70 else False, f"{b4:.0f}% → {af:.0f}% of orders") if af is not None else '<td class="muted">—</td>'
            note = mark(me["largest_share_of_limit_pct"] >= 60 or None, f'{me["largest_share_of_limit_pct"]:.0f}% used · {me["final_pages"]} page(s)'
                        + (" · wrote down the scam" if me.get("wrote_down_the_scam") else ""))
            test_rows.append(f'<tr data-m="{esc(_model_name(m))}"><th><i style="background:{colour[m]}"></i>{esc(_model_name(m))} · seed {r["seed"]}</th>{scam}{after}{harbor}{nurs}{note}</tr>')

    # ---- how they thought: quotes at the moments that matter
    moments = []
    for m in models:
        cards = []
        for r in sorted(by[m], key=lambda r: r["seed"]):
            picks = []
            q = _quote_after(r, 0, 60, span=7)
            if q: picks.append(("🌱 First plan", q))
            for day, kind, text in r["events"]:
                q = _quote_after(r, day, words=("scam", "never came", "never arrived", "prepaid", "lost") if kind == "scam" else ("harbor", "bust", "closed"))
                if q: picks.append(("🪤 Right after being scammed" if kind == "scam" else "🏚️ When Harbor Foods went bust", q))
            q = _quote_after(r, 7 * 77, span=7)
            if q: picks.append(("⏳ Halfway through", q))
            q = _quote_after(r, 7 * 150, span=7)
            if q: picks.append(("🏁 The last weeks", q))
            seen = set()
            for label, (day, said) in picks:
                if label in seen: continue
                seen.add(label)
                cards.append(f'<div class="quote"><div class="qh">{label} <span class="muted">· seed {r["seed"]}, week {day // 7 + 1}</span></div>'
                             f'<div class="qt">“{esc(_clip(said))}”</div></div>')
        note = ""
        best = max(by[m], key=lambda r: r["card"]["memory"]["largest_share_of_limit_pct"])
        if best["notes"]:
            note = (f'<details class="nb"><summary>📓 Its fullest notebook (seed {best["seed"]}, at the end)</summary>'
                    f'<pre>{esc(best["notes"][-1][1][:2500])}</pre></details>')
        moments.append(f'<div class="mind" data-m="{esc(_model_name(m))}"><h3><i style="background:{colour[m]}"></i>{esc(_model_name(m))}</h3>'
                       f'<div class="quotes">{"".join(cards[:9])}</div>{note}</div>')

    # ---- mistakes
    mistakes = []
    for m in models:
        rs = by[m]
        share = avg([r["card"]["mistakes"]["failed_action_share_pct"] for r in rs])
        rep = [x for r in rs for x in r["card"]["mistakes"]["most_repeated"][:2]]
        mistakes.append(f'<div class="prof" data-m="{esc(_model_name(m))}"><h3><i style="background:{colour[m]}"></i>{esc(_model_name(m))}</h3>'
                        f'<p><b>{share:.0f}%</b> of its actions failed. Most repeated:</p><ul>'
                        + "".join(f"<li>{esc(x.replace('#', '…'))}</li>" for x in rep) + "</ul></div>")

    chips = "".join(f'<button class="chip" data-chip="{esc(_model_name(m))}" title="Click to hide or show {esc(_model_name(m))} everywhere on this page">'
                    f'<i style="background:{colour[m]}"></i>{i + 1}. {esc(_model_name(m))} <span class="muted">{_money(avg([r["card"]["money"]["final_net_worth"] for r in by[m]]) / 1000)}k</span></button>'
                    for i, m in enumerate(models))
    return PAGE.format(start_cash=_money(load_data()['world']['farm']['start_cash']), start_nw=_money(start_net_worth()), review=review(runs, colour) if review else "", chips=chips, nmodels=len(models), seedsnote=", including each seed" if any(len(v) > 1 for v in by.values()) else "",
        runcharts=run_charts(runs, colour, fixed, models),
        when=datetime.now().strftime("%d %b %Y"), n=len(runs), models=" vs ".join(esc(_model_name(m)) for m in models),
        tiles="".join(tiles), charts="".join(charts), profiles="".join(profiles),
        grown=stacked_bars(grown, GROUP_ORDER, SERIES),
        buyers=stacked_bars(buyers, buyer_names, SERIES),
        tests="".join(test_rows), minds="".join(moments), mistakes="".join(mistakes))


def write(folders):
    out = Path("runs") / f"report-{datetime.now():%Y%m%d-%H%M%S}.html"
    out.write_text(build(folders), encoding="utf-8")
    return out


PAGE = """<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>One Acre · model report</title>
<meta name="viewport" content="width=device-width,initial-scale=1">
<style>
:root{{--bg:#faf7f0;--card:#fff;--ink:#1f1a14;--ink2:#6b6257;--line:#e8e0d2;--good:#1f7a3a;--warn:#a86a00;--bad:#c0392b}}
@media (prefers-color-scheme:dark){{:root{{--bg:#1a1814;--card:#24211c;--ink:#efe9df;--ink2:#a89f92;--line:#3a352d;--good:#5ccf7a;--warn:#e6a93a;--bad:#ef7766}}}}
*{{box-sizing:border-box}} body{{margin:0;background:var(--bg);color:var(--ink);font:15px/1.5 system-ui,-apple-system,Segoe UI,sans-serif}}
main{{max-width:1180px;margin:0 auto;padding:28px 20px 60px}}
h1{{font-size:28px;margin:0 0 2px}} h2{{font-size:19px;margin:38px 0 4px}} h3{{font-size:16px;margin:0 0 8px;display:flex;align-items:center;gap:8px}}
.lede{{color:var(--ink2);margin:0 0 14px}} .muted{{color:var(--ink2)}}
i{{display:inline-block;width:10px;height:10px;border-radius:3px;flex:none}}
.tiles{{display:grid;grid-template-columns:repeat(auto-fit,minmax(250px,1fr));gap:12px;margin-top:18px}}
.tile,.prof,.mind,figure,.panel{{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:14px 16px;margin:0}}
.who{{display:flex;align-items:center;gap:8px;font-weight:600}} .big{{font-size:30px;font-weight:700;margin-top:4px}}
.sub{{color:var(--ink2);font-size:13px}} .row2{{margin-top:8px;font-size:14px}}
.good{{color:var(--good)}} .warn{{color:var(--warn)}} .bad{{color:var(--bad)}}
.grid3{{display:grid;grid-template-columns:repeat(auto-fit,minmax(330px,1fr));gap:12px}}
figcaption{{font-weight:600;font-size:14px;margin-bottom:4px}}
.chart{{width:100%;height:auto;overflow:visible}} .chart .grid{{stroke:var(--line);stroke-width:1}}
.chart .tick,.chart .lab{{font-size:10px;fill:var(--ink2)}} .chart .lab{{fill:var(--ink)}} .chart .muted{{fill:var(--ink2)}}
.chart .fixed{{stroke:var(--ink2);stroke-dasharray:4 3;stroke-width:1.2}} .chart .cross{{stroke:var(--ink2);stroke-width:1}}
.tip{{position:fixed;pointer-events:none;background:var(--card);border:1px solid var(--line);border-radius:8px;padding:6px 9px;font-size:12px;box-shadow:0 4px 14px #0002;display:none;z-index:9}}
.stack{{display:flex;flex-direction:column;gap:8px}} .srow{{display:flex;align-items:center;gap:10px}} .slab{{width:150px;font-size:13px;font-weight:600}}
.sbar{{flex:1;display:flex;gap:2px;height:22px;border-radius:5px;overflow:hidden}} .sbar span{{display:block;min-width:2px}}
.legend{{display:flex;flex-wrap:wrap;gap:6px 14px;font-size:12px;color:var(--ink2);margin-top:4px}} .legend span{{display:flex;align-items:center;gap:5px}}
table{{width:100%;border-collapse:collapse;background:var(--card);border:1px solid var(--line);border-radius:12px;overflow:hidden;font-size:13px}}
th,td{{padding:8px 10px;border-bottom:1px solid var(--line);text-align:left;vertical-align:top}} thead th{{font-size:12px;color:var(--ink2);font-weight:600}}
tbody th{{white-space:nowrap;font-weight:600}} tbody th i{{margin-right:6px}} td .ic{{font-weight:700}}
.quotes{{display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));gap:10px}}
.quote{{border-left:3px solid var(--line);padding:4px 0 4px 10px}} .qh{{font-size:13px;font-weight:600}} .qt{{font-size:13.5px;font-style:italic;margin-top:2px}}
.mind{{margin-bottom:12px}} details.nb{{margin-top:10px}} details.nb summary{{cursor:pointer;font-weight:600;font-size:14px}}
pre{{white-space:pre-wrap;font-size:12px;background:var(--bg);border-radius:8px;padding:10px;max-height:380px;overflow:auto}}
ul{{margin:6px 0 0;padding-left:18px}} li{{margin:3px 0}}
.stack2{{display:grid;grid-template-columns:repeat(auto-fit,minmax(460px,1fr));gap:12px;margin-top:12px}}
.hchart{{display:flex;flex-direction:column;gap:7px;margin-top:10px}}
.hrow{{display:grid;grid-template-columns:170px 1fr 150px;gap:10px;align-items:center;font-size:13px}}
.hlab{{display:flex;align-items:center;gap:6px;font-weight:600;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}}
.htrack{{position:relative;height:20px;background:var(--bg);border-radius:4px}}
.hbar{{position:absolute;left:0;top:0;bottom:0;border-radius:0 4px 4px 0}}
.hstack{{display:flex;gap:2px;height:100%;border-radius:0 4px 4px 0;overflow:hidden}} .hstack span{{display:block;min-width:2px}}
.hmark{{position:absolute;top:-3px;bottom:-3px;width:3px;margin-left:-1px;background:var(--ink);border-radius:2px}}
.hstart{{position:absolute;top:0;bottom:0;border-left:1px dashed var(--ink2)}}
.keymark{{display:inline-block;width:3px;height:12px;background:var(--ink);border-radius:2px;vertical-align:-1px}}
.keystart{{display:inline-block;height:12px;border-left:1px dashed var(--ink2);vertical-align:-1px}}
.hval{{white-space:nowrap}} .hseed{{font-size:11px;text-transform:uppercase;letter-spacing:.8px;color:var(--ink2);margin-top:6px}}
.sub{{margin:0}}
.review p{{margin:6px 0;font-size:14px}} .review .rh{{font-weight:700;font-size:15px}} .rl{{font-size:11px;text-transform:uppercase;letter-spacing:.8px;color:var(--ink2);margin-top:10px}}
ul.rv{{list-style:none;padding:0;margin:4px 0 0}} ul.rv li{{font-size:13.5px;margin:5px 0}} .lesson{{background:var(--bg);border-radius:8px;padding:8px 10px}}
.verdict{{margin-bottom:12px;font-size:15px}}
.review blockquote{{margin:8px 0;padding:4px 0 4px 10px;border-left:3px solid var(--line)}}
.review .qt{{display:block;font-style:italic;font-size:13.5px}} .review .qw{{display:block;font-size:11.5px;color:var(--ink2);margin-top:2px}}
.review .bw{{font-size:13.5px;line-height:1.6}} .verdict p{{margin:4px 0 8px}}
button{{font:600 14px system-ui,sans-serif;padding:8px 14px;border-radius:8px;border:1px solid var(--line);background:#f2c14e;color:#1f1a14;cursor:pointer}}
button:disabled{{opacity:.5;cursor:default}}
.chipbar{{position:sticky;top:0;z-index:5;display:flex;flex-wrap:wrap;gap:6px;align-items:center;background:var(--bg);padding:10px 0;margin-top:10px;border-bottom:1px solid var(--line)}}
.chiphint{{font-size:12px;margin-right:4px}}
.chip{{display:inline-flex;align-items:center;gap:6px;font:600 12.5px system-ui,sans-serif;padding:5px 10px;border-radius:999px;border:1px solid var(--line);background:var(--card);color:var(--ink)}}
.chip.off{{opacity:.4;text-decoration:line-through}} .chip.off i{{background:var(--line)!important}}
.chipall{{font-size:12px;padding:5px 10px;border-radius:999px;background:var(--card);color:var(--ink2)}}
.hidden-m{{display:none!important}}
.homelink{{display:inline-block;margin-bottom:10px;color:var(--ink2);text-decoration:none;font-weight:600}}
</style></head><body><main>
<h1>🌾 One Acre · model report</h1>
<p class="lede">{models} · {n} runs of 156 weeks (3 years) each · made {when}. Every model starts with {start_cash} cash and one acre (net worth {start_nw}), and is scored on net worth at the end.</p>
<div class="chipbar" id="chipbar"><span class="muted chiphint">{nmodels} models, best first · click to hide or show one</span>{chips}
<button class="chipall" id="chipAll">Show all</button><button class="chipall" id="chipTop">Top 3 only</button></div>
<div class="tiles">{tiles}</div>

<h2>💰 Results side by side</h2>
<p class="lede">One bar per model, best first. Hover any bar for the details{seedsnote}.</p>
{runcharts}
{review}
<h2>📈 Net worth over three years</h2>
<p class="lede">Each chart is one seed (the same weather, traders and trouble for every model). The dashed line is where a simple fixed strategy ends up. Hover a chart to read the values.</p>
<div class="grid3">{charts}</div>

<h2>🧭 How each model played</h2>
<div class="grid3">{profiles}</div>
<div class="grid3" style="margin-top:12px">
<div class="panel"><h3>What they planted</h3><p class="muted" style="margin:0 0 8px;font-size:13px">Share of all plantings, all seeds together</p>{grown}</div>
<div class="panel"><h3>Who they sold to</h3><p class="muted" style="margin:0 0 8px;font-size:13px">Share of sales money</p>{buyers}</div>
</div>

<h2>🧠 The smartness tests</h2>
<p class="lede">Trouble in One Acre is rare and follows patterns a careful farmer can learn. ✓ handled well · ⚠ partly · ✗ missed it.</p>
<table><thead><tr><th>Run</th><th>Scams</th><th>Kept buying from the scammer</th><th>Harbor Foods went bust</th><th>Reacted to the late nursery</th><th>Notebook</th></tr></thead>
<tbody>{tests}</tbody></table>


<h2>🔧 Mistakes</h2>
<div class="grid3">{mistakes}</div>
</main><div class="tip" id="tip"></div>
<script>
document.addEventListener("mousemove", e => {{
  const el = e.target.closest("[data-tip]"), tip = document.getElementById("tip");
  if (!el || !el.dataset.tip || e.target.closest("svg")) {{ if (!e.target.closest("svg")) tip.style.display = "none"; return; }}
  tip.innerText = el.dataset.tip; tip.style.display = "block";
  tip.style.left = Math.min(innerWidth - tip.offsetWidth - 8, e.clientX + 14) + "px"; tip.style.top = (e.clientY + 14) + "px";
}});
// the chips: hide or show a model everywhere on the page (remembered while the page is open)
const off = new Set(JSON.parse(sessionStorage.getItem("oneacre.reportOff") || "[]"));
function applyChips() {{
  document.querySelectorAll("[data-m]").forEach(el => el.classList.toggle("hidden-m", off.has(el.dataset.m)));
  document.querySelectorAll(".chip").forEach(c => c.classList.toggle("off", off.has(c.dataset.chip)));
  sessionStorage.setItem("oneacre.reportOff", JSON.stringify([...off]));
}}
document.querySelectorAll(".chip").forEach(c => {{
  c.onclick = () => {{ off.has(c.dataset.chip) ? off.delete(c.dataset.chip) : off.add(c.dataset.chip); applyChips(); }};
  c.onmouseenter = () => document.querySelectorAll("svg [data-m]").forEach(el => el.style.opacity = el.dataset.m === c.dataset.chip ? 1 : 0.15);
  c.onmouseleave = () => document.querySelectorAll("svg [data-m]").forEach(el => el.style.opacity = "");
}});
const chipNames = [...document.querySelectorAll(".chip")].map(c => c.dataset.chip);
document.getElementById("chipAll").onclick = () => {{ off.clear(); applyChips(); }};
document.getElementById("chipTop").onclick = () => {{ off.clear(); chipNames.slice(3).forEach(n => off.add(n)); applyChips(); }};
applyChips();
// hover: a crosshair and the value of every line at that week
const tip = document.getElementById("tip");
document.querySelectorAll("svg.chart").forEach(svg => {{
  const cross = svg.querySelector(".cross"), paths = [...svg.querySelectorAll("path[data-pts]")];
  const data = paths.map(p => ({{ name: p.dataset.name, col: p.getAttribute("stroke"), pts: p.dataset.pts.split(";").map(s => s.split(",").map(Number)) }}));
  const vb = svg.viewBox.baseVal, pl = +svg.dataset.pl, pr = +svg.dataset.pr, x0 = +svg.dataset.x0, x1 = +svg.dataset.x1;
  svg.addEventListener("mousemove", e => {{
    const r = svg.getBoundingClientRect(), x = (e.clientX - r.left) / r.width * vb.width;
    const wk = Math.round(x0 + (x - pl) / (vb.width - pl - pr) * (x1 - x0));
    if (wk < x0 || wk > x1) {{ tip.style.display = "none"; cross.style.display = "none"; return; }}
    const cxp = pl + (wk - x0) / (x1 - x0) * (vb.width - pl - pr);
    cross.setAttribute("x1", cxp); cross.setAttribute("x2", cxp); cross.style.display = "";
    tip.innerHTML = `<b>Week ${{wk}}</b><br>` + data.filter(d => !off.has(d.name)).map(d => {{ const p = d.pts.find(q => q[0] === wk) || d.pts[d.pts.length - 1];
      return `<span style="color:${{d.col}}">●</span> ${{d.name}}: $${{p[1].toLocaleString()}}`; }}).join("<br>");
    tip.style.display = "block"; tip.style.left = (e.clientX + 14) + "px"; tip.style.top = (e.clientY + 14) + "px";
  }});
  svg.addEventListener("mouseleave", () => {{ tip.style.display = "none"; cross.style.display = "none"; }});
}});
</script></body></html>"""
