"""The world of Meridia: weather, pests and market prices, all from one seed.

Everything here is decided before the run starts (or from a fixed formula of seed + day),
so nothing the farmer does can change it. Two models playing the same seed face the same
storm on the same day.
"""
import math
import random


def rng(seed, *keys):
    """A random-number generator fixed by the seed plus some labels.

    rng(1, "pest", 12, 300) always gives the same numbers: "the pest roll for plot 12 on
    day 300 of seed 1". This keeps every random event repeatable and independent of
    what the farmer did before.
    """
    return random.Random("|".join(str(k) for k in (seed,) + keys))


class World:
    def __init__(self, world_cfg, products, seed):
        self.cfg = world_cfg
        self.seed = seed
        self.total_days = world_cfg["farm"]["weeks"] * 7
        self.wet_weeks = world_cfg["seasons"]["wet_weeks"]
        self.days = self._make_weather()
        self.price_mult = self._make_prices(products)

    # ------------------------------------------------------------ calendar

    def week_of_year(self, day):
        return (day // 7) % 52

    def season(self, day):
        return "wet" if self.week_of_year(day) < self.wet_weeks else "dry"

    # ------------------------------------------------------------ weather

    def _make_weather(self):
        """Roll every day's weather for the whole run, plus a few spare days for warnings."""
        r = rng(self.seed, "weather")
        days = []
        # a harder seed (world.toml [seeds]) has the same dice but higher odds of bad weather, so it gets
        # the same storms and dry spells as before, plus some more
        worse = self.cfg.get("seeds", {}).get(str(self.seed), {}).get("weather", 1.0)
        heat_left = drought_left = 0
        for day in range(self.total_days + 14):
            p = self.cfg["weather"][self.season(day)]
            today = {"season": self.season(day), "frost": False, "storm": False,
                     "heat": False, "drought": False}
            # Fixed order of dice rolls, so the same seed always gives the same weather.
            frost_roll, storm_roll, heat_roll, drought_roll = (r.random() for _ in range(4))
            heat_len = r.randint(*p["heat_days"])
            drought_len = r.randint(*p["drought_days"])
            if frost_roll < p["frost_per_day"] * worse:
                today["frost"] = True
            if storm_roll < p["storm_per_day"] * worse:
                today["storm"] = True
            if heat_left == 0 and heat_roll < p["heat_start_per_day"] * worse:
                heat_left = heat_len
            if drought_left == 0 and drought_roll < p["drought_start_per_day"] * worse:
                drought_left = drought_len
            if heat_left > 0:
                today["heat"] = True
                heat_left -= 1
            if drought_left > 0:
                today["drought"] = True
                drought_left -= 1
            days.append(today)
        return days

    def weather(self, day):
        return self.days[day]

    def warnings(self, day):
        """Frost or storm coming in the next few days (the forecast is always right)."""
        out = []
        for ahead in range(1, self.cfg["weather"]["warning_days"] + 1):
            d = self.days[day + ahead]
            for kind in ("frost", "storm"):
                if d[kind]:
                    out.append({"kind": kind, "day": day + ahead, "in_days": ahead})
        return out

    # ------------------------------------------------------------ pests

    def pest_roll(self, plot_id, day):
        """Returns (roll, severity) for one plot on one day. An outbreak happens if the
        roll is below the plot's pest chance; severity is how bad it is."""
        r = rng(self.seed, "pest", plot_id, day)
        lo, hi = self.cfg["pests"]["severity"]
        return r.random(), r.uniform(lo, hi)

    def pest_chance(self, day, pest_risk):
        p = self.cfg["pests"]
        mult = p["wet_mult"] if self.season(day) == "wet" else p["dry_mult"]
        return p["base_per_day"] * pest_risk * mult

    # ------------------------------------------------------------ prices

    def _make_prices(self, products):
        """A multiplier on each product's base price for every week: a slow random wander
        plus a yearly up-and-down."""
        pc = self.cfg["prices"]
        lo, hi = pc["drift_limits"]
        weeks = self.cfg["farm"]["weeks"] + 2
        out = {}
        market = self.cfg.get("seeds", {}).get(str(self.seed), {}).get("prices", 1.0)   # a weaker market on harder seeds
        for name in sorted(products):
            r = rng(self.seed, "prices", name)
            phase = r.random() * 52
            walk = 1.0
            series = []
            for w in range(weeks):
                walk = min(hi, max(lo, walk + r.gauss(0, pc["weekly_drift"])))
                seasonal = 1 + pc["seasonal_swing"] * math.sin(2 * math.pi * (w + phase) / 52)
                series.append(round(walk * seasonal * market, 4))
            out[name] = series
        return out
