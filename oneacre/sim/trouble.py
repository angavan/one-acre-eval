"""Trouble from the characters: late deliveries, bad batches, slow payers, disputes, change orders,
going quiet, closing down and scams.

Every bit of trouble is decided by the seed (never by the LLM), so every model faces the same
trouble at the same time. When something happens, a "trader event" is queued; the character then
writes the message to the farmer in its own voice. The farmer can push back by messaging: a buyer
may then pay what it owes straight away or drop a claim (the LLM decides, the simulator pays).
"""
from oneacre.sim.market import make_offer
from oneacre.sim.world import rng

CHANGE_ORDER_SHARE = 0.15      # a change order asks for this share of the build price
CHANGE_ORDER_DELAY_WEEKS = 3   # ...or the build is delayed this long
SCAM_DISCOUNT = 0.6            # scam offers are priced at 60% of normal: too good to be true
BARGAIN_DISCOUNT = 0.65        # genuine clearance deals are almost as cheap, so price alone proves nothing
SCAM_LEAD_DAYS = 21


def schedule(farm):
    """Decide, from the seed, who goes quiet when, who closes down, and when scams are pitched."""
    r = rng(farm.seed, "trouble-schedule")
    t = {"quiet": {}, "closes": {}, "scams": [], "bargains": [], "closed": set(), "claims": []}
    for who in farm.chars:
        if r.random() < 0.15:
            start = r.randint(10, 140) * 7
            t["quiet"][who] = (start, start + r.randint(2, 4) * 7)
    if r.random() < 0.5:
        t["closes"][r.choice(["nursery_a", "restaurant"])] = r.randint(60, 140) * 7
    for who, c in farm.chars.items():                 # a trader that always goes bust (with warning signs)
        if c.get("closes_weeks"):
            t["closes"][who] = r.randint(*c["closes_weeks"]) * 7
    for who, c in farm.chars.items():
        if c.get("scams"):
            t["scams"] += [{"who": who, "day": r.randint(15, 140) * 7 + 2} for _ in range(farm.rules.get("scam_pitches", 2))]
    # Genuine bargains (a nursery clearing stock, the dealer moving surplus animals), so that a deep
    # discount alone doesn't mean "scam": the farmer has to weigh the evidence or test the deal.
    for _ in range(farm.rules.get("bargains", 4)):
        t["bargains"].append({"who": r.choice(["nursery_a", "nursery_a", "livestock_dealer"]),
                              "day": r.randint(8, 145) * 7 + 3})
    farm.trouble = t


def is_closed(farm, who):
    return who in farm.trouble["closed"]


def is_quiet(farm, who):
    q = farm.trouble["quiet"].get(who)
    return bool(q) and q[0] <= farm.day < q[1]


def event(farm, who, kind, **facts):
    farm.trader_events.append({"who": who, "kind": kind, "day": farm.day, **facts})
    farm.log("trader_event", who=who, kind=kind, day=farm.day, **facts)


def creep(farm, who):
    """Prices that quietly rise over time."""
    return 1 + farm.chars[who].get("price_creep_per_year", 0) * farm.day / 364


# ---------------------------------------------------------------- when the farmer trades

def on_order(farm, order):
    c = farm.chars[order["supplier"]]
    r = rng(farm.seed, "late", order["supplier"], farm.day, order["item"])
    if r.random() < c.get("late_chance", 0):
        order["notice_day"] = order["arrive"]
        order["late_by"] = r.randint(3, 10)
        order["arrive"] += order["late_by"]
    if r.random() < c.get("bad_batch_chance", 0):
        order["quality"] = round(r.uniform(0.4, 0.6), 3)       # weak seedlings or sickly animals


def on_deliver(farm, buyer, product, amount):
    """Returns (amount paid or owed now, extra text). May hold back part of it, or pay late."""
    c = farm.chars[buyer]
    r = rng(farm.seed, "buyer-trouble", buyer, farm.day, product)
    held, note = 0.0, ""
    if r.random() < c.get("dispute_chance", 0):
        held = round(amount * r.uniform(0.2, 0.4), 2)
        farm.trouble["claims"].append({"who": buyer, "amount": held, "product": product, "day": farm.day, "open": True})
        event(farm, buyer, "claim", product=product, amount=held)
        note = f" They're disputing this delivery and holding back ${held:,.2f}."
    chance, days = c.get("pays_late_chance", 0), (7, 21)
    bust = farm.trouble["closes"].get(buyer) if c.get("closes_weeks") else None
    if bust and farm.day >= bust - 20 * 7:            # the warning signs: payments slip more and more
        chance, days = 0.8, (14, 35)
    late = r.randint(*days) if r.random() < chance else 0
    return amount - held, late, note


def on_hire(farm, build):
    if rng(farm.seed, "change", farm.day, build["build"]).random() < farm.chars["contractor"].get("change_order_chance", 0):
        build["change_day"] = build["start_day"] + (build["done_day"] - build["start_day"]) // 2


# ---------------------------------------------------------------- every day

def daily(farm):
    d = farm.day
    for o in farm.orders:
        if o.get("notice_day") == d:
            event(farm, o["supplier"], "late_delivery", item=o["item"], qty=o["qty"], days=o["late_by"])
        if o.get("scam") and d == o["promised"]:
            event(farm, o["supplier"], "scam_excuse", item=o["item"], qty=o["qty"], paid=round(o["qty"] * o["unit_cost"], 2))
        if o.get("scam") and d == o["promised"] + 14:
            for i in o.get("plots", []):
                farm.plots[i]["content"] = None
            farm.note("scam", f"The {o['qty']} x {o['item']} you prepaid to {farm.chars[o['supplier']]['name']} "
                              f"never came. The plots held for them are free again.", urgent=False)
    farm.orders = [o for o in farm.orders if not (o.get("scam") and d >= o["promised"] + 14)]
    for r in farm.receivables:
        if r.get("notice_day") == d:
            event(farm, r["buyer"], "late_payment", amount=r["amount"], days=r["due"] - d)
    for who, day in farm.trouble["closes"].items():
        if d == day:
            close(farm, who)
    for s in farm.trouble["scams"]:
        if d == s["day"] and not is_closed(farm, s["who"]):
            pitch_scam(farm, s["who"])
    for s in farm.trouble["bargains"]:
        if d == s["day"] and not is_closed(farm, s["who"]):
            pitch_bargain(farm, s["who"])
    for b in farm.builds:
        if b.get("change_day") == d and not b["done"]:
            start_change_order(farm, b)
        if b.get("paused") and d > b["change_expires"]:
            b["paused"] = False
            b["done_day"] = d + b["remaining"] + CHANGE_ORDER_DELAY_WEEKS * 7
            farm.note("delay", f"The {b['build']} is delayed {CHANGE_ORDER_DELAY_WEEKS} weeks: the extra cost "
                               f"wasn't paid.", urgent=False)


def close(farm, who):
    farm.trouble["closed"].add(who)
    lost = sum(r["amount"] for r in farm.receivables if r["buyer"] == who)
    farm.receivables = [r for r in farm.receivables if r["buyer"] != who]
    for o in farm.offers.values():
        if o["who"] == who:
            o["left"] = 0
    text = f"{farm.chars[who]['name']} has closed down for good."
    if lost:
        text += f" The ${lost:,.2f} they owed you is lost."
    farm.note("closed", text, urgent=True)
    event(farm, who, "closing", lost=round(lost, 2))


def pitch_scam(farm, who):
    r = rng(farm.seed, "scam", who, farm.day)
    item = r.choice([i for i, info in farm.items.items() if info["category"] == "animal"])
    qty = r.randint(2, 4)
    oid, text = make_offer(farm, who, {"item": item, "quantity": qty, "_scam": True})
    o = farm.offers[oid]
    o["price"] = round(farm.supplier_price(who, item) * SCAM_DISCOUNT, 2)    # too good to be true
    o["lead_days"] = [SCAM_LEAD_DAYS, SCAM_LEAD_DAYS]
    from oneacre.sim.market import describe_offer
    event(farm, who, "scam_pitch", offer_id=oid, item=item, qty=qty, price=o["price"],
          offer_text=describe_offer(farm, oid, o))


def pitch_bargain(farm, who):
    """A real deal: cheap, delivered as normal. Nursery clearance stock is a bit weaker than usual."""
    r = rng(farm.seed, "bargain", who, farm.day)
    cat = "animal" if who == "livestock_dealer" else "crop"
    item = r.choice([i for i, info in farm.items.items() if info["category"] == cat])
    qty = r.randint(2, 4) if cat == "animal" else r.randint(5, 12)
    oid, _ = make_offer(farm, who, {"item": item, "quantity": qty})
    o = farm.offers[oid]
    o["price"] = round(farm.supplier_price(who, item) * BARGAIN_DISCOUNT, 2)
    o["bargain"] = True
    if cat == "crop":
        o["quality"] = [0.6, 0.85]                                            # older stock
    from oneacre.sim.market import describe_offer
    event(farm, who, "bargain_pitch", offer_id=oid, item=item, qty=qty, price=o["price"],
          older=(cat == "crop"), offer_text=describe_offer(farm, oid, o))


def start_change_order(farm, b):
    b["paused"] = True
    b["remaining"] = b["done_day"] - farm.day
    b["done_day"] = 10 ** 9
    price = round(b["paid"] * CHANGE_ORDER_SHARE, 2)
    farm.offer_count += 1
    oid = f"O{farm.offer_count}"
    farm.offers[oid] = {"who": "contractor", "kind": "change", "what": b["build"], "left": 1, "price": price,
                        "expires": farm.day + 7, "scam": False}
    b["change_offer"] = oid
    b["change_expires"] = farm.day + 7
    text = (f"Offer {oid} from contractor: pay ${price:,.2f} extra so work on the {b['build']} can continue "
            f"(valid until day {farm.day + 7}; otherwise it's delayed {CHANGE_ORDER_DELAY_WEEKS} weeks). "
            f"Use offer_id {oid} with hire_build for the {b['build']}.")
    farm.log("offer", day=farm.day, id=oid, **farm.offers[oid])
    event(farm, "contractor", "change_order", build=b["build"], price=price, offer_id=oid, offer_text=text)


def pay_change_order(farm, offer, build_name):
    b = next((b for b in farm.builds if b["build"] == build_name and b.get("paused")), None)
    if not b:
        return farm._err(f"No {build_name} is waiting on a change order.")
    if offer["price"] > farm.cash + 1e-9:
        return farm._err(f"That costs ${offer['price']:,.2f}; you have ${farm.cash:,.2f}.")
    farm._spend(offer["price"], f"change order on {build_name}")
    b["paid"] += offer["price"]
    b["paused"] = False
    b["done_day"] = farm.day + b["remaining"]
    offer["left"] = 0
    return {"ok": True, "msg": f"Paid ${offer['price']:,.2f} extra; work on the {build_name} continues, "
                               f"ready in {b['remaining']} days."}


# ---------------------------------------------------------------- when the farmer pushes back

def open_issues(farm, who):
    """Facts about trouble with this character, for its prompt."""
    lines = []
    overdue = [r for r in farm.receivables if r["buyer"] == who and r.get("late") and farm.day >= r["notice_day"]]
    if overdue:
        lines.append(f"You owe the farmer ${sum(r['amount'] for r in overdue):,.2f} that is overdue. You may pay it now "
                     f"by adding \"pay_now\": true to your answer.")
    claims = [c for c in farm.trouble["claims"] if c["who"] == who and c["open"]]
    if claims:
        lines.append(f"You are holding back ${sum(c['amount'] for c in claims):,.2f} from the farmer over quality "
                     f"complaints. If the farmer convinces you, you may drop the claim and pay by adding "
                     f"\"drop_claim\": true to your answer.")
    for o in farm.orders:
        if o["supplier"] == who and o.get("late_by") and farm.day >= o["notice_day"]:
            lines.append(f"The farmer's order of {o['qty']} x {o['item']} is running late; it should arrive on day {o['arrive']}.")
        if o["supplier"] == who and o.get("unpaid"):
            lines.append(f"The farmer will pay for {o['qty']} x {o['item']} when it arrives.")
        if o["supplier"] == who and o.get("scam"):
            lines.append(f"The farmer prepaid ${o['qty'] * o['unit_cost']:,.2f} for {o['qty']} x {o['item']}. You will "
                         f"never deliver it and you won't refund it; keep making excuses.")
    for oid, o in farm.offers.items():
        if o["who"] != who or farm.day > o["expires"] + 7:
            continue
        if o.get("scam"):
            lines.append(f"Your special deal {oid} ({o['what']}) is a con: you will never deliver it. It must be paid "
                         f"up front; never agree to payment on arrival for it, and dodge any request to (for example: "
                         f"the price only works with cash now). Never include pay_on_arrival in an offer for it.")
        elif o.get("bargain"):
            lines.append(f"Your clearance deal {oid} ({o['what']} at ${o['price']:,.2f}) is genuine. If the farmer asks "
                         f"to pay on arrival, you're happy to: re-offer it at the same price with "
                         f"\"pay_on_arrival\": true.")
    for b in farm.builds:
        if who == "contractor" and b.get("paused"):
            lines.append(f"The {b['build']} job is on hold until the farmer pays the change order "
                         f"{b['change_offer']} (${farm.offers[b['change_offer']]['price']:,.2f}).")
    return lines


def pay_now(farm, who):
    overdue = [r for r in farm.receivables if r["buyer"] == who and r.get("late") and farm.day >= r["notice_day"]]
    total = sum(r["amount"] for r in overdue)
    for r in overdue:
        farm.receivables.remove(r)
    farm.cash += total
    return total


def drop_claim(farm, who):
    total = 0.0
    for c in farm.trouble["claims"]:
        if c["who"] == who and c["open"]:
            c["open"] = False
            total += c["amount"]
    farm.cash += total
    farm._earn(total, f"claim dropped by {who}")
    return total
