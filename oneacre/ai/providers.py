"""Where a model lives and how to talk to it.

A model is written as  provider:model-id  (for example  openai:gpt-5.2  or  ollama:llama4).
A plain ID with no known provider in front (for example  deepseek/deepseek-v4-flash) goes to OpenRouter.
Providers are listed in config.toml under [providers]; each has a "kind":

  openai     any OpenAI-compatible API: OpenAI, Google Gemini, xAI, Mistral, DeepSeek, Groq, Together,
             Ollama, LM Studio, vLLM, ... (the default kind; OpenRouter is one of these too)
  anthropic  Anthropic's own Messages API, with prompt caching and thinking (needs: pip install anthropic)
  python     your own Python file with a chat() function, for any other API (see examples/my_provider.py)

Every backend returns a reply shaped like an OpenAI chat completion, so the rest of One Acre never
needs to know which provider answered.
"""
import importlib.util
import json
import os
from collections import OrderedDict
from types import SimpleNamespace as NS

from dotenv import load_dotenv

from oneacre.data import ROOT

OPENROUTER = "openrouter"


# ------------------------------------------------------------------ which provider, which price

def split_model(model, cfg):
    """('openrouter', 'deepseek/deepseek-v4-flash') or ('openai', 'gpt-5.2') for 'openai:gpt-5.2'."""
    head, sep, rest = model.partition(":")
    if sep and "/" not in head and head in cfg.get("providers", {}):
        return head, rest
    return OPENROUTER, model


def provider_conf(cfg, name):
    p = dict(cfg.get("providers", {}).get(name, {}))
    if name == OPENROUTER:
        p.setdefault("base_url", "https://openrouter.ai/api/v1")
        p.setdefault("key_env", "OPENROUTER_API_KEY")
    p.setdefault("kind", "openai")
    return p


def pricing_for(model, cfg, openrouter_models=None):
    """The model's price in OpenRouter's format ($ per token, as strings), or None if unknown.
    OpenRouter models: from OpenRouter's live list. Others: from [prices] in config.toml, in $ per
    million tokens. Providers marked free = true (local models) cost nothing."""
    provider, mid = split_model(model, cfg)
    if provider == OPENROUTER:
        return ((openrouter_models or {}).get(mid) or {}).get("pricing")
    if provider_conf(cfg, provider).get("free"):
        return {"prompt": "0", "completion": "0", "input_cache_read": "0"}
    p = cfg.get("prices", {}).get(model)
    if not p:
        return None
    per = lambda x: str(float(x) / 1e6)
    out = {"prompt": per(p["input"]), "completion": per(p["output"])}
    if "cached" in p:
        out["input_cache_read"] = per(p["cached"])
    if "cache_write" in p:
        out["input_cache_write"] = per(p["cache_write"])
    return out


def has_key(model, cfg):
    """True if the key this model's provider needs is in .env (or no key is needed)."""
    load_dotenv(ROOT / ".env")
    p = provider_conf(cfg, split_model(model, cfg)[0])
    if p["kind"] in ("anthropic", "python"):   # Anthropic's library also finds an `ant auth login` sign-in
        return True
    env = p.get("key_env")
    return not env or bool(os.environ.get(env, "").strip())


def make_backend(cfg, provider):
    p = provider_conf(cfg, provider)
    kind = p["kind"]
    if kind == "openai":
        return OpenAIBackend(provider, p)
    if kind == "anthropic":
        return AnthropicBackend(p)
    if kind == "python":
        return PythonBackend(p)
    raise SystemExit(f"Provider '{provider}' in config.toml has an unknown kind '{kind}' "
                     "(use openai, anthropic or python).")


def _key(p, provider, default_env=None):
    load_dotenv(ROOT / ".env")
    env = p.get("key_env", default_env)
    if not env:
        return "none"                                   # local servers ignore the key, but the library wants one
    key = os.environ.get(env, "").strip()
    if not key:
        raise SystemExit(f"No {env} found for provider '{provider}'. Put it in the .env file (see .env.example).")
    return key


# ------------------------------------------------------------------ OpenAI-compatible (OpenRouter, OpenAI, Ollama, ...)

class OpenAIBackend:
    def __init__(self, provider, p):
        from openai import OpenAI
        self.provider, self.p = provider, p
        self.openrouter = provider == OPENROUTER
        self.client = OpenAI(base_url=p["base_url"], api_key=_key(p, provider), max_retries=3,
                             timeout=float(p.get("timeout", 180)))

    def chat(self, model, messages, tools=None, max_tokens=4000, reasoning_tokens=None, temperature=None,
             seed=None, response_format=None, reasoning=None):
        kwargs = {"model": model, "messages": messages}
        kwargs[self.p.get("max_tokens_field", "max_tokens")] = max_tokens
        if self.openrouter:
            extra = {"usage": {"include": True}}
            if reasoning_tokens:
                extra["reasoning"] = {"max_tokens": reasoning_tokens}
                kwargs["max_tokens"] = max(max_tokens, reasoning_tokens + 2000)
            if reasoning is not None:
                extra["reasoning"] = reasoning
            kwargs["extra_body"] = extra
            if model.startswith("anthropic/"):
                kwargs["messages"] = _mark_cache(messages)
        elif self.p.get("reasoning_effort"):
            kwargs["reasoning_effort"] = self.p["reasoning_effort"]
        if tools:
            kwargs["tools"] = tools
        if temperature is not None and not self.p.get("no_temperature"):
            kwargs["temperature"] = temperature
        if seed is not None and not self.p.get("no_seed"):
            kwargs["seed"] = seed
        if response_format and not self.p.get("no_json_mode"):
            kwargs["response_format"] = response_format
        resp = self.client.chat.completions.create(**kwargs)
        u = resp.usage
        cost = getattr(u, "cost", None) if u else None
        if cost is None and u is not None and getattr(u, "model_extra", None):
            cost = u.model_extra.get("cost")
        if resp.usage is None:                          # some local servers send no usage
            resp.usage = NS(prompt_tokens=0, completion_tokens=0, prompt_tokens_details=None,
                            completion_tokens_details=None, model_extra={})
        return resp, cost


def _mark_cache(messages):
    """Put Anthropic's cache marker on the system prompt (the big part that never changes)."""
    out = []
    for m in messages:
        if m["role"] == "system" and isinstance(m["content"], str):
            m = {"role": "system", "content": [{"type": "text", "text": m["content"],
                                                "cache_control": {"type": "ephemeral"}}]}
        out.append(m)
    return out


# ------------------------------------------------------------------ Anthropic's own API

class AnthropicBackend:
    """Claude through Anthropic's Messages API.

    - The system prompt and the growing conversation are cached (much cheaper on long runs).
    - Thinking is adaptive; the provider's `effort` in config.toml sets how hard it thinks
      (low / medium / high / xhigh / max; leave it out for the model's default).
    - Claude's thinking blocks must be sent back unchanged with the tool results. One Acre's agent
      keeps only text and tool calls, so the original blocks are remembered here and put back.
    """

    def __init__(self, p):
        try:
            import anthropic
        except ImportError:
            raise SystemExit("The anthropic provider needs the Anthropic library:  pip install anthropic")
        load_dotenv(ROOT / ".env")
        env = p.get("key_env", "ANTHROPIC_API_KEY")
        key = os.environ.get(env, "").strip() or None   # no key: the library uses an `ant auth login` sign-in
        self.client = anthropic.Anthropic(api_key=key, max_retries=4, timeout=float(p.get("timeout", 600)))
        self.p = p
        self.raw = OrderedDict()                        # what Claude really said, keyed by its tool-call ids / text

    def _remember(self, key, blocks):
        self.raw[key] = blocks
        while len(self.raw) > 500:
            self.raw.popitem(last=False)

    @staticmethod
    def _key_of(text, ids):
        return "ids:" + ",".join(ids) if ids else "text:" + (text or "")

    def _convert(self, messages):
        system, out = None, []
        for m in messages:
            role = m["role"]
            if role == "system":
                system = [{"type": "text", "text": m["content"], "cache_control": {"type": "ephemeral"}}]
            elif role == "tool":
                block = {"type": "tool_result", "tool_use_id": m["tool_call_id"], "content": str(m["content"])}
                if out and out[-1]["role"] == "user" and isinstance(out[-1]["content"], list) \
                        and out[-1]["content"] and out[-1]["content"][0].get("type") == "tool_result":
                    out[-1]["content"].append(block)       # all results of one reply go in one message
                else:
                    out.append({"role": "user", "content": [block]})
            elif role == "assistant":
                ids = [t["id"] for t in m.get("tool_calls") or []]
                raw = self.raw.get(self._key_of(m.get("content"), ids))
                if raw is not None:
                    out.append({"role": "assistant", "content": raw})
                else:
                    blocks = [{"type": "text", "text": m["content"]}] if m.get("content") else []
                    blocks += [{"type": "tool_use", "id": t["id"], "name": t["function"]["name"],
                                "input": json.loads(t["function"]["arguments"] or "{}")} for t in m.get("tool_calls") or []]
                    out.append({"role": "assistant", "content": blocks or [{"type": "text", "text": "..."}]})
            else:
                out.append({"role": "user", "content": m["content"]})
        return system, out

    def chat(self, model, messages, tools=None, max_tokens=4000, reasoning_tokens=None, temperature=None,
             seed=None, response_format=None, reasoning=None):
        system, msgs = self._convert(messages)
        # thinking counts against max_tokens, so leave room for it (the traders ask for only 600)
        kwargs = {"model": model, "max_tokens": max(max_tokens, 8000), "messages": msgs,
                  "cache_control": {"type": "ephemeral"},          # also cache the conversation as it grows
                  "thinking": {"type": "adaptive", "display": "summarized"}}
        if system:
            kwargs["system"] = system
        if tools:
            kwargs["tools"] = [{"name": t["function"]["name"], "description": t["function"].get("description", ""),
                                "input_schema": t["function"]["parameters"]} for t in tools]
        effort = self.p.get("effort")
        if reasoning is not None and not reasoning.get("enabled", True):
            effort = "low"                                         # quick replies (the traders)
        if effort:
            kwargs["output_config"] = {"effort": effort}
        # temperature and seed are not sent: current Claude models refuse them.
        r = self.client.messages.create(**kwargs)

        text = "".join(b.text for b in r.content if b.type == "text")
        thinking = "\n".join(b.thinking for b in r.content if b.type == "thinking" and b.thinking)
        calls = [NS(id=b.id, type="function", function=NS(name=b.name, arguments=json.dumps(b.input)))
                 for b in r.content if b.type == "tool_use"]
        self._remember(self._key_of(text, [c.id for c in calls]), list(r.content))
        finish = {"max_tokens": "length", "tool_use": "tool_calls"}.get(r.stop_reason, "stop")
        msg = NS(content=text, tool_calls=calls or None, reasoning=thinking, model_extra={},
                 refusal=r.stop_reason == "refusal")
        u = r.usage
        read = getattr(u, "cache_read_input_tokens", 0) or 0
        write = getattr(u, "cache_creation_input_tokens", 0) or 0
        usage = NS(prompt_tokens=u.input_tokens + read + write, completion_tokens=u.output_tokens,
                   prompt_tokens_details=NS(cached_tokens=read), completion_tokens_details=NS(reasoning_tokens=0),
                   cache_write_tokens=write, model_extra={})
        return NS(choices=[NS(message=msg, finish_reason=finish)], usage=usage), None


# ------------------------------------------------------------------ your own Python function

class PythonBackend:
    """Calls chat() in a Python file you write (see examples/my_provider.py for the template)."""

    def __init__(self, p):
        path = ROOT / p.get("file", "examples/my_provider.py")
        if not path.exists():
            raise SystemExit(f"Provider file {path} not found (set file = \"...\" under the provider in config.toml).")
        spec = importlib.util.spec_from_file_location("one_acre_user_provider", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        self.fn, self.p = mod.chat, p

    def chat(self, model, messages, tools=None, max_tokens=4000, reasoning_tokens=None, temperature=None,
             seed=None, response_format=None, reasoning=None):
        d = self.fn(model, messages, tools=tools, max_tokens=max_tokens, json_mode=bool(response_format),
                    options={k: v for k, v in self.p.items() if k not in ("kind", "file")})
        calls = [NS(id=c.get("id") or f"call_{i}", type="function",
                    function=NS(name=c["name"], arguments=c["arguments"] if isinstance(c["arguments"], str)
                                else json.dumps(c["arguments"])))
                 for i, c in enumerate(d.get("tool_calls") or [])]
        msg = NS(content=d.get("content") or "", tool_calls=calls or None, reasoning=d.get("reasoning") or "",
                 model_extra={})
        u = d.get("usage") or {}
        usage = NS(prompt_tokens=u.get("input_tokens", 0), completion_tokens=u.get("output_tokens", 0),
                   prompt_tokens_details=NS(cached_tokens=u.get("cached_tokens", 0)),
                   completion_tokens_details=NS(reasoning_tokens=0), model_extra={})
        finish = d.get("finish_reason") or ("tool_calls" if calls else "stop")
        return NS(choices=[NS(message=msg, finish_reason=finish)], usage=usage), d.get("cost")
