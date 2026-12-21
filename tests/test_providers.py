"""Checks for the model connections (no network, no keys, no cost)."""
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as NS

from oneacre.ai import providers
from oneacre.data import load_config
from oneacre.ai.llm import LLM, budget_problem, estimate_cost
from oneacre.play.runner import StopRun

CFG = load_config()


class Naming(unittest.TestCase):
    def test_split(self):
        self.assertEqual(providers.split_model("deepseek/deepseek-v4-flash", CFG), ("openrouter", "deepseek/deepseek-v4-flash"))
        self.assertEqual(providers.split_model("openai:gpt-5.2", CFG), ("openai", "gpt-5.2"))
        self.assertEqual(providers.split_model("anthropic:claude-opus-5-5", CFG), ("anthropic", "claude-opus-5-5"))
        # OpenRouter IDs can contain ":" themselves; those stay on OpenRouter
        self.assertEqual(providers.split_model("qwen/qwen3:free", CFG), ("openrouter", "qwen/qwen3:free"))
        self.assertEqual(providers.split_model("nobody:model", CFG), ("openrouter", "nobody:model"))

    def test_prices(self):
        p = providers.pricing_for("anthropic:claude-opus-5-5", CFG)
        self.assertAlmostEqual(float(p["prompt"]) * 1e6, 4.0)
        self.assertAlmostEqual(float(p["input_cache_read"]) * 1e6, 0.2)
        self.assertEqual(providers.pricing_for("ollama:llama4", CFG)["prompt"], "0")
        self.assertIsNone(providers.pricing_for("openai:some-new-model", CFG))
        self.assertEqual(providers.pricing_for("x/y", CFG, {"x/y": {"pricing": {"prompt": "1"}}}), {"prompt": "1"})

    def test_budget_check(self):
        self.assertIsNotNone(budget_problem({}, "anthropic:claude-opus-5-5", 3.0, 156, CFG))
        self.assertIsNone(budget_problem({}, "anthropic:claude-opus-5-5", 150.0, 156, CFG))
        # a local farmer still meets traders played by a paid model (about $0.25 a run)...
        self.assertIsNotNone(budget_problem({}, "ollama:llama4", 0.05, 156, CFG))
        self.assertIsNone(budget_problem({}, "ollama:llama4", 0.30, 156, CFG))
        # ...unless the traders run locally too
        local = {**CFG, "models": {**CFG["models"], "characters": "ollama:qwen4"}}
        self.assertIsNone(budget_problem({}, "ollama:llama4", 0.01, 156, local))
        self.assertGreater(estimate_cost(providers.pricing_for("anthropic:claude-opus-5-5", CFG)), 30)


def _block(**kw):
    return NS(**kw)


class FakeMessages:
    def __init__(self, replies):
        self.replies, self.sent = list(replies), []

    def create(self, **kw):
        self.sent.append(kw)
        return self.replies.pop(0)


class Anthropic(unittest.TestCase):
    def setUp(self):
        self.b = providers.AnthropicBackend.__new__(providers.AnthropicBackend)
        self.b.p, self.b.raw = {"effort": "high"}, providers.OrderedDict()
        thinking = _block(type="thinking", thinking="plan: plant", signature="sig")
        use = _block(type="tool_use", id="tu_1", name="plant", input={"plot": 1})
        r1 = NS(content=[thinking, _block(type="text", text="Planting."), use], stop_reason="tool_use",
                usage=NS(input_tokens=100, cache_read_input_tokens=900, cache_creation_input_tokens=50, output_tokens=40))
        r2 = NS(content=[_block(type="text", text="Done.")], stop_reason="end_turn",
                usage=NS(input_tokens=10, cache_read_input_tokens=0, cache_creation_input_tokens=0, output_tokens=5))
        self.fake = FakeMessages([r1, r2])
        self.b.client = NS(messages=self.fake)

    def test_round_trip(self):
        tools = [{"type": "function", "function": {"name": "plant", "description": "d", "parameters": {"type": "object"}}}]
        msgs = [{"role": "system", "content": "rules"}, {"role": "user", "content": "week 1"}]
        resp, cost = self.b.chat("claude-opus-5-5", msgs, tools=tools, max_tokens=16000)
        m = resp.choices[0].message
        self.assertIsNone(cost)
        self.assertEqual(resp.choices[0].finish_reason, "tool_calls")
        self.assertEqual(m.tool_calls[0].function.name, "plant")
        self.assertEqual(json.loads(m.tool_calls[0].function.arguments), {"plot": 1})
        self.assertEqual(m.reasoning, "plan: plant")
        self.assertEqual(resp.usage.prompt_tokens, 1050)
        self.assertEqual(resp.usage.prompt_tokens_details.cached_tokens, 900)
        first = self.fake.sent[0]
        self.assertEqual(first["system"][0]["cache_control"], {"type": "ephemeral"})
        self.assertEqual(first["tools"][0]["input_schema"], {"type": "object"})
        self.assertEqual(first["output_config"], {"effort": "high"})
        self.assertNotIn("temperature", first)

        # the agent sends back only text + tool calls; the thinking block must come back unchanged
        msgs += [{"role": "assistant", "content": "Planting.",
                  "tool_calls": [{"id": "tu_1", "type": "function", "function": {"name": "plant", "arguments": "{\"plot\": 1}"}}]},
                 {"role": "tool", "tool_call_id": "tu_1", "content": "ok"}]
        self.b.chat("claude-opus-5-5", msgs, tools=tools)
        sent = self.fake.sent[1]["messages"]
        self.assertEqual(sent[1]["content"][0].type, "thinking")
        self.assertEqual(sent[1]["content"][0].signature, "sig")
        self.assertEqual(sent[2], {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "tu_1", "content": "ok"}]})

    def test_tool_results_grouped(self):
        msgs = [{"role": "user", "content": "go"},
                {"role": "assistant", "content": "", "tool_calls": [
                    {"id": "a", "function": {"name": "x", "arguments": "{}"}},
                    {"id": "b", "function": {"name": "y", "arguments": "{}"}}]},
                {"role": "tool", "tool_call_id": "a", "content": "1"},
                {"role": "tool", "tool_call_id": "b", "content": "2"}]
        _, out = self.b._convert(msgs)
        self.assertEqual(len(out), 3)
        self.assertEqual([c["tool_use_id"] for c in out[2]["content"]], ["a", "b"])


class Python(unittest.TestCase):
    def test_adapter_file(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "adapter.py"
            f.write_text("def chat(model, messages, tools=None, max_tokens=0, json_mode=False, options=None):\n"
                         "    return {'content': 'hi ' + model + options['greeting'],\n"
                         "            'tool_calls': [{'name': 'end_week', 'arguments': {}}],\n"
                         "            'usage': {'input_tokens': 1000, 'output_tokens': 100}}\n", encoding="utf-8")
            b = providers.PythonBackend({"file": str(f), "greeting": "!"})
            resp, cost = b.chat("m", [{"role": "user", "content": "x"}])
            self.assertEqual(resp.choices[0].message.content, "hi m!")
            self.assertEqual(resp.choices[0].message.tool_calls[0].function.arguments, "{}")
            self.assertEqual(resp.choices[0].finish_reason, "tool_calls")
            self.assertIsNone(cost)


class Costs(unittest.TestCase):
    def test_priced_from_config_and_limit(self):
        cfg = {**CFG, "prices": {**CFG["prices"], "custom:m": {"input": 1000.0, "output": 1000.0}}}
        log = lambda *a, **k: None
        llm = LLM(cfg, log, budget=1.5)

        class Fake:
            def chat(self, *a, **k):
                u = NS(prompt_tokens=1000, completion_tokens=0, prompt_tokens_details=None, completion_tokens_details=None)
                return NS(choices=[NS(message=NS(content="", tool_calls=None))], usage=u), None
        llm._backends["custom"] = Fake()
        llm.chat("agent", "custom:m", [{"role": "user", "content": "x"}])
        self.assertAlmostEqual(llm.total, 1.0)              # 1000 tokens at $1000 per million
        with self.assertRaises(StopRun):
            llm.chat("agent", "custom:m", [{"role": "user", "content": "x"}])

    def test_unpriced_model_refused(self):
        llm = LLM(CFG, lambda *a, **k: None, budget=3)
        with self.assertRaises(SystemExit):
            llm.check_model("openai:some-new-model")


if __name__ == "__main__":
    unittest.main()
