"""The results table: every finished standard run, one row per model.

    python run.py results        writes results/RESULTS.md, results/results.json and results/report.html

Only runs that can be compared fairly are counted: the standard rules and settings, the LLM-played
traders, all 156 weeks. A model with several runs on one seed gets the average of them.
"""
import json
from collections import defaultdict
from datetime import datetime

from oneacre.data import ROOT, load_config, load_data

OUT = ROOT / "results"
SEEDS = (1, 2, 3)


def _money(x):
    return f"${x / 1000:,.0f}k" if x is not None else "–"


def _mean(xs):
    xs = [x for x in xs if x is not None]
    return sum(xs) / len(xs) if xs else None


def collect():
    from oneacre.app.home import runs
    best = load_data()["world"].get("best_known", {})
    cfg = load_config()
    eligible = [r for r in runs() if r["status"] == "finished" and r["tag"] == "standard" and not r.get("standin")
                and r.get("weeks") == 156 and (r.get("end") or {}).get("weeks_played") == 156]
    by = defaultdict(lambda: defaultdict(list))
    info = defaultdict(lambda: {"cost": [], "seconds": [], "runs": []})
    for r in eligible:
        key = r["model"] if r["kind"] == "agent" else f"baseline: {r['label'].replace('baseline-', '')}"
        if r["kind"] == "agent" and r.get("chars") != cfg["models"]["characters"]:
            continue                                     # traders played by another model: not comparable
        by[key][r["seed"]].append(r["end"]["final_net_worth"])
        info[key]["runs"].append(r["run"])
        if r["kind"] == "agent":
            info[key]["cost"].append(r.get("cost"))
            info[key]["seconds"].append(r.get("seconds"))
    fixed = {s: _mean(by.get("baseline: fixed", {}).get(s, [])) for s in SEEDS}
    rows = []
    for key, seeds in by.items():
        per = {s: _mean(seeds.get(s, [])) for s in SEEDS}
        complete = all(per[s] is not None for s in SEEDS)
        avg = _mean(per.values()) if complete else None
        ratio = [per[s] / fixed[s] for s in SEEDS if per[s] and fixed.get(s)]
        of_best = [per[s] / best[str(s)] for s in SEEDS if per[s] and best.get(str(s))]
        rows.append({"model": key, "agent": not key.startswith("baseline"), "seeds": per, "average": avg,
                     "vs_fixed": _mean(ratio) if complete else None, "of_best_known": _mean(of_best) if complete else None,
                     "cost_per_run": _mean(info[key]["cost"]), "hours_per_run": (_mean(info[key]["seconds"]) or 0) / 3600 or None,
                     "runs": sorted(info[key]["runs"])})
    rows.sort(key=lambda r: (not r["agent"], -(r["average"] or -1)))
    return rows, best, cfg["models"]["characters"]


def write():
    rows, best, chars = collect()
    OUT.mkdir(exist_ok=True)
    stamp = datetime.now().strftime("%Y-%m-%d")
    lines = [f"# One Acre results ({stamp})", "",
             "Final net worth after 156 weeks (3 years), starting from $45k. Higher is better.",
             f"Traders played by `{chars}`. \"vs fixed\" is how many times the simple fixed strategy's result it reached;",
             "\"of best known\" compares with a perfect-foresight bot's estimate per seed "
             f"(${best.get('1', 0) / 1000:.0f}k / ${best.get('2', 0) / 1000:.0f}k / ${best.get('3', 0) / 1000:.0f}k, a lower bound on what's possible).",
             "", "| # | Model | Seed 1 | Seed 2 | Seed 3 | Average | vs fixed | of best known | AI cost / run | Model time / run |",
             "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
    n = 0
    for r in rows:
        n += r["agent"]
        lines.append(f"| {n if r['agent'] else ''} | {'**' + r['model'] + '**' if r['agent'] else '*' + r['model'] + '*'} | "
                     + " | ".join(_money(r["seeds"][s]) for s in SEEDS)
                     + f" | **{_money(r['average'])}** | "
                     + (f"{r['vs_fixed']:.1f}×" if r["vs_fixed"] else "–") + " | "
                     + (f"{r['of_best_known'] * 100:.0f}%" if r["of_best_known"] else "–") + " | "
                     + (f"${r['cost_per_run']:.2f}" if r["cost_per_run"] is not None else "–") + " | "
                     + (f"{r['hours_per_run']:.1f} h" if r["hours_per_run"] else "–") + " |")
    lines += ["", "Model time counts only the time spent waiting for the model, so pauses and resumed runs don't add to it.",
              "The full report with charts, scorecards and the AI's own words: `results/report.html` "
              "(open it in a browser).", ""]
    (OUT / "RESULTS.md").write_text("\n".join(lines), encoding="utf-8")
    (OUT / "results.json").write_text(json.dumps({"date": stamp, "characters": chars, "best_known": best, "rows": rows},
                                                 indent=1), encoding="utf-8")
    made = [OUT / "RESULTS.md", OUT / "results.json"]

    folders = [ROOT / "runs" / name for r in rows if r["agent"] for name in r["runs"]]
    if all((f / "log.jsonl").exists() for f in folders):
        from oneacre.scoring import report
        from oneacre.scoring import review
        (OUT / "report.html").write_text(report.build(folders, review=review.section(folders)), encoding="utf-8")
        made.append(OUT / "report.html")
    else:
        print("Full logs not here, so results/report.html was left as it is (python run.py download-logs gets them).")
    return made
