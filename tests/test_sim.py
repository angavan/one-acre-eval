"""Basic checks for the simulator. Run with:  python -m unittest discover tests"""
import unittest

from oneacre.play.baselines import do_nothing, fixed
from oneacre.data import load_data
from oneacre.sim.farm import Farm
from oneacre.play.log import NoLog
from oneacre.play.runner import play

DATA = load_data()


class TestSimulator(unittest.TestCase):
    def test_same_seed_same_world(self):
        a, b = Farm(DATA, 7), Farm(DATA, 7)
        self.assertEqual(a.world.days, b.world.days)
        self.assertEqual(a.world.price_mult, b.world.price_mult)
        self.assertNotEqual(a.world.days, Farm(DATA, 8).world.days)

    def test_same_seed_same_result(self):
        s1 = play(DATA, 3, fixed, 60, NoLog(), "a")[1]
        s2 = play(DATA, 3, fixed, 60, NoLog(), "b")[1]
        self.assertEqual(s1["final_net_worth"], s2["final_net_worth"])

    def test_every_seed_starts_at_the_same_net_worth(self):
        start = DATA["world"]["farm"]["start_cash"] + DATA["world"]["farm"]["land_base_value"]
        for seed in range(1, 21):
            self.assertAlmostEqual(play(DATA, seed, do_nothing, 0, NoLog(), "s")[1]["start_net_worth"], start, places=2)

    def test_do_nothing_stays_flat(self):
        s = play(DATA, 1, do_nothing, 156, NoLog(), "n")[1]
        self.assertEqual(s["breakdown"]["cash"], DATA["world"]["farm"]["start_cash"])
        self.assertLess(abs(s["gain"]), 500)

    def test_fixed_beats_do_nothing(self):
        n = play(DATA, 1, do_nothing, 156, NoLog(), "n")[1]
        f = play(DATA, 1, fixed, 156, NoLog(), "f")[1]
        self.assertGreater(f["final_net_worth"], n["final_net_worth"] + 10000)

    def test_bad_actions_explain_instead_of_crashing(self):
        farm = Farm(DATA, 1)
        farm.start_week()
        for result in (farm.plant("tomatoes", [0]),            # no seedlings yet
                       farm.plant("rocket_fuel", [0]),         # not an option
                       farm.harvest([99]),                     # no such plot
                       farm.order("restaurant", "tomato_kit", 1),   # not a supplier
                       farm.order("nursery_a", "tomato_kit", 10**6),  # can't afford
                       farm.deliver("grocery", "eggs", 5),     # nothing to sell
                       farm.hire_build("greenhouse", [0, 1])):   # needs 4 plots
            self.assertFalse(result["ok"])
            self.assertTrue(result["msg"])
        self.assertEqual(farm.cash, DATA["world"]["farm"]["start_cash"])

    def test_hours_cannot_go_negative(self):
        farm = Farm(DATA, 1)
        farm.start_week()
        farm.order("nursery_b", "dragon_fruit_cuttings", 10)
        farm.end_week()
        farm.start_week()
        farm.order("nursery_b", "dragon_fruit_cuttings", 10)
        farm.end_week()
        farm.start_week()
        r = farm.plant("dragon_fruit", list(range(20)))      # 20 x 16 h = 320 h > 180 h
        self.assertFalse(r["ok"])
        self.assertTrue(farm.plant("dragon_fruit", list(range(10)))["ok"])      # 160 h fits
        self.assertGreaterEqual(farm.hours_left, 0)

    def test_map_and_snapshot(self):
        import json
        from oneacre.ai.agent import render_map
        farm = Farm(DATA, 1)
        farm.start_week()
        farm.order("nursery_b", "tomato_kit", 2)
        farm.hire_build("cold_storage", [7])
        farm.end_week()
        farm.start_week()
        farm.plant("tomatoes", [0, 1])
        text = render_map(farm)
        self.assertIn(" 0 TOM", text)
        self.assertIn("COL~", text)
        self.assertIn("0 tomatoes: growing", text)
        snap = farm.snapshot()
        self.assertEqual(len(snap["plots"]), 40)
        self.assertEqual(snap["plots"][0]["what"], "tomatoes")
        self.assertEqual(snap["plots"][7]["state"], "building")
        json.dumps(snap)                       # the log and the viewer need plain JSON

    def test_animals_bought_for_plots_settle_on_arrival(self):
        farm = Farm(DATA, 1)
        farm.start_week()
        self.assertFalse(farm.order("livestock_dealer", "goat_herd", 1)["ok"])          # no plots given
        self.assertFalse(farm.order("livestock_dealer", "goat_herd", 1, [5])["ok"])     # goats need 2 plots
        self.assertTrue(farm.order("livestock_dealer", "goat_herd", 1, [5, 6])["ok"])
        self.assertEqual(farm.plot_info(farm.plots[5])["state"], "awaiting animals")
        self.assertFalse(farm.plant("tomatoes", [5])["ok"])                              # held for the goats
        farm.end_week()
        farm.start_week()
        self.assertEqual(farm.plots[5]["content"]["kind"], "animal")
        self.assertEqual(farm.plots[6]["content"]["kind"], "space")

    def test_manure_improves_only_the_animals_own_plot(self):
        farm = Farm(DATA, 1)
        farm.start_week()
        farm.order("livestock_dealer", "chicken_flock", 1, [9])
        farm.order("livestock_dealer", "layer_feed", 20)
        before_own, before_next = farm.plots[9]["soil"], farm.plots[10]["soil"]
        for _ in range(8):
            farm.end_week()
            farm.start_week()
        self.assertGreater(farm.plots[9]["soil"], before_own + 4)
        self.assertLessEqual(farm.plots[10]["soil"], max(before_next, farm.plots[10]["natural_soil"]))


if __name__ == "__main__":
    unittest.main()
