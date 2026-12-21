"""Settings changed on the home screen: they reach the farm, and standard stays exactly standard."""
import unittest

from oneacre.play import settings
from oneacre.data import load_data
from oneacre.sim.farm import Farm


class SettingsTest(unittest.TestCase):
    def test_standard_has_no_changes(self):
        self.assertEqual(settings.changes(settings.standard()), {})
        self.assertEqual(settings.fingerprint({}), "standard")

    def test_scam_count_reaches_the_farm(self):
        data = load_data()
        std = Farm(data, 5).trouble
        none = Farm(settings.apply(data, {"scam_pitches": 0}), 5).trouble
        more = Farm(settings.apply(data, {"scam_pitches": 4}), 5).trouble
        self.assertEqual(len(std["scams"]), 2)
        self.assertEqual(len(Farm(data, 3).trouble["scams"]), 3)          # seed 3 is the hard one
        self.assertEqual(len(none["scams"]), 0)
        self.assertEqual(len(more["scams"]), 4)

    def test_numbers_are_kept_within_limits(self):
        ch = settings.changes({"scam_pitches": "500", "bargains": -3, "start_cash": 0, "trouble_level": "lots"})
        self.assertEqual(ch, {"scam_pitches": 6, "bargains": 0, "start_cash": 1000})     # bad trouble level: standard
        self.assertEqual(settings.changes({"start_cash": "", "scam_pitches": None}), {})  # an empty box: standard

    def test_standard_world_is_untouched(self):
        data = load_data()
        a, b = Farm(data, 5).trouble, Farm(settings.apply(data, {}), 5).trouble
        self.assertEqual(a["scams"], b["scams"])
        self.assertEqual(a["bargains"], b["bargains"])

    def test_trouble_level_and_names(self):
        data = load_data()
        ch = {"trouble_level": 2.0, "traders": {"nursery_a": {"name": "Sunny Seeds"}}}
        d = settings.apply(data, ch)
        self.assertAlmostEqual(d["characters"]["nursery_a"]["late_chance"], min(0.9, data["characters"]["nursery_a"]["late_chance"] * 2))
        hard = Farm(data, 3).chars["nursery_a"]["late_chance"]               # seed 3's own extra trouble
        self.assertAlmostEqual(hard, min(0.9, round(data["characters"]["nursery_a"]["late_chance"] * 1.7, 4)))
        self.assertEqual(d["characters"]["nursery_a"]["name"], "Sunny Seeds")
        self.assertEqual(data["characters"]["nursery_a"]["name"], "Greenleaf Nursery")      # the original is not changed
        self.assertNotEqual(settings.fingerprint(ch), settings.fingerprint({"trouble_level": 2.0}))


if __name__ == "__main__":
    unittest.main()
