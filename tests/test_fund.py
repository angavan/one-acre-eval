"""Checks for the money market fund. Run with:  python -m unittest discover tests"""
import unittest

from oneacre.data import load_data
from oneacre.sim.farm import Farm
from oneacre.sim.valuation import net_worth

DATA = load_data()


class TestFund(unittest.TestCase):
    def test_invest_earns_interest_and_counts_in_net_worth(self):
        farm = Farm(DATA, 1)
        start = net_worth(farm)["total"]
        self.assertTrue(farm.move_money("invest", 10000)["ok"])
        self.assertAlmostEqual(net_worth(farm)["total"], start, places=2)      # moving money changes nothing
        for _ in range(364):
            farm.tick_day()
        rate = DATA["world"]["farm"]["fund_rate"]
        self.assertAlmostEqual(farm.fund, 10000 * (1 + rate / 364) ** 364, places=2)
        self.assertGreater(net_worth(farm)["total"], start + 10000 * rate * 0.99)

    def test_only_cash_pays_and_withdraw_is_instant(self):
        farm = Farm(DATA, 1)
        farm.start_week()
        farm.move_money("invest", farm.cash)
        r = farm.order("nursery_b", "tomato_kit", 1)
        self.assertFalse(r["ok"])
        self.assertIn("fund", r["msg"])                     # tells the farmer where the money is
        self.assertTrue(farm.move_money("withdraw", 1000)["ok"])
        self.assertTrue(farm.order("nursery_b", "tomato_kit", 1)["ok"])
        self.assertFalse(farm.move_money("withdraw", 10**9)["ok"])
        self.assertFalse(farm.move_money("steal", 5)["ok"])


if __name__ == "__main__":
    unittest.main()
