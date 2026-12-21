"""Compare several runs (normally one model on several seeds) against the fixed strategy on the same seeds.

    python run.py agent --seeds 1,2,3      runs the seeds side by side, then prints and saves this comparison
    python run.py compare runs/<a> runs/<b> ...   compares runs that already exist

The table is saved as runs/compare-<time>-<model>.md (easy to read) and .json (for later tools).
"""
import json
import time
from pathlib import Path

from oneacre.play.baselines import PLAYERS
from oneacre.data import load_data, same_rules
from oneacre.play.log import NoLog
from oneacre.play.runner import play
from oneacre.scoring import scorecard


def _config(run_dir):
    log = Path(run_dir) / "log.jsonl"
    if not log.exists():                       # a published run without its log: the home screen's summary has it
        h = json.loads((Path(run_dir) / "home.json").read_text(encoding="utf-8"))
        return {"seed": h.get("seed"), "weeks": h.get("weeks"), "agent_model": h.get("model")}
    for line in open(log, encoding="utf-8"):
        e = json.loads(line)
        if e["t"] == "config":
            return e
    return {}


def fixed_result(seed, weeks, cache={}):
    """The simple fixed strategy's final net worth on this seed (same world, same trouble)."""
    if (seed, weeks) not in cache:
        cache[(seed, weeks)] = play(load_data(), seed, PLAYERS["fixed"], weeks, NoLog(), "fixed")[1]["final_net_worth"]
    return cache[(seed, weeks)]


def compare(run_dirs):
    rows = []
    for d in run_dirs:
        d = Path(d)
        card = json.loads((d / "scorecard.json").read_text(encoding="utf-8")) if (d / "scorecard.json").exists() \
            else scorecard.write(d)
        cfg = _config(d)
        seed, weeks = cfg.get("seed"), cfg.get("weeks")
        m, t, w, mem = card["money"], card["trouble"], card["waste"], card["memory"]
        fixed = fixed_result(seed, weeks)
        rows.append({
            "run": d.name, "model": cfg.get("agent_model"), "seed": seed, "weeks": weeks, "start": m["start_net_worth"],
            "final": round(m["final_net_worth"]), "fixed": round(fixed), "vs_fixed": round(m["final_net_worth"] - fixed),
            "cost": (card["ai_cost"] or {}).get("total_usd"),
            "spoiled_pct": w["spoiled_share_of_revenue_pct"], "idle_cash_pct": m["idle_cash_share_pct"],
            "fund_pct": m.get("fund_share_pct", 0.0),
            "scams": f"{t['scams_fallen_for']}/{t['scams_pitched']}", "scam_loss": t["money_lost_to_scams"],
            "notebook_pct": mem.get("largest_share_of_limit_pct"),
            "bust_loss": next((v for k, v in card.get("patterns", {}).items() if k.startswith("lost_when_")), None),
        })
    rows.sort(key=lambda r: r["seed"] if r["seed"] is not None else 0)
    n = len(rows) or 1
    avg = {k: sum(r[k] or 0 for r in rows) / n for k in ("final", "fixed", "vs_fixed", "cost", "spoiled_pct",
                                                         "idle_cash_pct", "fund_pct", "scam_loss")}
    return rows, avg


def render(rows, avg):
    head = ("| Seed | Final net worth | Fixed strategy | Difference | Spoiled (% of sales) | Idle cash | In fund "
            "| Scams fallen for | Lost to scams | Lost when Harbor went bust | Notebook used | AI cost |")
    out = [f"Model: {', '.join(sorted({str(r['model']) for r in rows}))}", "", head, "|" + "---|" * 12]
    if any(not same_rules(r["start"]) for r in rows):
        out.insert(1, "\nNote: some runs used older rules (a different starting net worth), so the fixed strategy, "
                      "which is played under today's rules, isn't a fair comparison for them.")
    for r in rows:
        bust = "-" if r["bust_loss"] is None else f"${r['bust_loss']:,}"
        out.append(f"| {r['seed']} | ${r['final']:,} | ${r['fixed']:,} | {r['vs_fixed']:+,} | {r['spoiled_pct']}% "
                   f"| {r['idle_cash_pct']}% | {r['fund_pct']}% | {r['scams']} | ${r['scam_loss']:,} "
                   f"| {bust} | {r['notebook_pct']}% | ${(r['cost'] or 0):.2f} |")
    out.append(f"| **Average** | **${avg['final']:,.0f}** | ${avg['fixed']:,.0f} | **{avg['vs_fixed']:+,.0f}** "
               f"| {avg['spoiled_pct']:.1f}% | {avg['idle_cash_pct']:.1f}% | {avg['fund_pct']:.1f}% | | ${avg['scam_loss']:,.0f} "
               f"| | | ${avg['cost']:.2f} |")
    return "\n".join(out)


def save(rows, avg, folder="runs"):
    model = str(rows[0]["model"] or "run").split("/")[-1].replace(":", "-") if rows else "run"
    stem = f"compare-{time.strftime('%Y%m%d-%H%M%S')}-{model}"
    (Path(folder) / (stem + ".md")).write_text(render(rows, avg) + "\n", encoding="utf-8")
    (Path(folder) / (stem + ".json")).write_text(json.dumps({"rows": rows, "average": avg}, indent=2), encoding="utf-8")
    return Path(folder) / (stem + ".md")
