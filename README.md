# One Acre

**Can an AI run a small farm for three years and grow its value?**

![The farm in year 3, as shown by the viewer](docs/images/farm.jpg)

## What

One Acre is an open benchmark for long-horizon AI agents. The AI plays a farmer with one acre of bare land,
$25,000 and two family helpers, for 156 weekly turns (three years). The score is one number: **the farm's net
worth at the end.** Every model faces exactly the same three years, and you can watch any run as a pixel-art
story.

## Why

Most agent benchmarks are short tasks with a right answer. Running a small business for years tests what they
miss:

- **Long-term planning.** Money and crew hours are both scarce. Quick bets (greens, eggs) compete with slow ones
  (an orchard, a greenhouse).
- **Memory.** Nothing carries over between weeks except a 4,000-character notebook the AI writes itself.
- **Judging people.** Every trade is a conversation with another AI that has its own agenda. Some traders pay
  late, send bad batches or run scams.
- **Learning from experience.** Not every rule is explained. When buyers reject produce with a vague message,
  the AI has to work out why.

No model is close to the top yet. The best so far reached 59% of what a perfect-foresight bot gets.

## How

Each week:

1. The AI gets a short report: money, crew hours, what needs attention, what changed.
2. It acts with tools: plant, harvest, order supplies, deliver, build, park cash in a fund, read and send
   messages.
3. It haggles with ten traders (five suppliers, five buyers), each played by another AI with a secret
   persona and price limits. An agreed deal becomes a binding offer.
4. It updates its notebook, then ends the week. The simulator plays out the days: growth, weather, pests,
   deliveries, payments and trouble, all fixed in advance by the run's seed.

After 156 weeks the simulator values the farm (cash, land, animals, trees, equipment, stock). A **scorecard**
shows how the AI got there: scams fallen for, waste, idle cash, notebook use and cost. More in the
[design doc](docs/DESIGN.md).

## Results

Final net worth after 3 years, starting from $45k. Each model played the three standard seeds (seed 3 is the
hardest). Traders were played by `qwen/qwen4-35b-a3b`.

| # | Model | Seed 1 | Seed 2 | Seed 3 | Average | vs fixed strategy | AI cost / run |
|---|---|---:|---:|---:|---:|---:|---:|
| 1 | DeepSeek V4.1 Flash | $299k | $287k | $208k | **$265k** | 3.3× | $2.92 |
| 2 | Qwen 3.8 Flash | $253k | $250k | $205k | **$236k** | 3.0× | $2.51 |
| 3 | DeepSeek V4 Flash | $214k | $220k | $196k | **$210k** | 2.7× | $2.32 |
| 4 | MiniMax M3.1 Flash | $191k | $201k | $143k | **$179k** | 2.2× | $1.65 |
| 5 | GLM 5.3 Flash | $174k | $166k | $151k | **$164k** | 2.1× | $0.63 |
| 6 | Claude Haiku 5.5 | $109k | $174k | $122k | **$135k** | 1.7× | $0.81 |
| | *Simple fixed strategy* | $86k | $80k | $72k | $79k | 1.0× | – |
| | *Do nothing* | $45k | $45k | $45k | $45k | | – |
| | *Perfect-foresight bot* | $468k | $448k | $429k | $448k | | – |

What stood out:

- The top models built their farms around chickens and quick-selling greens.
- Buyers kept rejecting part of each delivery as "not good or fresh enough". Only Qwen worked out why (old and
  new stock mixed in the barn). DeepSeek V4 called it "weird" for over a hundred weeks.
- Claude Haiku kept ordering the wrong number of bean kits by accident and ended with piles of unsold beans.
- All six are cheap models. No frontier model has been run yet.

The full table is in [`results/RESULTS.md`](results/RESULTS.md). `results/report.html` has charts, every run's
scorecard and a "How each AI thinks" card per model (download it and open it in a browser).
*Known issue:* in these v1 runs, a prepaid scam order showed as arriving "in 999,999,538 days", which hinted
that it was a scam. All models saw the same thing; it's fixed for new runs.

![Comparing the six models on the home screen](docs/images/compare.jpg)

## Quick start

1. **Download** One Acre: the green **Code** button above, then **Download ZIP**. Unzip it anywhere.
2. **Double-click the starter** for your computer:

   | Windows | Mac | Linux |
   |---|---|---|
   | `start-windows.bat` | `start-mac.command` | `sh start-linux.sh` in a terminal |

   The first start sets everything up inside the folder, which takes about a minute. Later starts are instant.
   If Python 3.12+ is missing, the Windows starter offers to install it for you; on Mac and Linux it tells you
   where to get it. (On a Mac, the first time, macOS may say it can't check the file: right-click it, choose
   **Open**, then **Open** again.)
3. **The home screen opens in your browser.** To run a model, go to **New run**, paste your API key when it
   asks (it's saved on your computer only), pick a model and press Start. The published runs used
   [OpenRouter](https://openrouter.ai), which gives you nearly every model with one key.

The home screen has every run and its key numbers, side-by-side comparisons, full reports, a pixel-art story
of any run, live views of runs as they play, and a **New run** panel that shows the expected cost before you
start. Close the starter's window to stop it.

No key yet? Everything except new AI runs works without one: the published results, the comparisons, the
simulator and the baselines.

<details><summary>Prefer the command line?</summary>

You need Python 3.12 or newer (on Windows, `python` may be called `py`).

```
git clone https://github.com/angavan/one-acre-eval.git
cd one-acre-eval
python -m pip install -r requirements.txt
python run.py home
```

Put your keys in `.env` (copy `.env.example`), or paste them on the home screen. The commands in
[docs/RUNNING.md](docs/RUNNING.md) assume this setup. If you used a starter, its Python is in `.venv`
(`.venv\Scripts\python` on Windows, `.venv/bin/python` on Mac and Linux).
</details>

## Learn more

- **[Running models](docs/RUNNING.md):** any provider (OpenRouter, Anthropic, OpenAI, Gemini, local models and
  more), cost and the spending limit, comparing fairly, watching runs, and every command.
- **[Customizing](docs/CUSTOMIZING.md):** change the traders, the trouble, the world's numbers, or plug in any
  model API.
- **[Design](docs/DESIGN.md):** why the game is built this way, how scoring works, and a map of the code.

## License

MIT. See [LICENSE](LICENSE). Made by Andre G ([@angavan](https://github.com/angavan)).
