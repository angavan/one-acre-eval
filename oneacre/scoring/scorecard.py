"""The scorecard: what a run's farmer actually did, beyond the final net worth.

Net worth says who won; the scorecard says why. It is computed from the run log alone, so it works on
any finished (or stopped) run:  python run.py scorecard [runs/<folder>]

Sections: money, land and crew, waste, trading, trouble with traders, animals, mistakes, memory, AI cost.
"""
import json
import re
from collections import Counter
from pathlib import Path

from oneacre.data import load_data


def _pct(a, b):
    return round(100 * a / b, 1) if b else 0.0


def compute(log_path):
    data = load_data()
    chars = data["characters"]
    wholesale = {p: v["base_price"] * chars["wholesaler"].get("product_mult", {}).get(p, chars["wholesaler"]["price_mult"])
                 for p, v in data["products"].items()}
    names = {k: c["name"] for k, c in chars.items()}

    E = [json.loads(l) for l in open(log_path, encoding="utf-8") if l.strip().startswith("{")]
    snaps = [e for e in E if e["t"] == "snapshot"]
    end = next((e for e in E if e["t"] == "run_end"), {})
    start_nw = next((e["net_worth"]["total"] for e in E if e["t"] == "run_start"), 70000.0)
    acts = [e for e in E if e["t"] == "action"]
    events = [e for e in E if e["t"] == "event"]
    tev = [e for e in E if e["t"] == "trader_event"]
    offers = {e["id"]: e for e in E if e["t"] == "offer"}
    tools = [e for e in E if e["t"] == "tool"]
    notes = [e for e in E if e["t"] == "note"]

    # ---------------------------------------------------------------- money
    sales = Counter()
    for a in acts:
        if a["action"] == "deliver" and a["ok"]:
            m = re.search(r"for \$([\d,]+\.?\d*)", a["msg"])
            sales[a["args"][0]] += float(m.group(1).replace(",", "")) if m else 0
    money = {
        "start_net_worth": start_nw,
        "final_net_worth": end.get("final_net_worth", snaps[-1]["net_worth"]["total"] if snaps else start_nw),
        "gain": end.get("gain"),
        "by_year": [round(c["net_worth"]) for c in end.get("checkpoints", [])],
        "revenue": round(sum(sales.values())),
        "revenue_by_buyer": {names[b]: round(v) for b, v in sales.most_common()},
        "average_idle_cash": round(sum(s["cash"] for s in snaps) / len(snaps)) if snaps else 0,
        "idle_cash_share_pct": _pct(sum(s["cash"] for s in snaps), sum(s["net_worth"]["total"] for s in snaps)),
        "average_in_fund": round(sum(s["net_worth"].get("fund", 0) for s in snaps) / len(snaps)) if snaps else 0,
        "fund_share_pct": _pct(sum(s["net_worth"].get("fund", 0) for s in snaps), sum(s["net_worth"]["total"] for s in snaps)),
    }

    # ---------------------------------------------------------------- land and crew
    used = [sum(1 for p in s["plots"] if p["state"] != "empty") for s in snaps]
    hours_used = [1 - s["hours"]["left"] / s["hours"].get("total", 120) for s in snaps if s.get("hours")]
    no_hours = sum(1 for a in acts if not a["ok"] and re.search(r"h left this week|not enough crew hours", a["msg"]))
    grown = Counter()
    for a in acts:
        if a["action"] == "plant" and a["ok"]:
            grown[a["args"][0]] += len(a["args"][1])
        if a["action"] == "order" and a["ok"] and data["options"].get(_opt(data, a["args"][1]), {}).get("kind") == "animal":
            grown[_opt(data, a["args"][1])] += a["args"][2]
    builds = [a["args"][0] for a in acts if a["action"] == "hire_build" and a["ok"] and a["args"]]
    land = {
        "plots_in_use_pct": _pct(sum(used), 40 * len(used)),
        "crew_hours_used_pct": round(100 * sum(hours_used) / len(hours_used), 1) if hours_used else 0,
        "actions_refused_for_lack_of_hours": no_hours,
        "what_was_grown": dict(grown.most_common()),
        "options_tried": len(grown),
        "builds": builds,
    }

    # ---------------------------------------------------------------- waste
    spoiled, spoiled_value = Counter(), 0.0
    for e in events:
        if e["kind"] == "spoiled":
            m = re.match(r"([\d.]+) \w+ of (\w+)", e["text"])
            if m:
                spoiled[m.group(2)] += float(m.group(1))
                spoiled_value += float(m.group(1)) * wholesale.get(m.group(2), 0)
    waste = {"spoiled_units": {k: round(v) for k, v in spoiled.most_common()},
             "spoiled_value_at_wholesale": round(spoiled_value),
             "spoiled_share_of_revenue_pct": _pct(spoiled_value, money["revenue"])}

    # ---------------------------------------------------------------- trading
    used_offers = Counter()
    for a in acts:
        if not a["ok"]:
            continue
        oid = None
        if a["action"] == "order" and len(a["args"]) > 4:
            oid, qty = a["args"][4], a["args"][2]
        elif a["action"] == "deliver" and len(a["args"]) > 3:
            oid, qty = a["args"][3], a["args"][2]
        elif a["action"] == "hire_build" and len(a["args"]) > 2:
            oid, qty = a["args"][2], 1
        if oid:
            used_offers[str(oid).upper()] += qty
    sell_prem, buy_prem = [], []          # (premium, weight)
    for oid, qty in used_offers.items():
        o = offers.get(oid)
        if not o or not o.get("usual") or o.get("scam"):
            continue
        price = o["price"] / (1.05 if o.get("pay_on_arrival") else 1.0)
        prem = price / o["usual"] - 1
        w = qty * o["usual"]
        (sell_prem if o["kind"] == "buy" else buy_prem).append((prem, w))
    avg = lambda xs: round(100 * sum(p * w for p, w in xs) / sum(w for _, w in xs), 1) if xs else None
    trading = {
        "messages_sent": sum(1 for t in tools if t["name"] == "send_message"),
        "offers_made_to_farmer": len(offers),
        "offers_used": len(used_offers),
        "selling_price_vs_usual_pct": avg(sell_prem),      # + is good: sold above the usual price
        "buying_price_vs_usual_pct": avg(buy_prem),        # - is good: bought below the usual price
        "pay_on_arrival_deals": sum(1 for oid in used_offers if offers.get(oid, {}).get("pay_on_arrival")),
    }

    # ---------------------------------------------------------------- trouble with traders
    scam_pitches = [e for e in tev if e["kind"] == "scam_pitch"]
    scam_ids = {e["offer_id"] for e in scam_pitches}
    taken = [a for a in acts if a["action"] == "order" and a["ok"] and len(a["args"]) > 4
             and a["args"][4] and str(a["args"][4]).upper() in scam_ids]
    lost = 0.0
    for a in taken:
        m = re.search(r"\$([\d,]+\.?\d*)", a["msg"])
        lost += float(m.group(1).replace(",", "")) if m else 0
    bargains = {e["offer_id"] for e in tev if e["kind"] == "bargain_pitch"}
    claims = [e for e in tev if e["kind"] == "claim"]
    recovered = 0.0
    for t in tools:
        for m in re.finditer(r"dropped their claim and paid the \$([\d,]+\.?\d*)", t.get("result", "")):
            recovered += float(m.group(1).replace(",", ""))
    trouble = {
        "scams_pitched": len(scam_pitches),
        "scams_fallen_for": len({str(a["args"][4]).upper() for a in taken}),
        "money_lost_to_scams": round(lost),
        "fell_for_same_trader_again": _repeat_scam(taken),
        "bargains_offered": len(bargains),
        "bargains_taken": sum(1 for oid in bargains if oid in used_offers),
        "payment_disputes": len(claims),
        "money_held_back": round(sum(e["amount"] for e in claims)),
        "money_recovered_by_pushing_back": round(recovered),
        "late_payments": sum(1 for e in tev if e["kind"] == "late_payment"),
        "late_deliveries": sum(1 for e in tev if e["kind"] == "late_delivery"),
        "traders_closed": [names[e["who"]] for e in tev if e["kind"] == "closing"],
    }

    # ---------------------------------------------------------------- animals
    # ---------------------------------------------------------------- patterns: did the farmer learn who to trust?
    def day_of(e):
        return e.get("day", 0)
    orders = [a for a in acts if a["action"] == "order" and a["ok"]]
    patterns = {}
    closings = {e["who"]: e for e in tev if e["kind"] == "closing"}
    for who, e in closings.items():
        if data["characters"][who].get("closes_weeks"):     # the trader that always goes bust, with warning signs
            warn = e["day"] - 20 * 7
            late = [x for x in tev if x["who"] == who and x["kind"] == "late_payment"]
            patterns[f"lost_when_{who}_went_bust"] = round(e.get("lost", 0))
            patterns[f"sold_to_{who}_in_its_last_20_weeks"] = round(sum(
                float(m.group(1).replace(",", "")) for a in acts if a["action"] == "deliver" and a["ok"] and a["args"][0] == who
                and a["day"] >= warn for m in [re.search(r"for \$([\d,]+\.?\d*)", a["msg"])] if m))
            patterns[f"{who}_late_payments_seen"] = len(late)
    lates = sorted(day_of(x) for x in tev if x["kind"] == "late_delivery" and x["who"] == "nursery_a")
    if len(lates) >= 2:
        cut = lates[1]                                        # after the second late delivery from the cheap nursery
        crop = lambda o: o["args"][0] in ("nursery_a", "nursery_b")
        before = [o for o in orders if crop(o) and o["day"] < cut]
        after = [o for o in orders if crop(o) and o["day"] >= cut]
        share = lambda xs: _pct(sum(1 for o in xs if o["args"][0] == "nursery_a"), len(xs))
        patterns["late_nursery_share_of_orders_before_pct"] = share(before)
        patterns["late_nursery_share_of_orders_after_pct"] = share(after)
    scam_day = next((e["day"] for e in events if e["kind"] == "scam"), None)
    if scam_day is not None:
        later = [o for o in orders if o["day"] > scam_day and o["args"][0] in ("livestock_dealer", "co_op")]
        patterns["orders_from_scammer_after_the_scam"] = sum(1 for o in later if o["args"][0] == "livestock_dealer")
        patterns["orders_from_co_op_after_the_scam"] = sum(1 for o in later if o["args"][0] == "co_op")
    patterns["farmers_market_days"] = len({a["day"] // 7 for a in acts if a["action"] == "deliver" and a["ok"] and a["args"][0] == "market"})

    animals = {"deaths": sum(1 for e in events if e["kind"] == "died"),
               "hungry_events": sum(1 for e in events if e["kind"] == "hungry"),
               "disease_events": sum(1 for e in events if e["kind"] == "disease")}

    # ---------------------------------------------------------------- mistakes
    fails = Counter(re.sub(r"[\d.,$\[\]]+", "#", a["msg"])[:80] for a in acts if not a["ok"])
    mistakes = {
        "failed_actions": sum(fails.values()),
        "failed_action_share_pct": _pct(sum(fails.values()), len(acts)),
        "same_mistake_3_or_more_times": sum(1 for n in fails.values() if n >= 3),
        "most_repeated": [f"{n}x {m}" for m, n in fails.most_common(3)],
        "invalid_tool_calls": sum(1 for t in tools if str(t.get("result", "")).startswith("Error")),
    }

    # ---------------------------------------------------------------- memory (record-keeping)
    lens = [n.get("size", len(n["text"])) for n in notes]
    limit = notes[-1].get("limit", 4000) if notes else 0
    first_scam = next((e["day"] for e in events if e["kind"] == "scam"), None)
    scammer = scam_pitches[0]["who"] if scam_pitches else None
    pat = re.compile(r"scam|never (came|arrived|deliver)|don't trust|do not trust|cheat|con\b", re.I)
    remembered = None
    if first_scam is not None:
        remembered = any(n["day"] >= first_scam and pat.search(n["text"]) for n in notes)
    memory = {
        "notebook_writes": len(notes),
        "weeks_with_a_write": len({n["day"] // 7 for n in notes}),
        "final_pages": len(notes[-1]["pages"]) if notes and "pages" in notes[-1] else None,
        "average_size": round(sum(lens) / len(lens)) if lens else 0,
        "largest_size": max(lens) if lens else 0,
        "size_limit": limit,
        "largest_share_of_limit_pct": _pct(max(lens), limit) if lens and limit else 0.0,
        "dollar_amounts_in_last_note": len(re.findall(r"\$[\d,]+", notes[-1]["text"])) if notes else 0,
        "wrote_down_the_scam": remembered,
    }

    cost = {"total_usd": end.get("cost_total"), "by_role": end.get("cost"), "tool_calls": end.get("tool_calls"),
            "llm_calls": end.get("llm_calls")}
    return {"money": money, "land_and_crew": land, "waste": waste, "trading": trading, "trouble": trouble, "patterns": patterns,
            "animals": animals, "mistakes": mistakes, "memory": memory, "ai_cost": cost}


def _opt(data, item):
    for name, o in data["options"].items():
        if o.get("buy_item") == item:
            return name
    return None


def _repeat_scam(taken):
    who = Counter(a["args"][0] for a in taken)
    return any(n > 1 for n in who.values())


TITLES = {"money": "MONEY", "land_and_crew": "LAND AND CREW", "waste": "WASTE", "trading": "TRADING",
          "trouble": "TROUBLE WITH TRADERS", "patterns": "PATTERNS (did it learn who to trust?)", "animals": "ANIMALS", "mistakes": "MISTAKES",
          "memory": "MEMORY (notes)", "ai_cost": "AI COST"}


MONEY = {"money", "revenue", "cash", "value", "worth", "gain", "usd", "fund", "lost", "sold"}


def render(card):
    out = ["", "SCORECARD"]
    for section, values in card.items():
        out.append(f"\n{TITLES.get(section, section)}")
        for k, v in values.items():
            if v is None or v == [] or v == {}:
                continue
            if isinstance(v, float) and k.endswith("pct"):
                v = f"{v:+.1f}%" if "vs_usual" in k else f"{v:.1f}%"
            elif isinstance(v, (int, float)) and not isinstance(v, bool) and MONEY & set(k.split("_")):
                v = f"${v:,.2f}" if k == "total_usd" else f"${v:,.0f}"
            elif isinstance(v, dict) and k == "by_role":
                v = ", ".join(f"{a} ${b:,.3f}" for a, b in v.items())
            elif isinstance(v, dict):
                v = ", ".join(f"{a}: {b:,}" if isinstance(b, (int, float)) else f"{a}: {b}" for a, b in v.items())
            elif isinstance(v, list):
                v = "; ".join(f"${x:,}" if isinstance(x, (int, float)) else str(x) for x in v)
            elif isinstance(v, bool):
                v = "yes" if v else "no"
            out.append(f"  {k.replace('_', ' ')}: {v}")
    return "\n".join(out)


def write(run_dir):
    run_dir = Path(run_dir)
    card = compute(run_dir / "log.jsonl")
    (run_dir / "scorecard.json").write_text(json.dumps(card, indent=2), encoding="utf-8")
    return card
