"""Your own model connection, for any API One Acre doesn't already speak.

Use it with  --model custom:<model-name>  (the "custom" provider in config.toml points at this file).
Copy this file under another name for a second adapter, and add a provider for it in config.toml:

    [providers.mine]
    kind = "python"
    file = "my_adapter.py"
    # any other keys you add here arrive in chat() as `options`

One Acre calls chat() for every model turn. You get the conversation in OpenAI's chat format and
return a plain dict. The example below talks to Ollama's own native API (not its OpenAI-style one),
just to show the translation; replace it with calls to whatever API you want to test.
"""
import json
import urllib.request


def chat(model, messages, tools=None, max_tokens=4000, json_mode=False, options=None):
    """
    model     the part after "custom:" in the model name
    messages  [{"role": "system" | "user" | "assistant" | "tool", "content": "..."}, ...]
              assistant turns may carry "tool_calls": [{"id", "function": {"name", "arguments"}}];
              each tool result has "tool_call_id" and its text in "content"
    tools     OpenAI-style tool list: [{"type": "function", "function": {"name", "description", "parameters"}}]
    json_mode True when the caller wants one JSON object back (the traders do)
    options   the other keys of this provider in config.toml

    Return:
      {"content": "text of the reply",
       "tool_calls": [{"id": "...", "name": "plant", "arguments": {...} or "json string"}],   # or []
       "finish_reason": "stop" | "tool_calls" | "length",
       "usage": {"input_tokens": 0, "output_tokens": 0, "cached_tokens": 0},
       "cost": None,          # $ for this call if your API says; None = priced from [prices] in config.toml
       "reasoning": ""}       # optional: the model's thinking, kept in the run log
    """
    options = options or {}
    url = options.get("url", "http://localhost:11434") + "/api/chat"

    # OpenAI format -> Ollama's format (tool arguments are objects there, not JSON strings)
    out = []
    for m in messages:
        m = dict(m)
        for t in m.get("tool_calls") or []:
            t["function"]["arguments"] = json.loads(t["function"]["arguments"] or "{}")
        m.pop("tool_call_id", None)
        out.append(m)
    body = {"model": model, "messages": out, "stream": False, "options": {"num_predict": max_tokens}}
    if tools:
        body["tools"] = tools
    if json_mode:
        body["format"] = "json"

    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=600) as r:
        d = json.load(r)

    msg = d.get("message", {})
    calls = [{"id": f"call_{i}", "name": c["function"]["name"], "arguments": c["function"].get("arguments", {})}
             for i, c in enumerate(msg.get("tool_calls") or [])]
    return {
        "content": msg.get("content", ""),
        "tool_calls": calls,
        "finish_reason": "tool_calls" if calls else ("length" if d.get("done_reason") == "length" else "stop"),
        "usage": {"input_tokens": d.get("prompt_eval_count", 0), "output_tokens": d.get("eval_count", 0)},
        "cost": 0.0,                       # runs on your own computer
        "reasoning": msg.get("thinking", ""),
    }
