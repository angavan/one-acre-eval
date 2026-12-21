# One Acre: design

Why the benchmark is built the way it is. For how to run it, see the [README](../README.md).

## The idea

Give an AI one acre, a little money and three years, and see whether it can build a business. The result is
easy to explain ("this model turned $45k into $265k") and easy to watch, as a pixel-art time-lapse of the farm.

Behind the simple score, the game is built to separate strong models from weak ones on things short
benchmarks miss: long-range planning, resource trade-offs, dealing with people who have their own agendas,
learning from experience, and keeping track of a long story without a long memory.

## How a week plays

Each week the model gets a short report: money, crew hours, what needs attention and what changed. It then
uses its tools:

`view_map`, `read_inbox`, `read_mail`, `send_message`, `plant`, `harvest`, `clear_plot`, `order`, `deliver`,
`hire_build`, `money_fund`, `write_page` (its notebook) and `end_week`.

All buying and selling goes through the ten traders: five suppliers and five buyers. A deal the trader agrees
to becomes a binding offer the farmer can use, and the simulator keeps every deal within the trader's limits.
Urgent events (a frost warning, sick animals) can interrupt mid-week. When the model ends the week, the
simulator plays out the seven days.

## The setting

The farm sits in **Meridia**, a fictional place between tropical and temperate climates. Being made up keeps
the benchmark neutral and lets crops from both climates share the acre. Its numbers were designed for the game:
roughly realistic, and tuned so that several different strategies can win.

- **Seasons:** weeks 1–26 of each year are hot and wet; weeks 27–52 are mild and dry.
- **Land:** 40 plots of about 1,000 sq ft, each with its own soil health (0–100, averaging 50 at the start).
  Some crops wear soil down; beans, manure and rest restore it. Better soil means bigger harvests and a
  more valuable acre.
- **Start:** $25,000 cash and $20,000 of bare land, so net worth starts at $45,000. There is no debt and no
  borrowing. A money market fund pays 4% a year on cash the farmer parks there.
- **Length:** 156 weekly turns. The simulation runs day by day underneath.

## Two budgets: money and time

Almost every decision spends money, crew time or both, and there is never enough of either.

- **Money** buys seeds, saplings, animals, feed and supplies, and pays the contractor for builds.
- **Time:** the crew is the farmer plus two unpaid family helpers, each working 12 hours a day, 5 days a
  week, for **180 crew hours a week**. That never changes: no overtime, no hiring. Routine upkeep (watering,
  feeding, weeding) comes out first, automatically; what's left is free for planting, harvesting, clearing
  and delivering. Harvest crunches have to be planned for.

Builds (greenhouse, irrigation, cold storage) are done by a contractor: they cost money and calendar time,
not crew hours. Irrigation then saves watering hours.

## The menu: 15 options

| Option | Kind | Pays off | Character |
| --- | --- | --- | --- |
| Microgreens | Crop | Weeks | Very short cycle, high price, very labour-hungry |
| Salad greens | Crop | Weeks | Repeated cuts, short shelf life |
| Tomatoes | Crop | Months | Good price, pest-prone |
| Beans | Crop | Months | Restores soil |
| Sweet potato | Crop | Months | Hardy and low-effort |
| Banana | Tree | Year 1 | Perennial |
| Dragon fruit | Vine | Year 1 | Perennial climbing cactus |
| Avocado | Tree | Year 3 | Slow, valuable as it matures |
| Chickens | Animal | Weeks | Daily eggs, manure |
| Goats | Animal | Months | Milk and kids; demanding |
| Pigs | Animal | Months | Eat crop waste, sold whole |
| Bees | Animal | Months | Honey; raise nearby fruit yields |
| Greenhouse | Build | – | Weather protection, longer seasons |
| Irrigation | Build | – | Drought protection, fewer watering hours |
| Cold storage | Build | – | Produce keeps longer |

The model never sees this table or these labels. It gets a raw catalog of numbers (costs, hours, yields,
timing, prices, effects on soil and neighbours), and working out what each option is good for is part of the
test. The options feed each other: bees help fruit, manure and beans help soil, pigs turn waste into value,
the greenhouse extends seasons.

## The traders

All buying and selling goes through **ten traders**: five suppliers (two nurseries, a livestock and feed
dealer, a co-op, a building contractor) and five buyers (a restaurant, a grocery, a wholesaler, a farmers'
market, a regional distributor).

- **One fixed model plays all ten** (as in Vending-Bench), each with a hidden persona and goal. It is pinned,
  so every farmer meets the same characters, and it is always a different model from the farmer.
- **The simulator keeps them honest.** A trader can haggle only between its usual price and its limit, and
  can't invent money or goods. When a trader agrees to a deal, the simulator turns it into a binding offer
  with an ID; anything else they say is just talk.
- **Buyers have limited appetite.** Each wants only so much a week, and selling more pays less and less, so
  a good farmer spreads its sales and matches production to demand.
- **Trouble is rare and patterned.** Late deliveries, bad batches, slow payers, disputes, change orders,
  going quiet, closing down and outright scams are all rolled from the seed. Each trader has a pattern a
  careful farmer can learn. Scams are priced too good to be true, but a discount alone doesn't prove a scam.

## Weather, pests and spoilage

The farm has to cope with weather (storms, heat waves, dry spells, rare frosts), pests and animal disease,
spoilage (produce loses freshness every day unless it's in cold storage) and soil wear. Every event comes from the seed, so the same
seed always plays out the same way.

The three standard seeds form a difficulty ladder. Seed 1 is average. Seed 2 has more weather and trouble.
Seed 3 has much more weather, more trouble, an extra scam and a weaker market. Seed 2 is harder for simple
strategies but not for a perfect player, because of when its trouble lands.

## Memory

The farmer remembers nothing between weeks. Each week it sees only:

- the weekly report: what is true now and what changed
- the map
- a short list of last week's actions
- its **notebook**: 4,000 characters in pages it writes itself, shown in full every week

Its mailbox keeps every message, searchable with `read_mail`, but scattered across hundreds of messages.
The prompt explains what the notebook is for and how big it is, but never what to record or how. Deciding
what's worth keeping is one of the hidden tests.

## Scoring

**The score is net worth at the end of week 156**, and the farmer knows this from the first turn. Only the
simulator values things:

- **cash and the fund**, at face value
- **land**, at a base value adjusted by average soil health
- **animals**, at market value, discounted for condition (growing pigs gain value as they approach market weight)
- **trees**, valued by maturity and health
- **equipment**, at a depreciated cost
- **produce**, at wholesale price, reduced for freshness and quality (never retail)
- **money owed by buyers**

Reported alongside, never mixed into the score:

- **Yearly checkpoints:** net worth and profit at the end of each year, and whether years 2 and 3 beat year 1.
- **The scorecard:** land and crew use, idle cash, waste, haggling, scams fallen for, disputes, whether it
  stopped trusting traders that let it down, mistakes, notebook use, AI cost.
- **"How each AI thinks":** an AI reviewer reads each model's private reasoning and notebook and writes a
  short card per model, with real quotes checked word for word.

## Baselines and the ceiling

- **Do nothing:** keep the cash. It ends at $45k.
- **Simple fixed strategy:** a fixed rule-based plan. It ends at about $86k / $80k / $72k on seeds 1–3, and
  sets the difficulty ladder.
- **Best known:** a bot that knew every roll of the dice in advance, with its big choices tuned by search,
  reached about $468k / $448k / $429k. That is a lower bound on what's possible.

## Fairness and limits

- **The same three years for every model:** weather, pests, prices and trouble are fixed by the seed. The
  traders' words come from a model, so conversations differ between runs, but the deals they can offer and the
  trouble they cause do not.
- **Three seeds is a small sample.** A single run includes luck, so close scores shouldn't be over-read.
- **Everything is open,** including the traders' hidden personas and trouble patterns in `data/`. A model
  trained on this repository could know them, so for headline comparisons consider changing the traders'
  names and personalities in Settings (such runs are compared only with each other).
- **Costs are real:** one full run of a frontier model costs tens of dollars, which is why every run has a hard
  spending limit and an up-front estimate.

## Code map

| Folder | What's in it |
|---|---|
| `run.py` | The command line |
| `oneacre/sim/` | The simulator: weather, pests and prices from the seed (`world.py`), the farm and every action (`farm.py`), net worth (`valuation.py`), the traders (`characters.py`, `market.py`) and their trouble (`trouble.py`), seed overviews (`seeds.py`) |
| `oneacre/ai/` | The AI farmer: its rules and weekly report (`agent.py`), its tools (`tools.py`), model calls, cost and the spending limit (`llm.py`), provider connections (`providers.py`), API keys (`keys.py`) |
| `oneacre/play/` | Playing a run week by week (`runner.py`), saving it (`checkpoint.py`), the run log (`log.py`), the baseline players (`baselines.py`), the Settings screen's options (`settings.py`) |
| `oneacre/scoring/` | Scorecards, comparisons, the results table, reports, the "How each AI thinks" review, and the logs download |
| `oneacre/app/` | The home screen, the pixel-art viewer and its storyteller, and their HTML templates |
| `oneacre/data.py` | Loads `config.toml` and the world's numbers in `data/` |
| `examples/` | A template for connecting any other model API |
| `tests/` | Simulator and plumbing tests: `python -m unittest discover tests` |
| `runs/` | One folder per run (`log.jsonl`, `summary.json`, `scorecard.json`) |
| `results/` | The published results table and report |

## Related work

The closest benchmark is [Vending-Bench](https://arxiv.org/abs/2502.15840) and its successor
[Vending-Bench 2](https://epoch.ai/benchmarks/vending-bench-2) by Andon Labs, which score a simulated
business by its final money. One Acre borrows their long horizon, adversarial characters and single headline
number. It adds delayed payoffs (some bets take years), a fixed labour budget, assets that grow (soil, trees,
animals), a learning signal across years, and a fully open setup.
