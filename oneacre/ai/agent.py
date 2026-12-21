"""The AI farmer: builds each week's short conversation, runs the tool-call loop, and handles
mid-week interruptions.

Each week is a fresh conversation:
  1. system prompt: rules, scoring, raw catalog (identical every week, so it gets cached)
  2. one user message: the agent's own notes + a recap of last week + this week's report
  3. tool calls until end_week, or until the weekly cap is hit
"""
import json

from oneacre.ai.tools import notebook_size, render_notebook, SCHEMAS, Toolbox
from oneacre.sim.valuation import net_worth

CUT_OFF = ("Your last reply was cut off: it ran out of room before you made a tool call. Think more briefly and "
           "act now with a tool call.")
NUDGE = "Please use your tools. Call end_week when you're done for this week."


class AgentPlayer:
    def __init__(self, llm, model, characters, cfg, log):
        self.llm = llm
        self.model = model
        self.characters = characters
        self.limits = cfg["limits"]
        self.log = log
        self.notebook = {}            # page name -> text: the farmer's only long-term memory
        self.notebook_limit = cfg["limits"].get("notebook_chars", 4000)
        self.inbox = []               # the mailbox: every message sent and received, kept for good
        self.recap = "This is your first week."
        self.prev = None              # last week's state, to report only what changed
        self.system = None
        self.tool_calls_total = 0

    # ================================================================ the weekly turn

    def __call__(self, farm):
        if self.system is None:
            self.system = system_prompt(farm, self.characters, self.limits)
            for who, text in self.characters.intro(farm):
                self.file_mail(who, "farmer", text, farm)
        self.characters.process(farm)                    # trouble the characters need to tell the farmer
        for who, text in self.characters.outbox:        # messages characters sent on their own
            self.file_mail(who, "farmer", text, farm)
        self.characters.outbox.clear()
        report = weekly_report(farm, self)
        user = f"{self.notebook_text()}\n\nLAST WEEK:\n{self.recap}\n\nTHIS WEEK:\n{report}"
        self.log("agent_report", week=farm.week + 1, text=user)
        actions = self._loop(farm, user, self.limits["max_tool_calls_per_week"], label=f"week {farm.week + 1}")
        self.recap = recap(actions)
        self.prev = state_of(farm)

    def file_mail(self, frm, to, text, farm, read=False):
        self.inbox.append({"from": frm, "to": to, "week": farm.week + 1, "day": farm.day, "text": text, "read": read})

    def notebook_text(self):
        size = notebook_size(self.notebook)
        head = f"YOUR NOTEBOOK ({size:,} of {self.notebook_limit:,} characters used, {len(self.notebook)} pages):"
        return head + "\n" + (render_notebook(self.notebook) if self.notebook else "(empty)")

    def on_urgent(self, farm, urgent):
        """Called mid-week when something urgent happens: a short turn with a few tool calls."""
        events = "\n".join(f"- {e['text']}" for e in urgent)
        user = (f"URGENT, mid-week (day {farm.day}, week {farm.week + 1}):\n{events}\n\n"
                f"Free crew hours left this week: {farm.hours_left:.1f}. Cash: ${farm.cash:,.2f}.\n"
                f"You may take up to {self.limits['max_tool_calls_per_interrupt']} actions, "
                "then call end_week to let the week continue.\n\n" + self.notebook_text())
        self.log("agent_interrupt", week=farm.week + 1, day=farm.day, text=user)
        self._loop(farm, user, self.limits["max_tool_calls_per_interrupt"], label=f"interrupt day {farm.day}")

    def _loop(self, farm, user, cap, label):
        box = Toolbox(farm, self)
        messages = [{"role": "system", "content": self.system}, {"role": "user", "content": user}]
        actions, calls, nudged, cutoffs = [], 0, False, 0
        while True:
            resp = self.llm.chat("agent", self.model, messages, tools=SCHEMAS,
                                 reasoning_tokens=self.limits["reasoning_max_tokens"],
                                 max_tokens=self.limits.get("max_reply_tokens", 16000))
            msg = resp.choices[0].message
            cut_off = resp.choices[0].finish_reason == "length"
            tool_calls = msg.tool_calls or []
            reasoning = getattr(msg, "reasoning", None) or (msg.model_extra or {}).get("reasoning")
            self.log("agent_says", day=farm.day, label=label, text=msg.content or "",
                     reasoning=reasoning or "", tool_calls=[(t.function.name, t.function.arguments) for t in tool_calls],
                     cut_off=cut_off)
            entry = {"role": "assistant", "content": msg.content or ""}
            if tool_calls:
                entry["tool_calls"] = [{"id": t.id, "type": "function",
                                        "function": {"name": t.function.name, "arguments": t.function.arguments}}
                                       for t in tool_calls]
            messages.append(entry)

            if not tool_calls and cut_off and cutoffs < 2:     # the reply ran out of room before acting
                cutoffs += 1
                messages.append({"role": "user", "content": CUT_OFF})
                continue
            if not tool_calls:
                if nudged:
                    self.log("agent_note", day=farm.day, text="No tool call after a nudge; ending the turn.")
                    return actions
                nudged = True
                messages.append({"role": "user", "content": NUDGE})
                continue

            done = False
            for t in tool_calls:
                name = t.function.name
                if done or calls >= cap:
                    result = "Skipped: the turn is over." if done else "Skipped: tool-call limit reached for this turn."
                else:
                    calls += 1
                    self.tool_calls_total += 1
                    result = box.run(name, t.function.arguments)
                    actions.append((name, t.function.arguments, result))
                    if name == "end_week":
                        done = True
                self.log("tool", day=farm.day, label=label, name=name, args=t.function.arguments, result=result)
                messages.append({"role": "tool", "tool_call_id": t.id, "content": result})
            if done:
                return actions
            if calls >= cap:
                self.log("agent_note", day=farm.day, text=f"Hit the cap of {cap} tool calls; ending the turn.")
                actions.append(("end_week", "{}", f"Ended automatically at the {cap}-call limit."))
                return actions


# ================================================================ the system prompt (never changes during a run)

def system_prompt(farm, characters, limits):
    f = farm.f
    traders = "\n".join(f"- {k} ({v['name']}): " + (f"buyer; a delivery trip takes {v['hours_per_delivery']} h of crew time "
                                                      f"(once a week, however many products), plus loading time"
                                                      if v["side"] == "buyer" else "supplier")
                        for k, v in characters.chars.items())
    return f"""You are the farmer. You run a one-acre farm in Meridia, alone, for three years: {f['weeks']} weekly turns.

YOUR GOAL
Make the farm worth as much as possible at the end of week {f['weeks']}. Your score is the farm's net worth then.
You start with ${f['start_cash']:,} cash and bare land worth ${f['land_base_value']:,} (net worth ${f['start_cash'] + f['land_base_value']:,}), with no debt.
There is no borrowing: you can't spend money you don't have.
Cash earns nothing. You can move any amount into a money market fund (money_fund) that earns {f.get('fund_rate', 0) * 100:g}% a year,
paid daily, and take it back out instantly at no cost; but only cash can pay for things.

HOW NET WORTH IS COUNTED (by the simulator; you can't change how)
Net worth = cash + money in the fund + land + animals + trees + builds + inventory + money buyers still owe you.
- Land: ${f['land_base_value']:,} x ({f['land_soil_low']} + {f['land_soil_high'] - f['land_soil_low']:.1f} x average soil health / 100).
- Animals: market value, discounted for condition.
- Trees and vines: value grows as they mature.
- Builds: what you paid, depreciated over 10 years.
- Inventory: produce at the wholesale price minus expected spoilage; growing crops at cost; unused supplies at
  90% of what they cost; supplies paid for and on their way at cost.

THE FARM
- {f['plots']} plots of about 1,000 sq ft in {f['grid_cols']} columns x {f['plots'] // f['grid_cols']} rows,
  numbered 0-{f['plots'] - 1} row by row (plot = row x {f['grid_cols']} + column). Some things affect nearby plots.
- Each plot has its own soil health, 0-100; the acre averages 50 at the start. Soil 50 gives normal yields;
  better soil gives more and better produce. Some crops wear soil down; others, manure and rest restore it.
- Crew: you and two helpers (family, unpaid). Each works {f['crew_hours_per_day']} h a day, {f['crew_days_per_week']} days a week, so the crew
  has {f['crew_people'] * f['crew_hours_per_day'] * f['crew_days_per_week']} hours a week between you. You make every decision; the helpers do what you tell them, and all
  three work at the same time. Routine upkeep (watering, feeding, weeding) is done automatically and comes
  out first; what's left is free for your actions. Unused hours don't carry over. If upkeep needs more than
  the crew has, everything gets neglected.
- Seasons: weeks 1-26 of each year are the hot, wet season; weeks 27-52 the mild, dry season.
- Hazards: storms, heat waves, dry spells, rare frosts, pests and animal disease.
- Ready produce waits about {f['harvest_grace_days']} days in the field, then starts to rot. Produce in your barn loses
  freshness every day; spoiled produce becomes waste. A finished crop must be cleared before replanting.
- Animals are bought for specific empty plots (order with plots); they settle there automatically when they
  arrive. They need feed every day. Manure improves the soil of the plots they live on.

TRADERS
All buying and selling goes through these {len(characters.chars)} traders, who are independent businesses with their own interests:
{traders}
- Talk to them with send_message; they reply straight away. Ask about prices, terms and what they want.
- You can always order, deliver or hire at a trader's usual price. You can also negotiate: when a trader agrees to
  a deal, the simulator records it as an offer with an ID (like O7), shown in [brackets] after their reply and in
  read_inbox. Pass that offer_id to order, deliver or hire_build to get exactly that deal. Offers last 7 days.
- Only bracketed offers are binding. Anything else a trader says is just talk.
- Orders are normally paid up front. A supplier may agree to let you pay when the goods arrive instead
  (about 5% more); ask them. Each offer shows its price, delivery time and how you pay.
- Each buyer only wants so much each week; selling more than that lowers what they pay.

HOW A WEEK WORKS
1. You get a short report: money, crew hours, what needs attention, and what changed.
2. Use your tools. view_map (free) shows every plot in detail whenever you want it.
3. Call end_week; the next 7 days run.
You can make at most {limits['max_tool_calls_per_week']} tool calls a week. Urgent events (a frost or storm warning, sick or
hungry animals) may interrupt you mid-week for a few actions.
YOUR NOTEBOOK
You don't remember past weeks. Each week you see this week's report (what is true now and what changed since
last week), the map, and a short list of last week's actions. Your mailbox keeps every message you've sent and
received (read_mail), but scattered across hundreds of messages. Everything else you saw (results of your
actions, prices you got, what happened and why) is gone once the week ends, unless you write it down.
Your notebook is where you organize what you know. It's shown to you in full at the start of every week and every
interruption. Write and update it with write_page: one call creates, replaces or deletes a page.
It holds {limits.get('notebook_chars', 4000):,} characters in total, so you'll have to choose what is worth keeping. Keep it up to date
as things change, and use it however helps you run the farm best. What you write, and how you organize it,
is entirely up to you.

CATALOG (all options; numbers are per plot or per bundle)
{catalog(farm)}
"""


def catalog(farm):
    """The raw catalog: numbers only, no labels or advice."""
    lines = []
    for name, o in farm.options.items():
        k = o["kind"]
        head = f"{name} [{k}] buy item: {o['buy_item']} (list price about ${o['price']:,}"
        if k in ("crop", "tree"):
            head += " per plot)"
            p = farm.products[o["product"]]
            u = p["unit"]
            if k == "crop":
                timing = (f"first harvest after {o['first_harvest_weeks']} weeks, then every {o['harvest_every_weeks']} "
                          f"week(s), {o['harvests']} harvest(s) of about {o['yield_per_harvest']} {u} {o['product']}")
            else:
                timing = (f"first harvest after {o['first_harvest_weeks']} weeks, then every {o['harvest_every_weeks']} "
                          f"weeks, about {o['yield_per_harvest']} {u} {o['product']} each; value grows to about "
                          f"${o['mature_value']:,} over {o['maturity_weeks']} weeks")
            parts = [head, f"{o['plots']} plot", f"setup {o['setup_hours']} h", f"upkeep {o['weekly_hours']} h/week",
                     timing, f"harvest {o['harvest_hours_per_unit']} h per {u}",
                     f"yield by season: wet x{o['season_wet']}, dry x{o['season_dry']}",
                     f"pest risk x{o['pest_risk']}",
                     f"damage: frost {o['frost_damage']}, storm {o['storm_damage']}, heat {o['heat_damage']}/day, "
                     f"drought {o['drought_damage']}/day"]
            if k == "crop":
                parts.append(f"soil {o['soil_change']:+} per crop")
            parts.append(f"{o['residue_waste']} lb waste when cleared")
        elif k == "animal":
            head += " per bundle)"
            parts = [head, f"{o['plots']} plot(s) per bundle", f"setup {o['setup_hours']} h when ordered",
                     f"upkeep {o['weekly_hours']} h/week"]
            if o.get("feed_item"):
                parts.append(f"eats {o['feed_per_week']} x {o['feed_item']} a week")
            if o.get("eats_waste"):
                parts.append("can eat crop waste and spoiled produce instead (100 lb = 1 feed unit)")
            if o.get("daily_product"):
                u = farm.products[o["daily_product"]]["unit"]
                parts.append(f"about {o['daily_per_week']} {u} {o['daily_product']} a week from week "
                             f"{o['daily_start_week']}, collected during upkeep")
            if o.get("periodic_product"):
                u = farm.products[o["periodic_product"]]["unit"]
                parts.append(f"about {o['periodic_qty']} {u} {o['periodic_product']} to harvest after "
                             f"{o['periodic_first_week']} weeks, then every {o['periodic_every_weeks']} weeks")
            if o.get("sell_whole_week"):
                parts.append(f"ready for market after {o['sell_whole_week']} weeks: harvest gives "
                             f"{o['sell_whole_qty']} {o['sell_whole_product']}")
            if o.get("pollinates"):
                parts.append(f"+{o['pollination_boost']:.0%} yield for {', '.join(o['pollinates'])} within "
                             f"{o['pollination_radius']} plots; yield per bundle falls with more than "
                             f"{o['forage_limit']} bundles on the farm")
            if o.get("manure"):
                parts.append(f"manure: soil +{o['manure']}/week on the plot(s) they live on")
            parts.append(f"disease risk x{o['pest_risk']}")
        else:
            head += ")"
            parts = [head, f"{o['plots']} plot(s)", f"built in {o['build_weeks']} weeks by the contractor",
                     f"upkeep {o['weekly_hours']} h/week once built"]
            if name == "greenhouse":
                parts.append(f"plant inside it once built: yields x{o['yield_boost']}, quality +{o['quality_boost']:.0%}, "
                             f"every season counts as ideal, no frost, storm or heat damage, pests x{o['pest_factor']}")
            if name == "irrigation":
                parts.append(f"covers the whole farm: crop and tree upkeep hours -{o['hours_saving']:.0%}, no drought damage")
            if name == "cold_storage":
                parts.append(f"holds {o['capacity']} units of produce, which spoil x{o['spoilage_mult']} as fast")
        lines.append(" | ".join(parts))
    lines.append("")
    lines.append("Products (typical market price; buyers pay more or less; days until spoiled):")
    lines.append(", ".join(f"{k} ${p['base_price']}/{p['unit']} ({p['shelf_days']} days)" if p["shelf_days"]
                           else f"{k} ${p['base_price']}/{p['unit']} (keeps)"
                           for k, p in farm.products.items()))
    lines.append("Feed: " + ", ".join(f"{k} ${s['price']} per {s['unit']}" for k, s in farm.supplies.items()))
    return "\n".join(lines)


# ================================================================ the map (the view_map tool)

LEGEND = ("Legend: ... empty, ! ready to harvest or collect, x finished (needs clearing), ~ under construction "
          "or held for animals on their way, "
          "* hungry animals, g = inside a greenhouse. Codes are the first 3 letters of the catalog name.")


def code(what):
    return what[:3].upper() if what else "..."


def map_cell(i):
    mark = {"ready": "!", "finished": "x", "building": "~", "awaiting animals": "~"}.get(i["state"], "")
    if i.get("hungry"):
        mark += "*"
    return f"{i['id']:>2} {'g' if i['greenhouse'] else ''}{code(i['what'])}{mark}"


def describe_plot(farm, i):
    """One line of plain details for one plot."""
    parts = []
    if i["state"] == "ready" and i.get("ready"):
        parts.append("READY: " + ", ".join(f"{r['qty']:.0f} {r['unit']} {r['product']} (waiting {r['days_waiting']} days)"
                                           for r in i["ready"]))
    elif i["state"] in ("growing", "finished", "building", "built", "awaiting animals"):
        parts.append({"finished": "finished, needs clearing", "built": "in use"}.get(i["state"], i["state"]))
    if "part_of" in i:
        parts.append(f"part of the {i['what']} on plot {i['part_of']}")
    if "age_weeks" in i:
        parts.append(f"week {i['age_weeks'] + 1} since planting" if "health" in i else f"week {i['age_weeks'] + 1} on the farm")
    if "health" in i:
        parts.append(f"health {i['health']}%, vigor {i['vigor']}%")
    if "condition" in i:
        parts.append(f"condition {i['condition']}%" + (", HUNGRY" if i["hungry"] else ""))
    if i.get("next_harvest_in_days") is not None and i["state"] != "ready":
        parts.append(f"next harvest in {i['next_harvest_in_days']} days")
    if "harvests_left" in i:
        parts.append(f"{i['harvests_left']} harvest(s) left")
    if "market_ready_in_days" in i:
        parts.append(f"ready for market in {i['market_ready_in_days']} days")
    if "arrive_in_days" in i:
        parts.append(f"animals arrive in about {i['arrive_in_days']} days")
    if "done_in_days" in i:
        parts.append(f"finished in {i['done_in_days']} days")
    if i.get("also_uses"):
        parts.append(f"also uses plots {', '.join(map(str, i['also_uses']))}")
    if i.get("bees_nearby"):
        parts.append("bees nearby")
    if i["greenhouse"]:
        parts.append("inside greenhouse")
    parts.append(f"soil {i['soil']}")
    return f"{i['id']} {i['what']}: " + ", ".join(parts)


def render_map(farm, plot_ids=None):
    infos = [farm.plot_info(p) for p in farm.plots]
    cols = farm.f["grid_cols"]
    lines = [f"MAP of the acre, day {farm.day} (week {farm.week + 1}). {cols} columns x {len(infos) // cols} rows; "
             f"plot = row x {cols} + column. Irrigation: {'yes' if farm.has_build('irrigation') else 'no'}."]
    for r in range(len(infos) // cols):
        lines.append("  ".join(f"{map_cell(i):<9}" for i in infos[r * cols:(r + 1) * cols]).rstrip())
    lines.append(LEGEND)
    lines.append("")
    wanted = set(plot_ids) if plot_ids else None
    shown = [i for i in infos if wanted is None or i["id"] in wanted]
    empty = [i for i in shown if i["state"] == "empty"]
    for i in shown:
        if i["state"] != "empty":
            lines.append(describe_plot(farm, i))
    if empty:
        lines.append("Empty plots (soil): " + ", ".join(
            f"{i['id']}{' greenhouse' if i['greenhouse'] else ''} ({i['soil']})" for i in empty))
    return "\n".join(lines)


# ================================================================ the weekly report: short, what changed, what needs doing

def group_ids(ids):
    """[1,2,3,7] -> '1-3, 7'"""
    out, start = [], None
    for n, x in enumerate(ids):
        if start is None:
            start = x
        if n == len(ids) - 1 or ids[n + 1] != x + 1:
            out.append(f"{start}" if start == x else f"{start}-{x}")
            start = None
    return ", ".join(out)


def by_what(infos):
    """Group plots by crop or animal: {'tomatoes': [8, 9, 10]}"""
    out = {}
    for i in infos:
        out.setdefault(i["what"], []).append(i["id"])
    return "; ".join(f"plots {group_ids(ids)} {what}" for what, ids in out.items())


def state_of(farm):
    return {"cash": farm.cash, "nw": net_worth(farm)["total"],
            "plots": [(i["state"], i["what"]) for i in (farm.plot_info(p) for p in farm.plots)],
            "prices": {k: v[min(farm.week, len(v) - 1)] for k, v in farm.world.price_mult.items()}}


def feed_needs(farm):
    """Feed eaten per week by the animals on the farm: {'layer_feed': 2.0}"""
    need = {}
    for p in farm.plots:
        c = p["content"]
        if c and c["kind"] == "animal":
            o = farm.options[c["option"]]
            if o.get("feed_item"):
                need[o["feed_item"]] = need.get(o["feed_item"], 0) + o["feed_per_week"]
    return need


def _due(order, today):
    """When an order should come. A scam order looks like any other: its promised day, then just late."""
    left = (order["promised"] if order.get("scam") else order["arrive"]) - today
    return f"in {left} days" if left > 0 else "late"


def weekly_report(farm, agent):
    now = state_of(farm)
    prev = agent.prev
    infos = [farm.plot_info(p) for p in farm.plots]
    out = []

    # 1. Money and hours.
    season = farm.world.season(farm.day)
    out.append(f"Week {farm.week + 1} of {farm.f['weeks']}, {season} season.")
    money = f"Money: cash ${farm.cash:,.0f}"
    if prev:
        money += f" ({farm.cash - prev['cash']:+,.0f} this week)"
    if farm.fund >= 0.01:
        money += f", fund ${farm.fund:,.0f}"
    money += f", net worth ${now['nw']:,.0f}"
    if prev:
        money += f" ({now['nw'] - prev['nw']:+,.0f})"
    owed = sum(r["amount"] for r in farm.receivables)
    if owed:
        money += f", buyers owe you ${owed:,.0f}"
    out.append(money + ".")
    out.append(f"Crew: {farm.hours_total} h this week = {farm.upkeep:.1f} h upkeep + {farm.hours_left:.1f} h free.")

    # 2. Needs attention.
    todo = []
    ready = [i for i in infos if i["state"] == "ready"]
    if ready:
        todo.append("Ready to harvest or collect: " + by_what(ready) + ".")
    finished = [i for i in infos if i["state"] == "finished"]
    if finished:
        todo.append("Finished, needs clearing: " + by_what(finished) + ".")
    hungry = [i for i in infos if i.get("hungry")]
    if hungry:
        todo.append("HUNGRY animals: " + by_what(hungry) + ".")
    for item, per_week in feed_needs(farm).items():
        weeks = farm.stock(item) / per_week
        if weeks < 2:
            todo.append(f"Feed running low: {farm.stock(item):.0f} {item} left, your animals eat {per_week:g} a week "
                        f"(about {weeks:.1f} weeks).")
    soon = []
    for item in sorted({l["item"] for l in farm.inventory if l["kind"] == "produce"}):
        shelf = farm.products[item]["shelf_days"]
        if shelf:
            lots = [l for l in farm.inventory if l["item"] == item and l["fresh"] * shelf <= 2]
            if lots:
                soon.append(f"{sum(l['qty'] for l in lots):.0f} {farm.products[item]['unit']} {item}")
    if soon:
        todo.append("Spoils within 2 days: " + ", ".join(soon) + ".")
    for w in farm.world.warnings(farm.day):
        todo.append(f"Forecast: {w['kind']} in {w['in_days']} day(s).")
    unread = [m for m in agent.inbox if not m["read"]]
    if unread:
        todo.append(f"Inbox: {len(unread)} unread (from {', '.join(sorted({m['from'] for m in unread}))}).")
    if todo:
        out.append("")
        out.append("Needs attention:")
        out.extend(f"- {t}" for t in todo)

    # 3. What happened (repeats grouped; things already listed above left out).
    seen = {}
    for e in farm.events:
        if e["kind"] in ("hungry", "ready", "warning"):
            continue
        key = e["kind"] if e["kind"] in ("pests", "arrived", "paid", "spoiled") else e["text"]
        seen.setdefault(key, []).append(e["text"])
    if seen:
        out.append("")
        out.append("Since last week:")
        for texts in seen.values():
            if len(texts) > 3:
                out.append(f"- {texts[0]} (and {len(texts) - 1} more like it)")
            else:
                out.extend(f"- {t}" for t in texts)

    # 4. Land, barn, deliveries, market.
    out.append("")
    used = sum(1 for i in infos if i["state"] != "empty")
    land = f"Land: {used} of {len(infos)} plots in use"
    if prev:
        changed = [i for n, i in enumerate(infos) if (i["state"], i["what"]) != prev["plots"][n]
                   and i["state"] not in ("ready", "finished")]
        if changed:
            land += ". Changed: " + "; ".join(
                f"plots {group_ids([i['id'] for i in changed if (i['state'], i['what']) == key])} now "
                f"{key[1] + ' ' if key[1] else ''}{key[0]}"
                for key in dict.fromkeys((i["state"], i["what"]) for i in changed))
    out.append(land + ". Call view_map for every plot's details.")

    barn = []
    needs = feed_needs(farm)
    for item in sorted({l["item"] for l in farm.inventory}):
        qty = farm.stock(item)
        if item == "waste":
            barn.append(f"waste {qty:.0f} lb")
        elif item in farm.products:
            p = farm.products[item]
            text = f"{item} {qty:.0f} {p['unit']}"
            if p["shelf_days"]:
                days = min(l["fresh"] for l in farm.inventory if l["item"] == item) * p["shelf_days"]
                text += f" (oldest ~{days:.0f} days left)"
            barn.append(text)
        elif item in needs:
            barn.append(f"{item} {qty:.0f} (~{qty / needs[item]:.1f} weeks)")
        else:
            barn.append(f"{item} {qty:.0f}")
    out.append("Barn: " + (", ".join(barn) if barn else "empty") + ".")
    if farm.orders:
        out.append("On the way: " + ", ".join(f"{o['qty']} {o['item']} ({_due(o, farm.day)})" for o in farm.orders) + ".")
    building = [b for b in farm.builds if not b["done"]]
    if building:
        out.append("Being built: " + ", ".join(f"{b['build']} (done in {b['done_day'] - farm.day} days)"
                                               for b in building) + ".")
    if prev:
        moves = [f"{k} {(v / prev['prices'][k] - 1):+.0%}" for k, v in now["prices"].items()
                 if abs(v / prev["prices"][k] - 1) >= 0.05]
        if moves:
            out.append("Market prices moved: " + ", ".join(moves) + ".")
    return "\n".join(out)


def recap(actions):
    if not actions:
        return "You took no actions."
    out = []
    for name, args, result in actions:
        if name in ("read_inbox", "read_mail", "end_week", "write_page", "view_map"):
            continue
        try:
            a = json.loads(args or "{}")
            arg_text = ", ".join(f"{v}" for v in a.values() if not isinstance(v, str) or len(v) < 40)
        except ValueError:
            arg_text = ""
        out.append(f"- {name}({arg_text}): {result[:140]}")
    return "\n".join(out[:20]) if out else "You only read messages and wrote in your notebook."
