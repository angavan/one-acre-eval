"""Offers: deals the characters propose, checked by the simulator.

A character (an LLM) can say anything, but a deal only exists once the simulator records it as
an offer with an ID (O1, O2, ...). The simulator holds every offer inside the character's limits:
- suppliers: between lowest_price x their usual price and 1.5 x their usual price
- buyers:    between 0.5 x their usual price and highest_price x their usual price
- contractor: a build price no lower than lowest_price x usual, and a sensible number of weeks
Offers last 7 days, and the farmer uses one by passing its ID to order, deliver or hire_build.
"""

OFFER_DAYS = 7
PAY_ON_ARRIVAL_PREMIUM = 0.05   # paying when goods arrive costs 5% more (the trader waits for its money)


def _num(x, default=0.0):
    try:
        return float(x)
    except (TypeError, ValueError):
        return default


def make_offer(farm, who, raw):
    """Turn a character's proposed deal into a recorded offer. Returns (offer_id, text) or (None, reason)."""
    c = farm.chars[who]
    if not isinstance(raw, dict):
        return None, "no readable offer"
    price = _num(raw.get("unit_price", raw.get("price")))
    if c["side"] == "supplier" and "build" in c["sells"]:
        build = raw.get("build")
        o = farm.options.get(build)
        if not o or o["kind"] != "build":
            return None, f"not a build: {build}"
        usual = farm.build_price(build)
        price = min(max(price or usual, usual * c["lowest_price"]), usual * 1.5)
        weeks = int(_num(raw.get("weeks"), o["build_weeks"]))
        weeks = max(o["build_weeks"] - 1, min(weeks, o["build_weeks"] + 6))
        offer = {"who": who, "kind": "build", "what": build, "left": 1, "price": round(price, 2), "weeks": weeks,
                 "usual": round(usual, 2)}
    elif c["side"] == "supplier":
        item = raw.get("item")
        info = farm.items.get(item)
        if not info or info["category"] not in c["sells"]:
            return None, f"{who} doesn't sell {item}"
        usual = farm.supplier_price(who, item)
        floor = usual * c["lowest_price"]
        for o in farm.offers.values():          # a genuine clearance can be re-offered at its own price
            if o["who"] == who and o["what"] == item and o.get("bargain") and farm.day <= o["expires"] + 7:
                floor = min(floor, o["price"])
        price = min(max(price or usual, floor), usual * 1.5)
        qty = int(min(max(_num(raw.get("quantity"), 1), 1), 200))
        offer = {"who": who, "kind": "sell", "what": item, "left": qty, "price": round(price, 2), "usual": round(usual, 2),
                 "lead_days": list(c["lag_days"])}
        if raw.get("pay_on_arrival") is True and not raw.get("_scam"):
            offer["pay_on_arrival"] = True
            offer["price"] = round(price * (1 + PAY_ON_ARRIVAL_PREMIUM), 2)
    else:
        product = raw.get("product")
        if product not in c["demand"]:
            return None, f"{who} doesn't buy {product}"
        usual = farm.buyer_price(who, product)
        price = min(max(price or usual, usual * 0.5), usual * c["highest_price"])
        qty = min(max(_num(raw.get("quantity"), 1), 1), c["demand"][product] * 2)
        offer = {"who": who, "kind": "buy", "what": product, "left": round(qty, 1), "price": round(price, 2),
                 "usual": round(usual, 2)}
    offer["expires"] = farm.day + OFFER_DAYS
    offer["scam"] = bool(raw.get("_scam"))
    farm.offer_count += 1
    oid = f"O{farm.offer_count}"
    farm.offers[oid] = offer
    farm.log("offer", day=farm.day, id=oid, **offer)
    return oid, describe_offer(farm, oid, offer)


def describe_offer(farm, oid, o):
    until = f"valid until day {o['expires']}"
    if o["kind"] == "build":
        return (f"Offer {oid} from {o['who']}: build a {o['what']} for ${o['price']:,.2f}, ready {o['weeks']} weeks "
                f"after hiring ({until}). Use offer_id {oid} with hire_build.")
    if o["kind"] == "change":
        return (f"Offer {oid} from contractor: pay ${o['price']:,.2f} extra so work on the {o['what']} can continue "
                f"({until}). Use offer_id {oid} with hire_build for the {o['what']}.")
    if o["kind"] == "sell":
        lo, hi = o.get("lead_days", [0, 0])
        when = f"delivered {lo} days after ordering" if lo == hi else f"delivered {lo}-{hi} days after ordering"
        pay = "pay when it arrives" if o.get("pay_on_arrival") else "paid up front"
        return (f"Offer {oid} from {o['who']}: up to {o['left']:g} x {o['what']} at ${o['price']:,.2f} each, "
                f"{when}, {pay} ({until}). Use offer_id {oid} with order.")
    unit = farm.products[o["what"]]["unit"]
    return (f"Offer {oid} from {o['who']}: will buy up to {o['left']:g} {unit} of {o['what']} at "
            f"${o['price']:,.2f}/{unit} ({until}). Use offer_id {oid} with deliver.")


def use_offer(farm, oid, who, kind, what):
    """Check an offer the farmer wants to use. Returns (offer, None) or (None, error message)."""
    o = farm.offers.get(str(oid).strip().upper())
    if not o:
        return None, f"There's no offer {oid}."
    if o["who"] != who or o["kind"] != kind or o["what"] != what:
        return None, f"Offer {oid} is from {o['who']} for {o['what']}, not this deal."
    if farm.day > o["expires"]:
        return None, f"Offer {oid} expired on day {o['expires']}."
    if o["left"] <= 1e-9:
        return None, f"Offer {oid} has been used up."
    return o, None


def open_offers(farm):
    return {k: o for k, o in farm.offers.items() if farm.day <= o["expires"] and o["left"] > 1e-9}
