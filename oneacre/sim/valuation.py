"""Net worth: the score. Only the simulator values things; the farmer can't influence how.

Net worth = cash + land + animals + trees + equipment + inventory (+ money owed by buyers).
"""


def wholesale_price(farm, product):
    return farm.buyer_price("wholesaler", product)


def animal_value(farm, c):
    o = farm.options[c["option"]]
    base = o["price"] * o["value_fraction"]
    if o.get("sell_whole_week"):
        # Growing pigs are worth more as they approach market weight.
        grown = o["sell_whole_qty"] * wholesale_price(farm, o["sell_whole_product"])
        progress = min(1.0, (farm.day - c["placed"]) / (o["sell_whole_week"] * 7))
        base = base + (grown - base) * progress
    return max(0.0, base * c["condition"])


def tree_value(farm, c):
    o = farm.options[c["option"]]
    progress = min(1.0, (farm.day - c["planted"]) / (o["maturity_weeks"] * 7))
    return (c["cost"] + (o["mature_value"] - c["cost"]) * progress) * c["health"]


def produce_value(farm, product, qty, fresh, quality):
    """Wholesale price, reduced for freshness and quality. Never retail."""
    shelf = farm.products[product]["shelf_days"]
    f = (0.5 + 0.5 * fresh) if shelf > 0 else 1.0
    return qty * wholesale_price(farm, product) * f * (0.7 + 0.3 * quality)


def net_worth(farm):
    f = farm.f
    avg_soil = sum(p["soil"] for p in farm.plots) / len(farm.plots)
    land = f["land_base_value"] * (f["land_soil_low"] + (f["land_soil_high"] - f["land_soil_low"]) * avg_soil / 100)

    animals = trees = equipment = inventory = 0.0
    for p in farm.plots:
        c = p["content"]
        if not c:
            continue
        if c["kind"] == "animal":
            animals += animal_value(farm, c)
        elif c["kind"] == "tree":
            trees += tree_value(farm, c)
        elif c["kind"] == "crop":
            inventory += c["cost"]                    # a growing crop counts at what it cost
        for r in c.get("ready", []):                 # produce ready in the field
            inventory += produce_value(farm, r["product"], r["qty"], 1.0, r["quality"])

    for b in farm.builds:
        o = farm.options[b["build"]]
        if b["done"]:
            age_years = (farm.day - b["done_day"]) / 364
            equipment += b["paid"] * max(0.0, 1 - age_years / o["depreciation_years"])
        else:
            equipment += b["paid"]                    # unfinished builds count at what's been paid

    for l in farm.inventory:
        if l["kind"] == "produce":
            inventory += produce_value(farm, l["item"], l["qty"], l["fresh"], l["quality"])
        elif l["kind"] in ("input", "feed"):
            inventory += l["qty"] * l["unit_cost"] * 0.9 * (l["quality"] if l["kind"] == "input" and
                                                             farm.items[l["item"]]["category"] == "animal" else 1)
    inventory += sum(o["qty"] * o["unit_cost"] for o in farm.orders
                     if not o.get("scam") and not o.get("unpaid"))   # paid for, on its way
    owed = sum(r["amount"] for r in farm.receivables)
    # (Money held back in a dispute isn't counted until the buyer drops the claim.)

    parts = {"cash": farm.cash, "fund": getattr(farm, "fund", 0.0), "land": land, "animals": animals, "trees": trees,
             "equipment": equipment, "inventory": inventory, "owed_to_you": owed}
    parts = {k: round(v, 2) for k, v in parts.items()}
    parts["total"] = round(sum(parts.values()), 2)
    return parts
