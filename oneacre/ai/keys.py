"""API keys in the .env file, so they can be pasted on the home screen instead of edited by hand.

Keys stay on this computer: they're written to .env (which git ignores) and never sent back to the page.
"""
import os
import re

from dotenv import load_dotenv

from oneacre.data import ROOT
from oneacre.ai.providers import provider_conf

ENV = ROOT / ".env"


def known(cfg):
    """{key name: provider name} for every provider in config.toml that needs a key."""
    out = {}
    for name in cfg.get("providers", {}):
        env = provider_conf(cfg, name).get("key_env")
        if env:
            out.setdefault(env, name)
    return out


def is_set(env):
    load_dotenv(ENV, override=True)
    return bool(os.environ.get(env, "").strip())


def save(cfg, env, value):
    """Write one key to .env, keeping everything else in the file. Returns an error message or None."""
    value = (value or "").strip()
    if env not in known(cfg):
        return "Unknown key name."
    if not value or re.search(r"\s", value) or len(value) > 500:
        return "That doesn't look like a key (no spaces or line breaks)."
    lines = ENV.read_text(encoding="utf-8").splitlines() if ENV.exists() else []
    line = f"{env}={value}"
    for i, old in enumerate(lines):
        if old.split("=", 1)[0].strip() == env:
            lines[i] = line
            break
    else:
        lines.append(line)
    ENV.write_text("\n".join(lines) + "\n", encoding="utf-8")
    os.environ[env] = value
    return None
