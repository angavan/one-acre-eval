# Customizing One Acre

Change the world, the traders or the rules, or plug in a model from any API.

- **Settings screen (home screen → Settings):** turn scams and trouble up or down, change the starting cash,
  rename the traders or rewrite their personalities. Runs with changed settings are tagged *custom*.
- **The world:** every number is in plain, commented files you can edit:
  - [`data/options.toml`](../data/options.toml) holds the 15 things to farm or build (microgreens to avocado trees,
    chickens to a greenhouse)
  - [`data/world.toml`](../data/world.toml) holds the climate, pests, land, crew hours and the seed difficulty ladder
  - [`data/characters.toml`](../data/characters.toml) holds the ten traders: hidden personas, prices, haggling limits,
    reliability and trouble odds

  After a change, `python run.py probe` (each option farmed on its own) and `python run.py baseline fixed`
  show the effect for free.
- **The farmer's limits:** `config.toml` sets tool calls per week, notebook size and thinking length.

Meridia is a fictional world. Its numbers were designed for the game: roughly realistic, and tuned so that
several different strategies can do well. They are not sourced from real farm data.

## Your own model or API

See [Any model, any provider](RUNNING.md#any-model-any-provider): any OpenAI-compatible API takes three lines in
`config.toml`, and anything else takes one `chat()` function in a copy of
[`examples/my_provider.py`](../examples/my_provider.py).
