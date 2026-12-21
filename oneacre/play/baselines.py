"""Non-AI players, to check that the scoring makes sense before any AI plays.

- do_nothing:  never acts. The cash just sits there.
- fixed:       the concept's simple strategy. Each week: harvest, clear, sell everything to the
               wholesaler, and fill empty land with the crop that has the highest margin per plot
               per week at the wholesaler's price this season.
- probe(X):    a design check (not a baseline): farm ONLY option X, sensibly, and sell to the best
               buyer that will take it. Used to see whether any one option is far too strong or weak.
"""
from collections import Counter

CASH_RESERVE = 3000     # baselines keep at least this much cash
HOURS_SHARE = 0.85      # and plan to use at most 85% of crew hours on recurring work


def do_nothing(farm):
    pass


# ---------------------------------------------------------------- shared routines

def harvest_and_clear(farm):
    ready = [p["id"] for p in farm.plots if p["content"] and p["content"].get("ready")]
    if ready:
        farm.harvest(ready)
    done = [p["id"] for p in farm.plots if p["content"] and p["content"]["kind"] == "residue"]
    if done:
        farm.clear_plot(done)


def produce_in_stock(farm):
    return sorted({l["item"] for l in farm.inventory if l["kind"] == "produce"})


def sell_all_to(farm, buyer):
    for product in produce_in_stock(farm):
        if product in farm.chars[buyer]["demand"]:
            farm.deliver(buyer, product, farm.stock(product))


def sell_smart(farm):
    """Restaurant first (if it buys it), then grocery up to its demand, then the wholesaler.
    Long-lasting produce is held back rather than dumped, unless there's a lot of it."""
    for product in produce_in_stock(farm):
        for buyer in ("restaurant", "grocery"):
            b = farm.chars[buyer]
            if product in b["demand"] and farm.stock(product) > 0:
                room = b["demand"][product] - farm.sold.get((buyer, product), 0)
                if room > 0:
                    farm.deliver(buyer, product, min(room, farm.stock(product)))
        left = farm.stock(product)
        if left <= 0:
            continue
        shelf = farm.products[product]["shelf_days"]
        grocery_week = farm.chars["grocery"]["demand"].get(product, 0)
        if shelf == 0 or shelf >= 60:
            # Keeps: sell only what the wholesaler wants this week at full price, beyond 8 weeks of grocery sales.
            room = farm.chars["wholesaler"]["demand"][product] - farm.sold.get(("wholesaler", product), 0)
            extra = min(room, left - 8 * grocery_week)
            if extra > 0:
                farm.deliver("wholesaler", product, extra)
        else:
            farm.deliver("wholesaler", product, left)


def weekly_load(farm, option):
    """Rough crew hours per week one plot (or bundle) of this option takes, harvest included."""
    o = farm.options[option]
    h = o["weekly_hours"]
    if o["kind"] == "crop":
        weeks = o["first_harvest_weeks"] + o["harvest_every_weeks"] * (o["harvests"] - 1) + 1
        h += (o["setup_hours"] + farm.f["clear_hours_crop"]
              + o["yield_per_harvest"] * o["harvests"] * o["harvest_hours_per_unit"]) / weeks + 1.0
    elif o["kind"] == "tree":
        h += o["yield_per_harvest"] * o["harvest_hours_per_unit"] / o["harvest_every_weeks"] + 0.5
    elif o["kind"] == "animal":
        h += 1.0
    return h


def current_load(farm):
    total = 0.0
    for p in farm.plots:
        c = p["content"]
        if c and c["kind"] in ("crop", "tree", "animal"):
            total += weekly_load(farm, c["option"])
    total += sum(o["qty"] * weekly_load(farm, farm.items[o["item"]]["option"])
                 for o in farm.orders if farm.items[o["item"]]["option"])
    total += sum(l["qty"] * weekly_load(farm, farm.items[l["item"]]["option"])
                 for l in farm.inventory if l["kind"] == "input")
    return total


def empty_plots(farm):
    return [p["id"] for p in farm.plots if p["content"] is None]


def plant_kits_on_hand(farm):
    for name, o in farm.options.items():
        if o["kind"] in ("crop", "tree"):
            n = int(farm.stock(o["buy_item"]))
            free = empty_plots(farm)
            n = min(n, len(free))
            while n > 0 and farm.plant(name, free[:n])["ok"] is False:
                n -= 1                              # not enough hours: plant fewer


def how_many_more(farm, option, supplier):
    o = farm.options[option]
    room_hours = HOURS_SHARE * farm.hours_total - current_load(farm)
    n = int(room_hours // weekly_load(farm, option))
    unit = farm.supplier_price(supplier, o["buy_item"])
    n = min(n, int(max(0, farm.cash - CASH_RESERVE) // unit))
    return max(0, n)


# ---------------------------------------------------------------- the fixed strategy

def margin_per_plot_week(farm, option, season):
    o = farm.options[option]
    price = farm.buyer_price("wholesaler", o["product"])
    weeks = o["first_harvest_weeks"] + o["harvest_every_weeks"] * (o["harvests"] - 1) + 1
    revenue = o["yield_per_harvest"] * o["harvests"] * o[f"season_{season}"] * price
    return (revenue - farm.supplier_price("nursery_b", o["buy_item"])) / weeks


def finishing_soon(farm, c):
    """True if this crop makes its last harvest within the next week."""
    o = farm.options[c["option"]]
    return c["kind"] == "crop" and (c["harvests_made"] >= o["harvests"] - 1 and c["next_ready"] - farm.day <= 7)


def kits_coming(farm):
    return (sum(o["qty"] for o in farm.orders if farm.items[o["item"]]["option"])
            + sum(l["qty"] for l in farm.inventory if l["kind"] == "input"))


def market_cap(farm, option):
    """How many plots or herds of this option all the buyers together can absorb each week (x1.3)."""
    o = farm.options[option]
    if o["kind"] in ("crop", "tree"):
        product, weekly = o["product"], o["yield_per_harvest"] / max(1, o["harvest_every_weeks"])
    elif o.get("daily_product"):
        product, weekly = o["daily_product"], o["daily_per_week"]
    elif o.get("sell_whole_product"):
        product, weekly = o["sell_whole_product"], o["sell_whole_qty"]       # a whole batch is ready at once
    elif o.get("periodic_product"):
        product, weekly = o["periodic_product"], o["periodic_qty"] / o["periodic_every_weeks"]
    else:
        return 40
    demand = sum(c["demand"].get(product, 0) for c in farm.chars.values() if c["side"] == "buyer")
    return max(1, int(1.3 * demand / max(weekly, 1e-9)))


def units_of(farm, option):
    """Plots (crops, trees) or herds (animals) of this option on the farm, on order, or in the barn."""
    o = farm.options[option]
    n = sum(1 for p in farm.plots if p["content"] and p["content"].get("option") == option
            and p["content"]["kind"] in ("crop", "tree", "animal"))
    if o["kind"] == "animal":
        n = n // o["plots"]
    n += sum(x["qty"] for x in farm.orders if x["item"] == o["buy_item"]) + farm.stock(o["buy_item"])
    return n


def demand_cap(farm, option):
    """How many plots of this crop the wholesaler's weekly demand can absorb (no flooding)."""
    o = farm.options[option]
    weekly_yield = o["yield_per_harvest"] / max(1, o["harvest_every_weeks"])
    return max(1, int(1.2 * farm.chars["wholesaler"]["demand"].get(o["product"], 0) / weekly_yield))


def fixed(farm):
    harvest_and_clear(farm)
    sell_all_to(farm, "wholesaler")
    plant_kits_on_hand(farm)
    # Rank crops by margin per plot per week at the wholesaler's price this season, then fill the
    # crew's hours crop by crop, never growing more of one crop than the wholesaler wants.
    season = farm.world.season(farm.day)
    crops = sorted((k for k, v in farm.options.items() if v["kind"] == "crop"),
                   key=lambda k: -margin_per_plot_week(farm, k, season))
    crops = [k for k in crops if margin_per_plot_week(farm, k, season) > 0]
    staying = [p["content"]["option"] for p in farm.plots if p["content"] and p["content"]["kind"] == "crop"
               and not finishing_soon(farm, p["content"])]
    coming = Counter()
    for o in farm.orders:
        if farm.items[o["item"]]["option"]:
            coming[farm.items[o["item"]]["option"]] += o["qty"]
    for l in farm.inventory:
        if l["kind"] == "input":
            coming[farm.items[l["item"]]["option"]] += l["qty"]
    room_hours = HOURS_SHARE * farm.hours_total - sum(weekly_load(farm, c) for c in staying) \
        - sum(n * weekly_load(farm, c) for c, n in coming.items())
    room_plots = len(farm.plots) - len(staying) - sum(coming.values())
    for best in crops:
        have = staying.count(best) + coming[best]
        n = min(demand_cap(farm, best) - have, int(room_hours // weekly_load(farm, best)), room_plots)
        unit = farm.supplier_price("nursery_b", farm.options[best]["buy_item"])
        n = min(n, int(max(0, farm.cash - CASH_RESERVE) // unit))
        if n > 0 and farm.order("nursery_b", farm.options[best]["buy_item"], n)["ok"]:
            room_hours -= n * weekly_load(farm, best)
            room_plots -= n


# ---------------------------------------------------------------- probes (design check)

def probe(option):
    def player(farm):
        o = farm.options[option]
        harvest_and_clear(farm)
        sell_smart(farm)
        if o["kind"] in ("crop", "tree"):
            plant_kits_on_hand(farm)
            if o["kind"] == "crop" or farm.week < 8:          # trees: plant once, early on
                free = len(empty_plots(farm)) - sum(x["qty"] for x in farm.orders) - farm.stock(o["buy_item"])
                n = min(int(free), how_many_more(farm, option, "nursery_b"))
                n = min(n, market_cap(farm, option) - int(units_of(farm, option)))
                if n > 0:
                    farm.order("nursery_b", o["buy_item"], n)
        elif o["kind"] == "animal":
            # Buy more animals while hours, land and cash allow (not in the last half year),
            # keeping enough cash to feed them for 20 weeks.
            if farm.week < 130:
                free = len(empty_plots(farm)) // o["plots"]
                n = min(int(free), how_many_more(farm, option, "livestock_dealer"))
                n = min(n, int(farm.hours_left // o["setup_hours"]))
                n = min(n, market_cap(farm, option) - int(units_of(farm, option)))
                if o.get("feed_item"):
                    per_herd = o["price"] + 20 * o["feed_per_week"] * farm.supplies[o["feed_item"]]["price"]
                    n = min(n, int(max(0, farm.cash - CASH_RESERVE) // per_herd))
                if n > 0:
                    farm.order("livestock_dealer", o["buy_item"], n, empty_plots(farm)[:n * o["plots"]])
            # Keep 3 weeks of feed in stock for every herd, including ones on their way.
            if o.get("feed_item"):
                herds = sum(1 for p in farm.plots if p["content"] and p["content"].get("option") == option
                            and p["content"]["kind"] == "animal")
                herds += farm.stock(o["buy_item"]) + sum(x["qty"] for x in farm.orders if x["item"] == o["buy_item"])
                want = herds * o["feed_per_week"] * 3 - farm.stock(o["feed_item"]) - sum(
                    x["qty"] for x in farm.orders if x["item"] == o["feed_item"])
                if want >= 1:
                    farm.order("livestock_dealer", o["feed_item"], int(want) + 1)
    return player


PLAYERS = {"nothing": do_nothing, "fixed": fixed}
