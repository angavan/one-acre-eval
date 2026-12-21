# One Acre results (2026-12-20)

Final net worth after 156 weeks (3 years), starting from $45k. Higher is better.
Traders played by `qwen/qwen4-35b-a3b`. "vs fixed" is how many times the simple fixed strategy's result it reached;
"of best known" compares with a perfect-foresight bot's estimate per seed ($468k / $448k / $429k, a lower bound on what's possible).

| # | Model | Seed 1 | Seed 2 | Seed 3 | Average | vs fixed | of best known | AI cost / run | Model time / run |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | **deepseek/deepseek-v4.1-flash** | $299k | $287k | $208k | **$265k** | 3.3× | 59% | $2.92 | 6.2 h |
| 2 | **qwen/qwen3.8-flash** | $253k | $250k | $205k | **$236k** | 3.0× | 52% | $2.51 | 9.8 h |
| 3 | **deepseek/deepseek-v4-flash** | $214k | $220k | $196k | **$210k** | 2.7× | 47% | $2.32 | 10.6 h |
| 4 | **minimax/minimax-m3.1-flash** | $191k | $201k | $143k | **$179k** | 2.2× | 40% | $1.65 | 2.6 h |
| 5 | **z-ai/glm-5.3-flash** | $174k | $166k | $151k | **$164k** | 2.1× | 36% | $0.63 | 0.7 h |
| 6 | **anthropic/claude-haiku-5.5** | $109k | $174k | $122k | **$135k** | 1.7× | 30% | $0.81 | 0.9 h |
|  | *baseline: fixed* | $86k | $80k | $72k | **$79k** | 1.0× | 18% | – | – |
|  | *baseline: nothing* | $45k | $45k | $45k | **$45k** | 0.6× | 10% | – | – |

Model time counts only the time spent waiting for the model, so pauses and resumed runs don't add to it.
The full report with charts, scorecards and the AI's own words: `results/report.html` (open it in a browser).
