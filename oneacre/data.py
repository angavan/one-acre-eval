"""Loads the data files in data/ and the settings in config.toml."""
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _read(path):
    with open(path, "rb") as fh:
        return tomllib.load(fh)


def load_data():
    opts = _read(ROOT / "data" / "options.toml")
    products = opts.pop("products")
    supplies = opts.pop("supplies")
    return {"options": opts, "products": products, "supplies": supplies,
            "world": _read(ROOT / "data" / "world.toml"),
            "characters": _read(ROOT / "data" / "characters.toml")}


def start_net_worth(data=None):
    """What every run starts with under the rules in data/world.toml: the starting cash plus the land."""
    f = (data or load_data())["world"]["farm"]
    return f["start_cash"] + f["land_base_value"]


def same_rules(start, data=None):
    """True if a run that started with this net worth was played under today's rules."""
    return abs(start - start_net_worth(data)) <= 1


def load_config():
    return _read(ROOT / "config.toml")
