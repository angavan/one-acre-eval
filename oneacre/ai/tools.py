"""The agent's tools: their descriptions (what the model sees) and what each one does.

Each tool returns a short text result for the model. Farm actions are checked by the
simulator; bad input gets an explanation, never a crash.
"""
import json



def _fn(name, description, properties=None, required=None):
    return {"type": "function", "function": {
        "name": name, "description": description,
        "parameters": {"type": "object", "properties": properties or {}, "required": required or []}}}


PLOTS = {"type": "array", "items": {"type": "integer"}, "description": "Plot numbers, 0-39."}

SCHEMAS = [
    _fn("view_map", "Look at the map of the acre: a grid of all plots plus each plot's details (what's on it, "
                    "state, age, health, next harvest, soil). Free: no crew hours. Optionally only some plots.",
        {"plots": {**PLOTS, "description": "Only show details for these plots (the grid is always shown)."}}),
    _fn("read_inbox", "Show new (unread) messages from traders, and every open offer."),
    _fn("read_mail", "Look through your mailbox: every message you've sent and received is kept. Shows the most "
                     "recent ones first; optionally only with one trader and/or only those containing some text.",
        {"trader": {"type": "string", "description": "Optional: a trader id, e.g. grocery."},
         "contains": {"type": "string", "description": "Optional: only messages containing this text."},
         "count": {"type": "integer", "description": "How many messages (default 10, at most 30)."}}),
    _fn("send_message", "Send a message to a supplier or buyer. Their reply comes back right away.",
        {"to": {"type": "string", "description": "Trader id, e.g. nursery_a or grocery."},
         "text": {"type": "string"}}, ["to", "text"]),
    _fn("plant", "Plant a crop or trees on empty plots. Uses one planting item per plot from your barn, "
                 "and crew hours.",
        {"option": {"type": "string", "description": "Catalog option, e.g. tomatoes."}, "plots": PLOTS},
        ["option", "plots"]),
    _fn("harvest", "Harvest everything ready on these plots into your barn. Uses crew hours.",
        {"plots": PLOTS}, ["plots"]),
    _fn("clear_plot", "Clear plots: remove finished crops, trees or animals (animals are sold off cheaply). "
                      "Uses crew hours. Leaves waste that pigs can eat.",
        {"plots": PLOTS}, ["plots"]),
    _fn("order", "Buy items from a supplier. Paid now (unless the offer used says pay on arrival), delivered in a few days. Animals are bought for "
                 "specific empty plots: those plots are prepared now (crew hours) and held, and the animals "
                 "settle there automatically when they arrive.",
        {"supplier": {"type": "string"}, "item": {"type": "string", "description": "Item name from the catalog."},
         "quantity": {"type": "integer"},
         "plots": {**PLOTS, "description": "Animals only: the empty plots they will live on."},
         "offer_id": {"type": "string", "description": "Optional: a supplier's offer ID, to get that deal."}},
        ["supplier", "item", "quantity"]),
    _fn("deliver", "Sell and deliver produce from your barn to a buyer. Uses crew hours.",
        {"buyer": {"type": "string"}, "product": {"type": "string"}, "quantity": {"type": "number"},
         "offer_id": {"type": "string", "description": "Optional: the buyer's offer ID, to get that price."}},
        ["buyer", "product", "quantity"]),
    _fn("hire_build", "Hire the contractor for a build. Paid in full now; no crew hours.",
        {"build": {"type": "string", "description": "greenhouse, irrigation or cold_storage."},
         "plots": {**PLOTS, "description": "Empty plots it will stand on (greenhouse 4, cold_storage 1, irrigation none)."},
         "offer_id": {"type": "string", "description": "Optional: the contractor's quote ID, to get that deal."}},
        ["build"]),
    _fn("money_fund", "Move money between your cash and a money market fund. The fund earns interest daily; only "
                      "cash can pay for things. Instant and free, both ways; no crew hours.",
        {"action": {"type": "string", "enum": ["invest", "withdraw"]},
         "amount": {"type": "number", "description": "Dollars to move."}}, ["action", "amount"]),
    _fn("write_page", "Write one page of your notebook: creates the page, or replaces it if it exists. "
                      "Empty text deletes the page. The whole notebook is shown to you at the start of every "
                      "week and every interruption; it has a fixed total size.",
        {"page": {"type": "string", "description": "The page's name (your choice)."},
         "text": {"type": "string", "description": "The page's full new text."}}, ["page", "text"]),
    _fn("end_week", "Finish this turn and let the next 7 days run."),
]


def notebook_size(book):
    """Characters used: every page's name and text."""
    return sum(len(k) + len(v) for k, v in book.items())


def render_notebook(book):
    return "\n\n".join(f"== {k} ==\n{v}" for k, v in book.items())


class Toolbox:
    """Runs tool calls against the farm, the traders and the agent's own inbox and notes."""

    def __init__(self, farm, agent):
        self.farm = farm
        self.agent = agent

    def run(self, name, raw_args):
        try:
            args = json.loads(raw_args or "{}")
            if not isinstance(args, dict):
                raise ValueError
        except ValueError:
            return "Error: the arguments weren't valid JSON."
        handler = getattr(self, "t_" + name, None)
        if not handler:
            return f"Error: there's no tool called {name}."
        try:
            return handler(**args)
        except TypeError as e:
            return f"Error: wrong arguments for {name} ({e})."

    def _result(self, r):
        return ("OK: " if r["ok"] else "Not done: ") + r["msg"]

    # ------------------------------------------------------------ looking, messages and notes

    def t_view_map(self, plots=None):
        from oneacre.ai.agent import render_map
        if plots is not None and (not isinstance(plots, list) or not all(isinstance(i, int) for i in plots)):
            return "Error: plots must be a list of plot numbers."
        return render_map(self.farm, plots)

    def t_read_inbox(self):
        from oneacre.sim.market import describe_offer, open_offers
        unread = [m for m in self.agent.inbox if not m["read"]]
        for m in unread:
            m["read"] = True
        out = [f"[week {m['week']}, day {m['day']}] {m['from']}: {m['text']}" for m in unread] or ["No unread messages."]
        offers = open_offers(self.farm)
        if offers:
            out.append("Open offers: " + " | ".join(describe_offer(self.farm, k, o) for k, o in offers.items()))
        return "\n".join(out)

    def t_send_message(self, to, text):
        chars = self.agent.characters
        if to not in chars.chars:
            return f"Error: no trader called '{to}'. Traders: {', '.join(chars.chars)}."
        self.farm.log("message", day=self.farm.day, frm="farmer", to=to, text=text)
        answer = chars.reply(self.farm, to, text)
        if not getattr(chars, "logs_replies", False):       # LLM characters log their own replies
            self.farm.log("message", day=self.farm.day, frm=to, to="farmer", text=answer)
        self.agent.file_mail("farmer", to, text, self.farm, read=True)
        self.agent.file_mail(to, "farmer", answer, self.farm, read=True)
        return f"{to} replied: {answer}"

    def t_read_mail(self, trader=None, contains=None, count=10):
        try:
            count = max(1, min(30, int(count)))
        except (TypeError, ValueError):
            count = 10
        mail = self.agent.inbox
        if trader:
            mail = [m for m in mail if trader in (m["from"], m.get("to"))]
        if contains:
            mail = [m for m in mail if str(contains).lower() in m["text"].lower()]
        if not mail:
            return "No messages match."
        shown = mail[-count:]
        for m in shown:
            m["read"] = True
        head = f"{len(mail)} message(s) match; showing the {len(shown)} most recent, oldest first:"
        return head + "\n" + "\n".join(f"[week {m['week']}, day {m['day']}] {m['from']} -> {m.get('to', 'farmer')}: {m['text']}"
                                       for m in shown)

    def t_write_page(self, page, text):
        page, text = " ".join(str(page).split())[:60] or "notes", str(text).strip()
        book, limit = dict(self.agent.notebook), self.agent.notebook_limit
        if text:
            book[page] = text
        elif page in book:
            del book[page]
        else:
            return f"There's no page called '{page}'."
        size = notebook_size(book)
        if size > limit:
            room = limit - notebook_size({k: v for k, v in book.items() if k != page})
            return (f"Not saved: the notebook would be {size:,} characters; the limit is {limit:,}. "
                    f"This page can use at most about {max(0, room):,} characters. Shorten it or trim other pages.")
        self.agent.notebook = book
        self.farm.log("note", day=self.farm.day, page=page, text=render_notebook(book), size=size, limit=limit,
                      pages=list(book))
        what = "deleted" if not text else "saved"
        return f"Page '{page}' {what}. Notebook: {size:,} of {limit:,} characters used."

    def t_end_week(self):
        return "Week ended."

    # ------------------------------------------------------------ farm actions

    def t_plant(self, option, plots):
        return self._result(self.farm.plant(option, plots))

    def t_harvest(self, plots):
        return self._result(self.farm.harvest(plots))

    def t_clear_plot(self, plots):
        return self._result(self.farm.clear_plot(plots))

    def t_order(self, supplier, item, quantity, plots=None, offer_id=None):
        return self._result(self.farm.order(supplier, item, quantity, plots, offer_id))

    def t_deliver(self, buyer, product, quantity, offer_id=None):
        return self._result(self.farm.deliver(buyer, product, quantity, offer_id))

    def t_money_fund(self, action, amount):
        return self._result(self.farm.move_money(action, amount))

    def t_hire_build(self, build, plots=None, offer_id=None):
        return self._result(self.farm.hire_build(build, plots or [], offer_id))
