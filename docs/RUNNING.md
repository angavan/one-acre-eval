# Running models

How to run One Acre on any model, what it costs, and how to compare fairly. To get set up first, see the
[Quick start](../README.md#quick-start).

## A full run

```
python run.py agent --model deepseek/deepseek-v4-flash --seeds 1,2,3
```

This plays the three standard seeds side by side and compares the results with the fixed strategy when they
finish. A full run takes from about 1 to 10 hours, depending on the model. Every run saves itself each week:
if your computer shuts down, `python run.py resume` carries on from the last saved week.

## Any model, any provider

Write the model as `provider:model-id`. A plain ID goes to OpenRouter.

| Where the model lives | Example `--model` | Key in `.env` |
|---|---|---|
| OpenRouter (default) | `deepseek/deepseek-v4-flash` | `OPENROUTER_API_KEY` |
| Anthropic (direct: prompt caching and thinking) | `anthropic:claude-opus-5-5` | `ANTHROPIC_API_KEY`, or sign in with `ant auth login` |
| OpenAI | `openai:<model>` | `OPENAI_API_KEY` |
| Google Gemini | `google:<model>` | `GEMINI_API_KEY` |
| xAI, Mistral, DeepSeek | `xai:<model>`, `mistral:<model>`, `deepseek:<model>` | `XAI_API_KEY`, ... |
| Your own computer | `ollama:<model>`, `lmstudio:<model>`, `vllm:<model>` | none (free) |
| Anything else | `custom:<model>` | your choice |

- **Adding a provider.** Any provider with an OpenAI-compatible API (most of them) takes three lines in
  [`config.toml`](../config.toml) under `[providers]`: a name, its `base_url` and the name of its key.
- **Any other API.** Copy [`examples/my_provider.py`](../examples/my_provider.py) and fill in one `chat()`
  function. The example inside talks to Ollama's native API.
- **Prices.** OpenRouter models are priced live. For other providers, add the model's price under `[prices]`
  in `config.toml`, so the spending limit can protect you. Local models are free. A model with no known price
  is refused rather than run unprotected.

## Cost and the spending limit

Every run has a hard **spending limit**, $3 by default. A run that reaches it stops cleanly. Strong models
need much more than $3, and One Acre tells you how much:

- **Before a run starts**, One Acre estimates its cost from the model's price. If your limit is too low for the
  run to finish, it refuses before spending anything and tells you what to use:
  ```
  The spending limit ($3.00) is too low for anthropic/claude-opus-5.5: a 156-week run usually costs
  about $55.65 and can reach $119.25. ... Run it again with  --budget 120
  ```
- **On the home screen**, the limit is filled in for each model and the expected cost is shown before you
  press Start.
- **To change the limit,** use `--budget 50` on the command line, `budget_usd` in `config.toml`, or the field on
  the home screen. A run that hit its limit can continue with more: `python run.py resume runs/<folder> --budget 10`.
- **Expensive models,** those above $1 per million input tokens, also need `--allow-expensive`, so nobody starts
  one by accident.

Rough cost of one 3-year run (December 2026 prices):

| Model | Typical | Heavy |
|---|---:|---:|
| Cheap "flash" models (DeepSeek, Qwen, GLM, MiniMax, Haiku) | $0.60–3 | ~$4 |
| Gemini 3.8 Flash | ~$12 | ~$27 |
| Mistral Large 4 | ~$8 | ~$16 |
| Claude Opus 5.5 | ~$56 | ~$120 |

Most of a run is the same long prompt sent again and again, so providers with prompt caching cost far less.

## Comparing fairly

One Acre only compares runs played under the same rules. To compare with the published results, keep:

- the **standard seeds 1, 2 and 3**
- the **traders' model** in `config.toml` (`qwen/qwen4-35b-a3b`), since it plays all ten traders
- the **standard settings** (runs with changed settings are tagged *custom* and compared only with each other)
- all **156 weeks**

Three seeds is a small sample, and a single run includes luck, so read close scores with care. After adding
runs, `python run.py results` rebuilds the table and the report in `results/`.

## Watching a run

- **Story:** a month-by-month pixel-art time-lapse of the farm, with chapter cards for the big moments and
  quotes from the farmer's notebook.
- **Explore:** week by week, plot by plot.
- **Live:** follow a run while it plays, or all its seeds at once.

The repository holds every published run's results, but not their full logs (57 MB zipped), which the viewer
and reports are built from. Get them with:

```
python run.py download-logs
```

## All commands

| What | Command |
|---|---|
| Home screen | `python run.py home` |
| AI run on the standard seeds | `python run.py agent --model <model> --seeds 1,2,3` |
| Short test (8 weeks, free scripted traders) | `python run.py agent --model <model> --weeks 8 --standin` |
| AI run with your Settings-screen changes | `python run.py agent --model <model> --seeds 1,2,3 --custom` |
| Continue stopped runs (optionally with a new limit) | `python run.py resume [runs/<folder>] [--budget 10]` |
| Baselines | `python run.py baseline fixed` / `python run.py baseline nothing` |
| Compare runs | `python run.py compare runs/<a> runs/<b> ...` |
| Rebuild the results table and report | `python run.py results` |
| Scorecard of a run | `python run.py scorecard [runs/<folder>]` |
| Story viewer as a file | `python run.py view [runs/<folder>]` |
| Get the full logs of the published runs | `python run.py download-logs` |
| Design check: each option on its own | `python run.py probe` |
| Simulator tests | `python -m unittest discover tests` |

Add `--seed 5` to play another seed, or `--weeks 20` for a shorter run.
