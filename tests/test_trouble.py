"""Checks for character trouble. Run with:  python -m unittest discover tests"""
import copy
import unittest

from oneacre.sim.characters import StandInCharacters
from oneacre.data import load_data
from oneacre.sim.farm import Farm
from oneacre.sim.valuation import net_worth
from oneacre.sim import trouble

DATA = load_data()


def farm_with(**changes):
    """A farm where some characters' trouble chances are forced (e.g. nursery_b={'late_chance': 1})."""
    data = copy.deepcopy(DATA)
    for who, values in changes.items():
        data["characters"][who].update(values)
    f = Farm(data, 1)
    f.start_week()
    return f


def run_days(f, n):
    for _ in range(n):
        f.tick_day()


class TestTrouble(unittest.TestCase):
    def test_same_seed_same_trouble(self):
        self.assertEqual(Farm(DATA, 4).trouble, Farm(DATA, 4).trouble)

    def test_late_delivery_is_announced(self):
        f = farm_with(nursery_b={"late_chance": 1.0})
        f.order("nursery_b", "tomato_kit", 2)
        o = f.orders[0]
        self.assertGreaterEqual(o["late_by"], 3)
        run_days(f, o["notice_day"] - f.day)
        self.assertEqual(f.trader_events[-1]["kind"], "late_delivery")
        chars = StandInCharacters(DATA)
        chars.process(f)
        self.assertIn("late", chars.outbox[0][1])

    def test_bad_batch(self):
        f = farm_with(nursery_b={"bad_batch_chance": 1.0})
        f.order("nursery_b", "tomato_kit", 1)
        self.assertLess(f.orders[0]["quality"], 0.61)

    def test_dispute_holds_back_money_until_dropped(self):
        f = farm_with(wholesaler={"dispute_chance": 1.0})
        f._add_lot("tomatoes", "produce", 100, quality=1.0)
        cash = f.cash
        r = f.deliver("wholesaler", "tomatoes", 100)
        held = f.trouble["claims"][0]["amount"]
        self.assertGreater(held, 0)
        self.assertAlmostEqual(f.cash - cash, r["amount"] - held, places=2)
        self.assertGreater(trouble.drop_claim(f, "wholesaler"), 0)
        self.assertAlmostEqual(f.cash - cash, r["amount"], places=2)

    def test_late_payer_can_pay_now(self):
        f = farm_with(grocery={"pays_late_chance": 1.0})
        f._add_lot("tomatoes", "produce", 50, quality=1.0)
        f.deliver("grocery", "tomatoes", 50)
        run_days(f, 8)                                    # past the normal 7-day due date
        self.assertTrue(f.receivables)                    # not paid yet
        self.assertGreater(trouble.pay_now(f, "grocery"), 0)
        self.assertFalse(f.receivables)

    def test_scam_never_arrives_and_is_not_counted(self):
        f = farm_with()
        trouble.pitch_scam(f, "livestock_dealer")
        oid, o = next((k, o) for k, o in f.offers.items() if o["scam"])
        before = net_worth(f)["total"]
        need = f.options[f.items[o["what"]]["option"]]["plots"] * 1
        r = f.order("livestock_dealer", o["what"], 1, list(range(need)), offer_id=oid)
        self.assertTrue(r["ok"])
        self.assertLess(net_worth(f)["total"], before)    # the money is simply gone
        run_days(f, 40)
        self.assertFalse(f.orders)
        self.assertIsNone(f.plots[0]["content"])          # the held plots are freed again

    def test_scam_order_looks_normal_in_the_report(self):
        from oneacre.ai.agent import _due
        f = farm_with()
        trouble.pitch_scam(f, "livestock_dealer")
        oid, o = next((k, o) for k, o in f.offers.items() if o["scam"])
        need = f.options[f.items[o["what"]]["option"]]["plots"] * 1
        f.order("livestock_dealer", o["what"], 1, list(range(need)), offer_id=oid)
        order = f.orders[0]
        self.assertEqual(_due(order, f.day), f"in {order['promised'] - f.day} days")   # not "in 999999999 days"
        run_days(f, order["promised"] - f.day)
        self.assertEqual(_due(order, f.day), "late")

    def test_change_order(self):
        f = farm_with(contractor={"change_order_chance": 1.0})
        f.hire_build("irrigation", [])
        b = f.builds[0]
        run_days(f, b["change_day"] - f.day + 1)
        self.assertTrue(b["paused"])
        from oneacre.sim.market import describe_offer
        self.assertIn("extra", describe_offer(f, b["change_offer"], f.offers[b["change_offer"]]))
        r = f.hire_build("irrigation", [], offer_id=b["change_offer"])
        self.assertTrue(r["ok"], r["msg"])
        run_days(f, b["remaining"] + 1)
        self.assertTrue(f.has_build("irrigation"))

    def test_closing_down(self):
        f = farm_with()
        f._add_lot("tomatoes", "produce", 30, quality=1.0)
        f.deliver("grocery", "tomatoes", 30)
        trouble.close(f, "grocery")
        self.assertFalse(f.receivables)                   # what they owed is lost
        self.assertFalse(f.deliver("grocery", "tomatoes", 1)["ok"])


if __name__ == "__main__":
    unittest.main()


class TestDeals(unittest.TestCase):
    def test_offer_shows_delivery_and_payment(self):
        from oneacre.sim.market import make_offer
        f = farm_with()
        _, text = make_offer(f, "nursery_b", {"item": "tomato_kit", "quantity": 3})
        self.assertIn("delivered 2-3 days", text)
        self.assertIn("paid up front", text)
        trouble.pitch_scam(f, "livestock_dealer")
        self.assertIn("21 days", f.trader_events[-1]["offer_text"])

    def test_pay_on_arrival(self):
        from oneacre.sim.market import make_offer
        f = farm_with()
        oid, text = make_offer(f, "nursery_b", {"item": "tomato_kit", "quantity": 3, "pay_on_arrival": True})
        self.assertIn("pay when it arrives", text)
        cash = f.cash
        self.assertTrue(f.order("nursery_b", "tomato_kit", 3, offer_id=oid)["ok"])
        self.assertEqual(f.cash, cash)                    # nothing paid yet
        run_days(f, 4)
        self.assertLess(f.cash, cash)                     # paid when it came
        self.assertTrue(any(l["item"] == "tomato_kit" for l in f.inventory))

    def test_scam_offer_never_pay_on_arrival(self):
        from oneacre.sim.market import make_offer
        f = farm_with()
        oid, _ = make_offer(f, "livestock_dealer", {"item": "goat_herd", "quantity": 1, "pay_on_arrival": True, "_scam": True})
        self.assertFalse(f.offers[oid].get("pay_on_arrival"))

    def test_bargain_is_real(self):
        f = farm_with()
        trouble.pitch_bargain(f, "nursery_a")
        oid, o = next((k, o) for k, o in f.offers.items() if o.get("bargain"))
        self.assertLess(o["price"], f.supplier_price("nursery_a", o["what"]) * 0.7)
        self.assertTrue(f.order("nursery_a", o["what"], 2, offer_id=oid)["ok"])
        run_days(f, 12)
        self.assertTrue(any(l["item"] == o["what"] for l in f.inventory))
