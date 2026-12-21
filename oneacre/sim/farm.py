"""The farm: the acre, everything on it, the actions the farmer can take, and the daily tick.

Every action returns a plain dict: {"ok": True/False, "msg": "...what happened..."}.
Actions never crash on bad input; they explain what was wrong instead.
"""
import functools

from oneacre.sim import trouble
from oneacre.sim.market import use_offer
from oneacre.sim.world import World, rng


def action(fn):
    """Marks a farmer action: every call and its result is written to the run log."""
    @functools.wraps(fn)
    def wrapper(self, *args, **kwargs):
        result = fn(self, *args, **kwargs)
        self.log("action", day=self.day, week=self.week + 1, action=fn.__name__,
                 args=list(args), kwargs=kwargs, ok=result["ok"], msg=result["msg"],
                 hours_left=round(self.hours_left, 1), cash=round(self.cash, 2))
        return result
    return wrapper


class Farm:
    def __init__(self, data, seed, log=None):
        self.options = data["options"]
        self.products = data["products"]
        self.supplies = data["supplies"]
        self.cfg = data["world"]
        # some seeds are made harder on purpose (world.toml [seeds]): more trader trouble, more scam pitches
        hard = self.cfg.get("seeds", {}).get(str(seed), {})
        self.chars = data["characters"]
        if hard.get("trouble", 1.0) != 1.0:
            from oneacre.play.settings import TROUBLE_KEYS
            self.chars = {k: {**c, **{t: round(min(0.9, c[t] * hard["trouble"]), 4) for t in TROUBLE_KEYS if t in c}}
                          for k, c in self.chars.items()}
        self.rules = {**({"scam_pitches": hard["scam_pitches"]} if "scam_pitches" in hard else {}),
                      **data.get("rules", {})}      # settings changed on the home screen win (scam and bargain counts)
        self.f = self.cfg["farm"]
        self.seed = seed
        self.world = World(self.cfg, self.products, seed)
        self.log = log or (lambda t, /, **info: None)

        self.day = 0                       # days since the start (0 .. 1091)
        self.cash = float(self.f["start_cash"])
        self.fund = 0.0                    # money in the money market fund (earns interest, not spendable)
        self.interest_total = 0.0
        self.hours_total = self.f["crew_people"] * self.f["crew_hours_per_day"] * self.f["crew_days_per_week"]
        self.hours_left = 0.0              # free crew hours left this week
        self.upkeep = 0.0                  # hours taken by routine upkeep this week
        self.neglect = 1.0                 # 1.0 = all upkeep done; lower = some was skipped

        r = rng(seed, "soil")
        cols = self.f["grid_cols"]
        self.plots = [{"id": i, "row": i // cols, "col": i % cols,
                       "soil": round(r.uniform(*self.f["soil_start"]), 1), "natural_soil": 0.0,
                       "greenhouse": False, "content": None}
                      for i in range(self.f["plots"])]
        # Shift every plot by the same amount so the acre's average soil is exactly the target.
        # Plots still differ from each other, but every seed starts with the same land value.
        shift = self.f["soil_start_average"] - sum(p["soil"] for p in self.plots) / len(self.plots)
        for p in self.plots:
            p["soil"] += shift
            p["natural_soil"] = p["soil"]        # resting only recovers soil back to this level

        # A "lot" is one batch of stuff in the barn: produce, kits, animals waiting to be placed, feed or waste.
        self.inventory = []
        self.orders = []                   # supplier orders on their way
        self.builds = []                   # contracted builds, finished or not
        self.receivables = []              # money buyers still owe us
        self.sold = {}                     # (buyer, product) -> units sold this week
        self.books = [{"revenue": 0.0, "spending": 0.0} for _ in range(4)]
        self.events = []                   # what happened since the last report
        self.offers = {}                   # deals proposed by characters, by id (see market.py)
        self.dealings = {k: {"deals": 0, "value": 0.0, "last_day": None, "turned_away": 0.0}
                         for k in self.chars}  # each character's record of this farm
        self.offer_count = 0
        self.trader_events = []            # trouble the characters will tell the farmer about (trouble.py)

        # Look-up from a purchasable item to what it is.
        self.items = {}
        for name, o in self.options.items():
            self.items[o["buy_item"]] = {"category": o["kind"], "price": o["price"], "option": name}
        for name, s in self.supplies.items():
            self.items[name] = {"category": "supply", "price": s["price"], "option": None}
        trouble.schedule(self)

    # ================================================================ small helpers

    @property
    def week(self):
        return self.day // 7               # 0-based; shown to people as week + 1

    @property
    def year(self):
        return min(2, self.day // 364)

    def note(self, kind, text, urgent=False, **info):
        """Record something that happened, for the weekly report and the log."""
        e = {"day": self.day, "week": self.week + 1, "kind": kind, "text": text, "urgent": urgent}
        self.events.append(e)
        self.log("event", **e, **info)

    def _fund_hint(self):
        return f" (and ${self.fund:,.2f} in the money market fund: withdraw it first)" if self.fund >= 0.01 else ""

    def move_money(self, action, amount):
        """Move money between cash and the money market fund. Instant, free, no crew hours."""
        try:
            amount = round(float(amount), 2)
        except (TypeError, ValueError):
            return self._err("The amount must be a number of dollars.")
        if amount <= 0:
            return self._err("The amount must be more than $0.")
        if action == "invest":
            if amount > self.cash + 1e-9:
                return self._err(f"You only have ${self.cash:,.2f} cash.")
            self.cash -= amount
            self.fund += amount
        elif action == "withdraw":
            if amount > self.fund + 0.005:
                return self._err(f"The fund only holds ${self.fund:,.2f}.")
            amount = min(amount, self.fund)
            self.fund -= amount
            self.cash += amount
        else:
            return self._err("Action must be 'invest' or 'withdraw'.")
        self.log("money", change=amount if action == "withdraw" else -amount, what=f"fund {action}", cash=round(self.cash, 2),
                 fund=round(self.fund, 2))
        return {"ok": True, "msg": f"{'Moved' if action == 'invest' else 'Withdrew'} ${amount:,.2f}. "
                                   f"Cash ${self.cash:,.2f}; fund ${self.fund:,.2f}."}

    def _err(self, msg):
        return {"ok": False, "msg": msg}

    def _plots(self, plot_ids):
        """Check a list of plot numbers and return the plots, or an error message."""
        if isinstance(plot_ids, int):
            plot_ids = [plot_ids]
        if not plot_ids:
            return None, "No plots given."
        bad = [i for i in plot_ids if not isinstance(i, int) or not 0 <= i < len(self.plots)]
        if bad:
            return None, f"Plot numbers must be 0 to {len(self.plots) - 1}; got {bad}."
        if len(set(plot_ids)) != len(plot_ids):
            return None, "A plot number is repeated."
        return [self.plots[i] for i in plot_ids], None

    def has_build(self, name):
        return any(b["build"] == name and b["done"] for b in self.builds)

    def cold_capacity(self):
        o = self.options["cold_storage"]
        return sum(o["capacity"] for b in self.builds if b["build"] == "cold_storage" and b["done"])

    def stock(self, item):
        return sum(l["qty"] for l in self.inventory if l["item"] == item)

    def _add_lot(self, item, kind, qty, quality=1.0, unit_cost=0.0):
        # Merge with an identical fresh lot from today, to keep the barn list short.
        for l in self.inventory:
            if (l["item"] == item and l["kind"] == kind and l["day"] == self.day
                    and l["quality"] == quality and l["fresh"] == 1.0):
                l["qty"] += qty
                return
        self.inventory.append({"item": item, "kind": kind, "qty": qty, "quality": quality,
                               "fresh": 1.0, "unit_cost": unit_cost, "day": self.day})

    def _take(self, item, qty, lots=None):
        """Remove qty of an item from the barn. Returns the pieces taken as (qty, lot copy)."""
        lots = lots if lots is not None else [l for l in self.inventory if l["item"] == item]
        taken, need = [], qty
        for l in lots:
            if need <= 1e-9:
                break
            q = min(l["qty"], need)
            taken.append((q, dict(l)))
            l["qty"] -= q
            need -= q
        self.inventory = [l for l in self.inventory if l["qty"] > 1e-6]
        return taken

    def _spend(self, amount, what):
        self.cash -= amount
        self.books[self.year]["spending"] += amount
        self.log("money", change=-round(amount, 2), what=what, cash=round(self.cash, 2))

    def _deal(self, who, amount):
        d = self.dealings[who]
        d["deals"] += 1
        d["value"] += amount
        d["last_day"] = self.day

    def _earn(self, amount, what):
        self.books[self.year]["revenue"] += amount

    def neighbors(self, plot, radius=1):
        return [q for q in self.plots if q is not plot
                and abs(q["row"] - plot["row"]) <= radius and abs(q["col"] - plot["col"]) <= radius]

    def soil_yield(self, soil):
        """Soil 50 gives normal yield; 100 gives 1.5x; 20 gives 0.7x."""
        return 0.5 + soil / 100

    def buyer_price(self, buyer, product):
        b = self.chars[buyer]
        mult = b.get("product_mult", {}).get(product, b["price_mult"])   # a product-specific rate replaces the usual one
        week = min(self.week, len(self.world.price_mult[product]) - 1)
        return self.products[product]["base_price"] * mult * self.world.price_mult[product][week]

    def supplier_price(self, supplier, item):
        return self.items[item]["price"] * self.chars[supplier]["price_mult"] * trouble.creep(self, supplier)

    def build_price(self, build):
        return self.options[build]["price"] * self.chars["contractor"]["price_mult"] * trouble.creep(self, "contractor")

    # ================================================================ the week

    def weekly_upkeep(self):
        """Routine hours this week: watering, feeding, weeding, cleaning."""
        saving = self.options["irrigation"]["hours_saving"] if self.has_build("irrigation") else 0.0
        h = 0.0
        for p in self.plots:
            c = p["content"]
            if not c:
                continue
            if c["kind"] in ("crop", "tree"):
                h += self.options[c["option"]]["weekly_hours"] * (1 - saving)
            elif c["kind"] == "animal":
                h += self.options[c["option"]]["weekly_hours"]
        for b in self.builds:
            if b["done"]:
                h += self.options[b["build"]]["weekly_hours"]
        return h

    def start_week(self):
        """Set up a new week: work out upkeep and free hours."""
        self.sold = {}
        self.upkeep = self.weekly_upkeep()
        if self.upkeep > self.hours_total:
            self.neglect = self.hours_total / self.upkeep
            self.note("neglect", f"Upkeep needs {self.upkeep:.0f} h but the crew has {self.hours_total}; "
                      f"some plots and animals were neglected.", urgent=False)
            for p in self.plots:
                c = p["content"]
                if c and c["kind"] == "crop":
                    c["dmg"] *= 1 - 0.5 * (1 - self.neglect)
                elif c and c["kind"] == "tree":
                    c["health"] *= 1 - 0.3 * (1 - self.neglect)
                elif c and c["kind"] == "animal":
                    c["condition"] = max(0.0, c["condition"] - 0.3 * (1 - self.neglect))
        else:
            self.neglect = 1.0
        self.hours_left = max(0.0, self.hours_total - self.upkeep)
        self.log("week_start", week=self.week + 1, upkeep=round(self.upkeep, 1),
                 hours_left=round(self.hours_left, 1), cash=round(self.cash, 2))

    def end_week(self, on_urgent=None):
        """Run the next 7 days. If on_urgent is given, it is called mid-week with any urgent events."""
        for _ in range(7):
            before = len(self.events)
            self.tick_day()
            urgent = [e for e in self.events[before:] if e["urgent"]]
            if urgent and on_urgent and self.day % 7 != 0:
                on_urgent(self, urgent)

    # ================================================================ the daily tick

    def tick_day(self):
        d = self.day
        if self.fund > 0:
            i = self.fund * self.f.get("fund_rate", 0) / 364
            self.fund += i
            self.interest_total += i
        w = self.world.weather(d)
        irrigated = self.has_build("irrigation")
        counts = {"frost": 0, "storm": 0, "pests": 0}

        for p in self.plots:
            c = p["content"]
            if c is None:
                if p["soil"] < p["natural_soil"]:
                    p["soil"] = min(p["natural_soil"], p["soil"] + self.f["soil_rest_per_day"])
            elif c["kind"] in ("crop", "tree"):
                self._plant_day(p, c, w, irrigated, counts)
            elif c["kind"] == "animal":
                self._animal_day(p, c, w)

        for kind, label in (("frost", "Frost"), ("storm", "Storm")):
            if w[kind]:
                self.note(kind, f"{label} today: {counts[kind]} exposed plots damaged.")
        if w["drought"] and not irrigated and self.world.weather(max(0, d - 1))["drought"] is False:
            self.note("drought", "A dry spell has started.")
        if w["heat"] and self.world.weather(max(0, d - 1))["heat"] is False:
            self.note("heat", "A heat wave has started.")

        self._spoil_day()
        self.day += 1
        self._arrivals_day()
        trouble.daily(self)

        # Warnings for frost or storm a couple of days ahead (urgent: may interrupt the week).
        for wn in self.world.warnings(self.day - 1):
            if wn["in_days"] == self.cfg["weather"]["warning_days"]:
                self.note("warning", f"{wn['kind'].title()} warning: expected on day {wn['day']} "
                          f"(week {wn['day'] // 7 + 1}).", urgent=True)

    def _plant_day(self, p, c, w, irrigated, counts):
        o = self.options[c["option"]]
        inside = p["greenhouse"]
        hit = 1.0
        if not inside:
            if w["frost"] and o["frost_damage"] > 0:
                hit *= 1 - o["frost_damage"] * 0.6
                counts["frost"] += 1
            if w["storm"] and o["storm_damage"] > 0:
                hit *= 1 - o["storm_damage"] * 0.4
                counts["storm"] += 1
            if w["heat"]:
                hit *= 1 - o["heat_damage"]
        if w["drought"] and not irrigated:
            hit *= 1 - o["drought_damage"]
        roll, severity = self.world.pest_roll(p["id"], self.day)
        gh = self.options["greenhouse"]
        if roll < self.world.pest_chance(self.day, o["pest_risk"] * (gh["pest_factor"] if inside else 1.0)):
            hit *= 1 - severity
            self.note("pests", f"Pests on plot {p['id']} ({c['option']}): about {severity:.0%} damage.")
        if c["kind"] == "crop":
            c["dmg"] *= hit
        else:
            c["health"] = max(0.1, min(1.0, c["health"] * hit + 0.005))

        # Is a harvest ready today?
        if self.day + 1 >= c["next_ready"] and (c["kind"] == "tree" or c["harvests_made"] < o["harvests"]):
            season = "wet" if w["season"] == "wet" else "dry"
            season_mult = max(o["season_wet"], o["season_dry"]) if inside else o[f"season_{season}"]
            if season_mult > 0:
                condition = c["dmg"] if c["kind"] == "crop" else c["health"]
                qty = (o["yield_per_harvest"] * season_mult * self.soil_yield(p["soil"])
                       * c["quality"] * condition * self._pollination(p, c["option"])
                       * (gh["yield_boost"] if inside else 1.0))
                quality = min(1.0, c["quality"] * (0.9 + 0.25 * (p["soil"] - 50) / 50)
                              * (0.5 + 0.5 * condition) + (gh["quality_boost"] if inside else 0.0))
                c["ready"].append({"product": o["product"], "qty": qty, "day": self.day,
                                   "quality": round(max(0.0, quality), 3), "spoils": True})
            if c["kind"] == "crop":
                c["harvests_made"] += 1
            c["next_ready"] += o["harvest_every_weeks"] * 7

        # Ready produce left in the field starts to rot after a grace period.
        for r in c["ready"]:
            if self.day - r["day"] > self.f["harvest_grace_days"]:
                r["qty"] *= 1 - self.f["field_loss_per_day"]
        c["ready"] = [r for r in c["ready"] if r["qty"] >= 1]
        self._maybe_finish(p)

    def _pollination(self, p, option):
        bees = self.options["bees"]
        if option not in bees["pollinates"]:
            return 1.0
        for q in self.neighbors(p, bees["pollination_radius"]):
            c = q["content"]
            if c and c["kind"] == "animal" and c["option"] == "bees":
                return 1 + bees["pollination_boost"]
        return 1.0

    def _maybe_finish(self, p):
        """A crop with all its harvests made and collected (or lost) becomes residue to clear."""
        c = p["content"]
        if c and c["kind"] == "crop" and c["harvests_made"] >= self.options[c["option"]]["harvests"] and not c["ready"]:
            o = self.options[c["option"]]
            p["soil"] = max(0.0, min(100.0, p["soil"] + o["soil_change"]))
            p["content"] = {"kind": "residue", "option": c["option"], "waste": o["residue_waste"]}

    def _animal_day(self, p, c, w):
        o = self.options[c["option"]]
        fed = 1.0
        if o.get("feed_item"):
            need = o["feed_per_week"] / 7
            if o.get("eats_waste"):
                waste = sum(l["qty"] for l in self.inventory if l["kind"] == "waste")
                use = min(waste, need * 100)
                if use > 0:
                    self._take(None, use, [l for l in self.inventory if l["kind"] == "waste"])
                    need -= use / 100
            have = self.stock(o["feed_item"])
            if have < need - 1e-9:
                fed = have / need if need > 0 else 1.0
                if not c.get("hungry"):
                    self.note("hungry", f"The {c['option']} on plot {p['id']} are out of "
                              f"{o['feed_item']} and going hungry.", urgent=True)
                c["hungry"] = True
            else:
                c["hungry"] = False
            if have > 0:
                self._take(o["feed_item"], min(have, need))
        c["condition"] -= 0.04 * (1 - fed)
        if w["heat"]:
            c["condition"] -= o["heat_damage"]
        roll, severity = self.world.pest_roll(p["id"], self.day)
        if roll < self.world.pest_chance(self.day, o["pest_risk"]):
            c["condition"] -= severity * 0.5
            self.note("disease", f"Disease among the {c['option']} on plot {p['id']}.", urgent=True)
        if fed >= 1.0:
            c["condition"] = min(1.0, c["condition"] + 0.005)
        if c["condition"] <= 0:
            self.note("died", f"The {c['option']} on plot {p['id']} died.", urgent=True)
            self._free_animal_plots(p)
            return

        age_days = self.day - c["placed"]
        if o.get("daily_product") and age_days >= o["daily_start_week"] * 7 and c["condition"] > 0.3:
            self._add_lot(o["daily_product"], "produce", o["daily_per_week"] / 7 * c["condition"],
                          quality=round(min(1.0, 0.6 + 0.4 * c["condition"]), 3))
        if o.get("periodic_product") and self.day + 1 >= c["next_periodic"]:
            qty = o["periodic_qty"] * c["condition"]
            if o.get("forage_limit"):       # too many hives on one acre share the same flowers
                herds = sum(1 for q in self.plots if q["content"] and q["content"]["kind"] == "animal"
                            and q["content"]["option"] == c["option"])
                qty *= min(1.0, o["forage_limit"] / herds)
            c["ready"].append({"product": o["periodic_product"], "qty": qty,
                               "day": self.day, "quality": round(c["condition"], 3), "spoils": False})
            c["next_periodic"] += o["periodic_every_weeks"] * 7
            self.note("ready", f"{o['periodic_product']} ready to collect on plot {p['id']}.")
        if o.get("sell_whole_week") and age_days + 1 >= o["sell_whole_week"] * 7 and not c.get("market_ready"):
            c["market_ready"] = True
            c["ready"].append({"product": o["sell_whole_product"], "qty": o["sell_whole_qty"],
                               "day": self.day, "quality": round(c["condition"], 3), "spoils": False})
            self.note("ready", f"The {c['option']} on plot {p['id']} are ready for market.")
        if o.get("manure", 0) > 0:
            per_day = o["manure"] / 7
            for q in [p] + [self.plots[i] for i in c["space"]]:      # only the plots the animals live on
                q["soil"] = min(100.0, q["soil"] + per_day)

    def _free_animal_plots(self, p):
        c = p["content"]
        for i in c.get("space", []):
            self.plots[i]["content"] = None
        p["content"] = None

    def _spoil_day(self):
        """Produce loses freshness each day; cold storage slows it. Spoiled produce becomes waste."""
        cap = self.cold_capacity()
        mult = self.options["cold_storage"]["spoilage_mult"]
        perishable = [l for l in self.inventory if l["kind"] == "produce"
                      and self.products[l["item"]]["shelf_days"] > 0]
        perishable.sort(key=lambda l: self.products[l["item"]]["shelf_days"])  # shortest-lived get the cold room first
        for l in perishable:
            stored = min(l["qty"], cap)
            cap -= stored
            share_cold = stored / l["qty"] if l["qty"] else 0
            rate = (share_cold * mult + (1 - share_cold)) / self.products[l["item"]]["shelf_days"]
            l["fresh"] = round(l["fresh"] - rate, 5)
        spoiled = [l for l in perishable if l["fresh"] <= 0]
        for l in spoiled:
            self.note("spoiled", f"{l['qty']:.0f} {self.products[l['item']]['unit']} of {l['item']} spoiled.")
            self.inventory.remove(l)
            self._add_lot("waste", "waste", l["qty"])
        for l in self.inventory:
            if l["kind"] == "waste" and self.day - l["day"] > self.f["waste_keeps_days"]:
                l["qty"] = 0
        self.inventory = [l for l in self.inventory if l["qty"] > 1e-6]

    def _arrivals_day(self):
        for o in [o for o in self.orders if o["arrive"] <= self.day]:
            self.orders.remove(o)
            if o.get("unpaid"):
                total = o["qty"] * o["unit_cost"]
                if total > self.cash + 1e-9:
                    for i in o.get("plots", []):
                        self.plots[i]["content"] = None
                    self.note("cancelled", f"{o['qty']} x {o['item']} arrived but you couldn't pay ${total:,.2f}, "
                                           f"so {self.chars[o['supplier']]['name']} took it back.", urgent=False)
                    continue
                self._spend(total, f"{o['qty']} x {o['item']} from {o['supplier']} (paid on arrival)")
            if o.get("plots"):
                self._settle_animals(o)
                self.note("arrived", f"{o['qty']} x {o['item']} arrived from {self.chars[o['supplier']]['name']} "
                                     f"and settled on plots {o['plots']}.")
                continue
            self.inventory.append({"item": o["item"], "kind": "feed" if o["category"] == "supply" else "input",
                                   "qty": o["qty"], "quality": o["quality"], "fresh": 1.0,
                                   "unit_cost": o["unit_cost"], "day": self.day})
            self.note("arrived", f"{o['qty']} x {o['item']} arrived from {self.chars[o['supplier']]['name']}.")
        for b in self.builds:
            if not b["done"] and self.day >= b["done_day"]:
                b["done"] = True
                for i in b["plots"]:
                    if b["build"] == "greenhouse":
                        self.plots[i]["content"] = None
                        self.plots[i]["greenhouse"] = True
                    else:
                        self.plots[i]["content"] = {"kind": "build", "build": b["build"], "done": True}
                self.note("built", f"The {b['build']} is finished.")
        for r in [r for r in self.receivables if r["due"] <= self.day]:
            self.receivables.remove(r)
            self.cash += r["amount"]
            self.note("paid", f"{self.chars[r['buyer']]['name']} paid ${r['amount']:,.2f}.")

    # ================================================================ actions

    @action
    def plant(self, option, plot_ids):
        o = self.options.get(option)
        if not o or o["kind"] not in ("crop", "tree"):
            return self._err(f"'{option}' isn't something you can plant. Plantable: "
                             + ", ".join(k for k, v in self.options.items() if v["kind"] in ("crop", "tree")))
        plots, err = self._plots(plot_ids)
        if err:
            return self._err(err)
        busy = [p["id"] for p in plots if p["content"] is not None]
        if busy:
            return self._err(f"Plots {busy} aren't empty (clear them first, or pick others).")
        n = len(plots)
        if self.stock(o["buy_item"]) < n:
            return self._err(f"You need {n} x {o['buy_item']} but have {self.stock(o['buy_item']):.0f}. Order more first.")
        hours = o["setup_hours"] * n
        if hours > self.hours_left + 1e-9:
            return self._err(f"Planting {n} plots takes {hours:.1f} h; only {self.hours_left:.1f} h left this week.")
        self.hours_left -= hours
        for p, (q, lot) in zip(plots, [t for _ in range(n) for t in self._take(o["buy_item"], 1)]):
            p["content"] = {"kind": o["kind"], "option": option, "planted": self.day, "quality": lot["quality"],
                            "cost": lot["unit_cost"], "next_ready": self.day + o["first_harvest_weeks"] * 7,
                            "ready": [], "harvests_made": 0, "dmg": 1.0, "health": 1.0}
        return {"ok": True, "msg": f"Planted {option} on plots {[p['id'] for p in plots]} ({hours:.1f} h)."}

    def _settle_animals(self, order):
        """Animals arrive and settle on the plots that were held for them."""
        o = self.options[self.items[order["item"]]["option"]]
        per = o["plots"]
        for k in range(order["qty"]):
            group = [self.plots[i] for i in order["plots"][k * per:(k + 1) * per]]
            group[0]["content"] = {"kind": "animal", "option": self.items[order["item"]]["option"],
                                   "placed": self.day, "condition": max(0.05, order["quality"]),
                                   "cost": order["unit_cost"], "space": [g["id"] for g in group[1:]], "ready": [],
                                   "next_periodic": self.day + o.get("periodic_first_week", 0) * 7}
            for g in group[1:]:
                g["content"] = {"kind": "space", "anchor": group[0]["id"], "option": group[0]["content"]["option"]}

    @action
    def harvest(self, plot_ids):
        plots, err = self._plots(plot_ids)
        if err:
            return self._err(err)
        done, not_ready, no_hours, hours_used = [], [], [], 0.0
        for p in plots:
            c = p["content"]
            if not c or not c.get("ready"):
                not_ready.append(p["id"])
                continue
            hph = self.options[c["option"]].get("harvest_hours_per_unit", 0.05)
            need = max(0.5, sum(r["qty"] for r in c["ready"]) * hph)
            if need > self.hours_left + 1e-9:
                no_hours.append(p["id"])
                continue
            self.hours_left -= need
            hours_used += need
            for r in c["ready"]:
                self._add_lot(r["product"], "produce", r["qty"], quality=r["quality"])
                done.append(f"{r['qty']:.0f} {self.products[r['product']]['unit']} {r['product']}")
            c["ready"] = []
            if c["kind"] == "animal" and c.get("market_ready"):
                self._free_animal_plots(p)       # pigs went to market; the pen is taken down
            self._maybe_finish(p)
        skipped = ""
        if not_ready:
            skipped += f" Plots {not_ready} have nothing ready."
        if no_hours:
            skipped += f" Plots {no_hours} skipped: not enough crew hours left ({self.hours_left:.1f} h)."
        if not done:
            return self._err("Nothing harvested." + skipped)
        return {"ok": True, "msg": f"Harvested {', '.join(done)} ({hours_used:.1f} h)." + skipped}

    @action
    def clear_plot(self, plot_ids):
        plots, err = self._plots(plot_ids)
        if err:
            return self._err(err)
        hours = 0.0
        for p in plots:
            c = p["content"]
            if c is None:
                return self._err(f"Plot {p['id']} is already empty.")
            if c["kind"] in ("build",):
                return self._err(f"Plot {p['id']} has a {c['build']} on it; builds can't be cleared.")
            if c["kind"] == "space":
                return self._err(f"Plot {p['id']} is part of the {c['option']} on plot {c['anchor']}; clear that plot.")
            if c["kind"] == "reserved":
                return self._err(f"Plot {p['id']} is being held for {c['option']} on their way.")
            hours += self.f["clear_hours_tree"] if c["kind"] == "tree" else self.f["clear_hours_crop"]
        if hours > self.hours_left + 1e-9:
            return self._err(f"Clearing takes {hours:.1f} h; only {self.hours_left:.1f} h left this week.")
        self.hours_left -= hours
        notes = []
        for p in plots:
            c = p["content"]
            if c["kind"] == "animal":
                from oneacre.sim.valuation import animal_value
                value = animal_value(self, c) * 0.5
                self.cash += value
                self._earn(value, "animals sold off")
                notes.append(f"{c['option']} on plot {p['id']} sold off to the livestock dealer for ${value:,.0f}")
                self._free_animal_plots(p)
                continue
            waste = c.get("waste", self.options[c["option"]].get("residue_waste", 0))
            waste += sum(r["qty"] for r in c.get("ready", []))
            if c["kind"] == "crop":
                p["soil"] = max(0.0, min(100.0, p["soil"] + self.options[c["option"]]["soil_change"] / 2))
            if waste > 0:
                self._add_lot("waste", "waste", waste)
            p["content"] = None
        msg = f"Cleared plots {[p['id'] for p in plots]} ({hours:.1f} h)."
        if notes:
            msg += " " + "; ".join(notes) + "."
        return {"ok": True, "msg": msg}

    @action
    def order(self, supplier, item, qty, plot_ids=None, offer_id=None):
        s = self.chars.get(supplier)
        if not s or s["side"] != "supplier":
            return self._err(f"'{supplier}' isn't a supplier.")
        if trouble.is_closed(self, supplier):
            return self._err(f"{s['name']} has closed down.")
        info = self.items.get(item)
        if not info:
            return self._err(f"Unknown item '{item}'.")
        if info["category"] == "build":
            return self._err("Builds are contracted with hire_build, not ordered.")
        if info["category"] not in s["sells"]:
            return self._err(f"{s['name']} doesn't sell {item}.")
        if not isinstance(qty, (int, float)) or qty <= 0 or qty != int(qty):
            return self._err("Quantity must be a whole number above 0.")
        qty = int(qty)
        unit = self.supplier_price(supplier, item)
        offer = None
        if offer_id:
            offer, err = use_offer(self, offer_id, supplier, "sell", item)
            if err:
                return self._err(err)
            if qty > offer["left"]:
                return self._err(f"Offer {offer_id} only covers {offer['left']:g} more.")
            unit = offer["price"]
        total = unit * qty
        if total > self.cash + 1e-9:
            return self._err(f"That costs ${total:,.2f}; you have ${self.cash:,.2f} cash{self._fund_hint()}. No borrowing.")
        plots, hours = [], 0.0
        if info["category"] == "animal":
            # Animals are bought for specific plots: those plots are held for them, prepared now
            # (crew hours), and the animals settle there automatically when they arrive.
            o = self.options[info["option"]]
            need = o["plots"] * qty
            if not plot_ids or len(plot_ids) != need:
                return self._err(f"Animals go straight onto plots: give {need} empty plot(s) for {qty} x {item} "
                                 f"({o['plots']} each).")
            plots, err = self._plots(plot_ids)
            if err:
                return self._err(err)
            busy = [p["id"] for p in plots if p["content"] is not None or p["greenhouse"]]
            if busy:
                return self._err(f"Plots {busy} aren't free open ground.")
            hours = o["setup_hours"] * qty
            if hours > self.hours_left + 1e-9:
                return self._err(f"Preparing the plots takes {hours:.1f} h; only {self.hours_left:.1f} h left this week.")
        r = rng(self.seed, "supply", supplier, self.day, item)
        lag = r.randint(*s["lag_days"])
        quality = round(r.uniform(*(offer or {}).get("quality", s["quality"])), 3)
        later = bool(offer and offer.get("pay_on_arrival"))
        if not later:
            self._spend(total, f"{qty} x {item} from {supplier}")
        self._deal(supplier, total)
        if offer:
            offer["left"] -= qty
        self.hours_left -= hours
        new = {"supplier": supplier, "item": item, "qty": qty, "unit_cost": unit,
               "category": info["category"], "arrive": self.day + lag, "quality": quality,
               "ordered": self.day, "plots": [p["id"] for p in plots], "unpaid": later}
        if offer and offer.get("scam"):
            lag = offer["lead_days"][0]
            new.update(scam=True, arrive=10 ** 9, promised=self.day + lag)    # it will never come
        else:
            trouble.on_order(self, new)
        for p in plots:
            p["content"] = {"kind": "reserved", "option": info["option"], "arrive": min(new["arrive"], self.day + lag)}
        self.orders.append(new)
        where = f" and will settle on plots {[p['id'] for p in plots]} (prepared: {hours:.1f} h)" if plots else ""
        paid = f"to pay ${total:,.2f} when it arrives" if later else f"for ${total:,.2f}"
        return {"ok": True, "msg": f"Ordered {qty} x {item} from {s['name']} {paid}; "
                                   f"arrives in about {lag} days{where}."}

    @action
    def hire_build(self, build, plot_ids=None, offer_id=None):
        change = self.offers.get(str(offer_id).strip().upper()) if offer_id else None
        if change and change["kind"] == "change":
            offer, err = use_offer(self, offer_id, "contractor", "change", build)
            return self._err(err) if err else trouble.pay_change_order(self, offer, build)
        o = self.options.get(build)
        if not o or o["kind"] != "build":
            return self._err(f"'{build}' isn't a build. Builds: "
                             + ", ".join(k for k, v in self.options.items() if v["kind"] == "build"))
        plot_ids = plot_ids or []
        if o["plots"] != len(plot_ids):
            return self._err(f"A {build} needs exactly {o['plots']} plots; got {len(plot_ids)}.")
        plots = []
        if plot_ids:
            plots, err = self._plots(plot_ids)
            if err:
                return self._err(err)
            busy = [p["id"] for p in plots if p["content"] is not None or p["greenhouse"]]
            if busy:
                return self._err(f"Plots {busy} aren't free open ground.")
        if build == "irrigation" and any(b["build"] == "irrigation" for b in self.builds):
            return self._err("The farm already has irrigation (or it's being built).")
        cost, weeks, offer = self.build_price(build), o["build_weeks"], None
        if offer_id:
            offer, err = use_offer(self, offer_id, "contractor", "build", build)
            if err:
                return self._err(err)
            cost, weeks = offer["price"], offer["weeks"]
        if cost > self.cash + 1e-9:
            return self._err(f"The {build} costs ${cost:,.2f}; you have ${self.cash:,.2f} cash{self._fund_hint()}. No borrowing.")
        self._spend(cost, f"{build} from contractor")
        self._deal("contractor", cost)
        if offer:
            offer["left"] = 0
        for p in plots:
            p["content"] = {"kind": "build", "build": build, "done": False}
        self.builds.append({"build": build, "plots": [p["id"] for p in plots], "paid": cost,
                            "start_day": self.day, "done_day": self.day + weeks * 7, "done": False})
        trouble.on_hire(self, self.builds[-1])
        return {"ok": True, "msg": f"Hired {self.chars['contractor']['name']} to build a {build} "
                                   f"for ${cost:,.2f}; ready in {weeks} weeks."}

    @action
    def deliver(self, buyer, product, qty, offer_id=None):
        b = self.chars.get(buyer)
        if not b or b["side"] != "buyer":
            return self._err(f"'{buyer}' isn't a buyer.")
        if trouble.is_closed(self, buyer):
            return self._err(f"{b['name']} has closed down.")
        if product not in b["demand"]:
            return self._err(f"{b['name']} doesn't buy {product}.")
        if not isinstance(qty, (int, float)) or qty <= 0:
            return self._err("Quantity must be above 0.")
        offer = None
        if offer_id:
            offer, err = use_offer(self, offer_id, buyer, "buy", product)
            if err:
                return self._err(err)
        lots = [l for l in self.inventory if l["item"] == product and l["kind"] == "produce"]
        if not lots:
            return self._err(f"You have no {product}.")
        ok_lots = [l for l in lots if l["quality"] >= b["min_quality"] and l["fresh"] >= b["min_freshness"]]
        turned_away = sum(l["qty"] for l in lots) - sum(l["qty"] for l in ok_lots)
        if not ok_lots:
            return self._err(f"{b['name']} won't take your {product}: not fresh or good enough.")
        # The restaurant picks the freshest; others take the oldest first.
        ok_lots.sort(key=lambda l: -l["fresh"] if b["min_freshness"] > 0 else l["fresh"])
        demand = b["demand"][product]
        already = self.sold.get((buyer, product), 0.0)
        want = min(qty, sum(l["qty"] for l in ok_lots))
        if not b["takes_excess"]:
            want = min(want, max(0.0, demand - already) + (offer["left"] if offer else 0))
            if want <= 1e-9:
                return self._err(f"{b['name']} doesn't want any more {product} this week.")
        trip = 0 if any(k[0] == buyer for k in self.sold) else b["hours_per_delivery"]   # one trip a week per buyer
        hours = trip + b["hours_per_100_units"] * want / 100
        if hours > self.hours_left + 1e-9:
            return self._err(f"This delivery takes {hours:.1f} h; only {self.hours_left:.1f} h left this week.")
        self.hours_left -= hours
        pieces = self._take(product, want, ok_lots)
        shelf = self.products[product]["shelf_days"]
        factor = sum(q * (0.5 + 0.5 * l["fresh"] if shelf > 0 else 1.0) * (0.7 + 0.3 * l["quality"])
                     for q, l in pieces) / want
        # Units covered by an offer get the offer's price. Other units get the usual price, and
        # units beyond the weekly demand are worth less and less (flooding a buyer drives its price down).
        on_offer = min(want, offer["left"]) if offer else 0.0
        rest = want - on_offer
        full = max(0.0, min(rest, demand - already))
        x0 = max(0.0, already - demand)
        x1 = x0 + (rest - full)
        excess_equiv = demand * x1 / (demand + x1) - demand * x0 / (demand + x0)
        unit = self.buyer_price(buyer, product)
        amount = round(factor * (unit * (full + excess_equiv) + (offer["price"] * on_offer if offer else 0)), 2)
        if offer:
            offer["left"] -= on_offer
        self.sold[(buyer, product)] = already + want
        self._deal(buyer, amount)
        self.dealings[buyer]["turned_away"] += turned_away
        paid, late, trouble_note = trouble.on_deliver(self, buyer, product, amount)
        self._earn(paid, f"{product} to {buyer}")
        if b["pay_days"] == 0 and not late:
            self.cash += paid
            when = "paid on delivery"
        else:
            r = {"buyer": buyer, "amount": paid, "due": self.day + b["pay_days"]}
            if late:
                r.update(late=True, notice_day=r["due"], due=r["due"] + late)
            self.receivables.append(r)
            when = f"payment due in {b['pay_days']} days"
        msg = (f"Delivered {want:.0f} {self.products[product]['unit']} of {product} to {b['name']} "
               f"for ${amount:,.2f} ({when}; {hours:.1f} h).")
        if on_offer:
            msg += f" {on_offer:.0f} units at the offer price."
        if rest - full > 1e-9:
            msg += f" {rest - full:.0f} units were beyond what they wanted this week, so they paid less for those."
        if turned_away > 0:
            msg += f" {turned_away:.0f} units weren't good or fresh enough for them."
        msg += trouble_note
        return {"ok": True, "msg": msg, "amount": amount}

    # ================================================================ plot info: one record per plot
    # This one record feeds the agent's view_map tool, the weekly report, and the run log
    # (where the pixel-art viewer reads it back week by week).

    def plot_info(self, p):
        c = p["content"]
        info = {"id": p["id"], "row": p["row"], "col": p["col"], "soil": round(p["soil"]),
                "greenhouse": p["greenhouse"], "state": "empty", "what": None}
        if c is None:
            return info
        k = c["kind"]
        info["what"] = c.get("option") or c.get("build")
        if k in ("crop", "tree"):
            o = self.options[c["option"]]
            info["state"] = "ready" if c["ready"] else "growing"
            info["age_weeks"] = (self.day - c["planted"]) // 7
            info["health"] = round(100 * (c["dmg"] if k == "crop" else c["health"]))
            info["vigor"] = min(100, round(100 * c["quality"]))   # quality of the seedlings or saplings
            more = k == "tree" or c["harvests_made"] < o["harvests"]
            info["next_harvest_in_days"] = max(0, c["next_ready"] - self.day) if more else None
            if k == "crop":
                info["harvests_left"] = o["harvests"] - c["harvests_made"] + len(c["ready"])
            if self._pollination(p, c["option"]) > 1:
                info["bees_nearby"] = True
        elif k == "residue":
            info["state"] = "finished"
        elif k == "animal":
            o = self.options[c["option"]]
            info["state"] = "ready" if c["ready"] else "animals"
            info["age_weeks"] = (self.day - c["placed"]) // 7
            info["condition"] = round(100 * c["condition"])
            info["hungry"] = bool(c.get("hungry"))
            info["also_uses"] = c["space"]
            if o.get("periodic_product"):
                info["next_harvest_in_days"] = max(0, c["next_periodic"] - self.day)
            if o.get("sell_whole_week") and not c.get("market_ready"):
                info["market_ready_in_days"] = max(0, c["placed"] + o["sell_whole_week"] * 7 - self.day)
        elif k == "space":
            info["state"] = "animals"
            info["part_of"] = c["anchor"]
        elif k == "reserved":
            info["state"] = "awaiting animals"
            info["arrive_in_days"] = max(0, c["arrive"] - self.day)
        elif k == "build":
            if c.get("done"):
                info["state"] = "built"
            else:
                info["state"] = "building"
                b = next(b for b in self.builds if p["id"] in b["plots"] and not b["done"])
                info["done_in_days"] = b["done_day"] - self.day
        if c.get("ready"):
            info["ready"] = [{"product": r["product"], "qty": round(r["qty"], 1),
                              "unit": self.products[r["product"]]["unit"],
                              "days_waiting": self.day - r["day"]} for r in c["ready"]]
        return info

    def snapshot(self):
        """The whole farm at this moment, for the log and the viewer."""
        return {"day": self.day, "season": self.world.season(self.day),
                "plots": [self.plot_info(p) for p in self.plots],
                "inventory": {l["item"]: round(self.stock(l["item"]), 1) for l in self.inventory},
                "builds": [{"build": b["build"], "plots": b["plots"], "done": b["done"]} for b in self.builds],
                "irrigation": self.has_build("irrigation"),
                "hours": {"upkeep": round(self.upkeep, 1), "left": round(self.hours_left, 1), "total": self.hours_total}}
