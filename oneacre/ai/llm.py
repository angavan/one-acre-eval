"""Talking to models, with a running cost tally and a hard spending limit.

Which provider answers is decided in providers.py (OpenRouter by default; see [providers] in config.toml).
- Every OpenRouter call's cost comes from OpenRouter's own figure in the response (usage.cost);
  other providers are priced from [prices] in config.toml.
- Before and after every call the total is checked against the run's budget; if it's
  over, the run stops cleanly (StopRun) and the summary records why.
- Models priced above the "expensive" threshold are refused unless the run was started
  with --allow-expensive.
- For Claude models, the long unchanging system prompt is marked with cache_control so
  Anthropic caches it. DeepSeek, Qwen, GLM and Kimi cache automatically on OpenRouter.
"""
import json
import os
import time
import urllib.request

from oneacre.ai.providers import OPENROUTER, make_backend, pricing_for, split_model
from oneacre.play.runner import StopRun

OPENROUTER_URL = "https://openrouter.ai/api/v1"


def fetch_model_list():
    """OpenRouter's public list of models and prices (no key needed)."""
    with urllib.request.urlopen(OPENROUTER_URL + "/models", timeout=30) as r:
        return {m["id"]: m for m in json.load(r)["data"]}


# How many tokens the farmer uses in a full 156-week run, measured on the 18 published runs
# (6 models x 3 seeds, Dec 2026). "typical" is the middle of the pack, "heavy" the most any model used.
# Most input is the same long prompt again and again, so it is read from the cache (much cheaper).
RUN_TOKENS = {
    "typical": {"input": 20e6, "cached": 17e6, "output": 2.0e6},
    "heavy":   {"input": 50e6, "cached": 45e6, "output": 4.5e6},
}
CHARACTERS_PER_RUN = 0.25        # $ for the traders' model in a full run (about $0.20 measured)


def estimate_cost(pricing, weeks=156, profile="typical", characters=CHARACTERS_PER_RUN):
    """Rough AI cost in $ of one run, from a model's price list (OpenRouter's format). None if no price is known.
    characters: $ for the traders' model over a full run (0 if it runs on your own computer)."""
    if not pricing:
        return None
    t, f = RUN_TOKENS[profile], weeks / 156
    inp, out = float(pricing["prompt"]), float(pricing["completion"])
    cache = float(pricing.get("input_cache_read") or inp)       # no cache price listed: assume no discount
    agent = (t["input"] - t["cached"]) * inp + t["cached"] * cache + t["output"] * out
    return round((agent + characters) * f, 2)


def suggested_budget(pricing, weeks=156, default=3.0, characters=CHARACTERS_PER_RUN):
    """A spending limit that lets even a heavy run finish: the heavy estimate, rounded up to a round number."""
    heavy = estimate_cost(pricing, weeks, "heavy", characters)
    if heavy is None:
        return default
    for step in (1, 5, 10, 50, 100):
        if heavy <= step * 20:
            return max(default, float(-(-heavy // step) * step))
    return float(-(-heavy // 100) * 100)


def budget_problem(models, model, budget, weeks, cfg=None):
    """A message if this spending limit is clearly too low for this model to finish the run, else None.
    models: OpenRouter's price list (for OpenRouter models)."""
    from oneacre.data import load_config
    cfg = cfg or load_config()
    pricing = pricing_for(model, cfg, models)
    chars = characters_cost(cfg)
    typical = estimate_cost(pricing, weeks, characters=chars)
    if typical is None or budget >= typical:
        return None
    return (f"The spending limit (${budget:.2f}) is too low for {model}: a {weeks}-week run usually costs about "
            f"${typical:.2f} and can reach ${estimate_cost(pricing, weeks, 'heavy', chars):.2f}. It would stop early and "
            f"the result wouldn't count.\nRun it again with  --budget {suggested_budget(pricing, weeks, 0.05, chars):g}  "
            f"(or change budget_usd in config.toml).")


def characters_cost(cfg):
    """$ the traders' model costs over a full run: nothing if it runs on your own computer."""
    from oneacre.ai.providers import provider_conf
    provider, _ = split_model(cfg["models"]["characters"], cfg)
    return 0.0 if provider_conf(cfg, provider).get("free") else CHARACTERS_PER_RUN


class LLM:
    def __init__(self, cfg, log, budget, allow_expensive=False):
        self.cfg = cfg
        self.log = log
        self.budget = budget
        self.allow_expensive = allow_expensive
        self.expensive_at = cfg["limits"]["expensive_input_price_per_m"]
        self._models = None
        self._backends = {}       # provider -> its connection, made on first use
        self.spent = {}          # role -> dollars
        self.calls = {}          # role -> number of calls

    def __getstate__(self):      # connections can't be saved in a checkpoint; they are remade on resume
        return {k: v for k, v in self.__dict__.items() if k != "_backends"}

    @property
    def models(self):
        """OpenRouter's price list, fetched once (only when an OpenRouter model is used)."""
        if self._models is None:
            self._models = fetch_model_list()
        return self._models

    @property
    def total(self):
        return sum(self.spent.values())

    def pricing(self, model):
        provider, _ = split_model(model, self.cfg)
        return pricing_for(model, self.cfg, self.models if provider == OPENROUTER else None)

    def check_model(self, model):
        """Refuse unknown models, models with no price (so no spending limit), and expensive ones unless allowed."""
        provider, mid = split_model(model, self.cfg)
        if provider == OPENROUTER and mid not in self.models:
            raise SystemExit(f"'{model}' isn't on OpenRouter's model list. Check the ID in config.toml "
                             "(or write provider:model for another provider, see [providers] in config.toml).")
        p = self.pricing(model)
        if p is None:
            raise SystemExit(f"No price known for '{model}', so the spending limit can't protect you. Add a line "
                             f"under [prices] in config.toml, e.g.\n  \"{model}\" = {{ input = 1.25, output = 10, cached = 0.125 }}"
                             "   # $ per million tokens\n(or mark the provider free = true if it runs on your computer).")
        per_m = float(p["prompt"]) * 1e6
        if per_m > self.expensive_at and not self.allow_expensive:
            raise SystemExit(f"'{model}' costs ${per_m:.2f} per million input tokens, above the "
                             f"${self.expensive_at:.2f} limit. Add --allow-expensive if you really mean it.")
        return p

    def _backend(self, provider):
        if provider not in self._backends:
            self._backends[provider] = make_backend(self.cfg, provider)
        return self._backends[provider]

    def _price_usage(self, model, usage):
        """Cost of one call from the price list, when the provider doesn't say."""
        p = self.pricing(model)
        if not p:
            return 0.0
        inp, out = float(p["prompt"]), float(p["completion"])
        cache_read = float(p.get("input_cache_read") or inp)
        cache_write = float(p.get("input_cache_write") or inp)
        details = getattr(usage, "prompt_tokens_details", None)
        cached = (getattr(details, "cached_tokens", 0) or 0) if details else 0
        written = getattr(usage, "cache_write_tokens", 0) or 0
        fresh = max(0, usage.prompt_tokens - cached - written)
        return fresh * inp + cached * cache_read + written * cache_write + usage.completion_tokens * out

    def chat(self, role, model, messages, tools=None, max_tokens=4000, reasoning_tokens=None,
             temperature=None, seed=None, response_format=None, reasoning=None):
        if self.total >= self.budget:
            raise StopRun(f"spending limit reached (${self.total:.4f} of ${self.budget:.2f})")
        provider, mid = split_model(model, self.cfg)
        backend = self._backend(provider)

        t0 = time.time()
        # Some providers (e.g. Alibaba for Qwen) sometimes block a reply with a false
        # "inappropriate content" 403. It's random, so try again a few times before giving up.
        for attempt in range(4):
            try:
                resp, cost = backend.chat(mid, messages, tools=tools, max_tokens=max_tokens,
                                          reasoning_tokens=reasoning_tokens, temperature=temperature, seed=seed,
                                          response_format=response_format, reasoning=reasoning)
                break
            except Exception as e:
                if attempt == 3 or "inappropriate" not in str(e):
                    raise
                self.log("llm_retry", role=role, model=model, reason=str(e)[:200])
                time.sleep(5)
        u = resp.usage
        estimated = cost is None
        if estimated:
            cost = self._price_usage(model, u)
        details = getattr(u, "prompt_tokens_details", None)
        cached = getattr(details, "cached_tokens", 0) or 0 if details else 0
        cdetails = getattr(u, "completion_tokens_details", None)
        reasoning_used = getattr(cdetails, "reasoning_tokens", 0) or 0 if cdetails else 0

        self.spent[role] = self.spent.get(role, 0.0) + float(cost)
        self.calls[role] = self.calls.get(role, 0) + 1
        self.log("llm_call", role=role, model=model, prompt_tokens=u.prompt_tokens,
                 cached_tokens=cached, completion_tokens=u.completion_tokens, reasoning_tokens=reasoning_used,
                 cost=round(float(cost), 6), cost_estimated=estimated, seconds=round(time.time() - t0, 2),
                 run_total=round(self.total, 6))
        if getattr(resp.choices[0].message, "refusal", None) is True:
            self.log("llm_refusal", role=role, model=model)
        if self.total > self.budget:
            raise StopRun(f"spending limit exceeded (${self.total:.4f} of ${self.budget:.2f})")
        return resp

    def tally(self):
        parts = " | ".join(f"{r} ${v:.4f} ({self.calls[r]} calls)" for r, v in self.spent.items())
        return f"{parts} | total ${self.total:.4f} of ${self.budget:.2f}"
