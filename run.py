"""One Acre: the one command to run everything. See README.md.

  python run.py baseline nothing          the do-nothing baseline
  python run.py baseline fixed            the simple fixed-strategy baseline
  python run.py probe                     design check: farm each option on its own
  python run.py agent --weeks 8           an AI agent plays (model from config.toml)
  python run.py resume                    continue every stopped/crashed run from its last saved week
  (add --seed N to change the seed, --weeks N for a shorter run)
"""
import argparse
from pathlib import Path
import sys

from oneacre.play.baselines import PLAYERS, probe
from oneacre.data import load_config, load_data
from oneacre.play.log import NoLog, RunLog
from oneacre.play.runner import play


def money(x):
    return f"${x:,.0f}"


def print_summary(s):
    print(f"\n== {s['name']} (seed {s['seed']}, {s['weeks_played']} weeks, {s['stop_reason']}) ==")
    if str(s["stop_reason"]).startswith("error"):
        print("!! This run did NOT finish. If it saved its weeks, continue it with:  python run.py resume")
    print(f"Net worth: {money(s['start_net_worth'])} -> {money(s['final_net_worth'])}  (gain {money(s['gain'])})")
    b = s["breakdown"]
    print("  " + ", ".join(f"{k} {money(v)}" for k, v in b.items() if k != "total"))
    for cp in s["checkpoints"]:
        extra = f", vs year 1 {money(cp['profit_vs_year1'])}" if "profit_vs_year1" in cp else ""
        print(f"  Year {cp['year']}: net worth {money(cp['net_worth'])} (change {money(cp['net_worth_change'])}), "
              f"revenue {money(cp['revenue'])}, spending {money(cp['spending'])}, "
              f"operating profit {money(cp['operating_profit'])}{extra}")


def show_scorecard(folder):
    """Write scorecard.json next to the log and print it."""
    from oneacre.scoring import scorecard
    print(scorecard.render(scorecard.write(folder)))


def show_comparison(folders):
    from oneacre.scoring import compare
    rows, avg = compare.compare(folders)
    print("\nCOMPARISON (each seed against the fixed strategy on the same seed)\n")
    print(compare.render(rows, avg))
    print(f"\nSaved: {compare.save(rows, avg).resolve()}")


def check_budget(model, budget, weeks):
    """Stop before anything is spent if the limit is clearly too low for this model to finish."""
    from oneacre.ai.llm import budget_problem, fetch_model_list
    try:
        models = fetch_model_list()
    except OSError:
        return                                   # no price list right now: the limit still protects the run
    problem = budget_problem(models, model, budget, weeks)
    if problem:
        raise SystemExit(problem)


def run_seeds(args):
    """Run one agent on several seeds at the same time (each with its own budget), then compare them."""
    seeds = [int(x) for x in str(args.seeds).replace(" ", "").split(",") if x]
    passed = []
    for flag in ("model", "budget", "weeks"):
        if getattr(args, flag) is not None:
            passed += [f"--{flag}", str(getattr(args, flag))]
    passed += ["--allow-expensive"] * args.allow_expensive + ["--standin"] * args.standin + ["--custom"] * args.custom
    cfg = load_config()
    check_budget(args.model or cfg["models"]["agent"], args.budget if args.budget is not None else cfg["limits"]["budget_usd"],
                 args.weeks or cfg["run"]["weeks"])
    print(f"Running seeds {', '.join(map(str, seeds))} side by side. Each has its own spending limit.")
    side_by_side([(f"Seed {s}", f"s{s}", ["agent", "--seed", str(s)] + passed) for s in seeds])


def resume_many(folders, new_budget=None):
    """Continue several stopped runs at the same time, then compare them."""
    extra = ["--budget", str(new_budget)] if new_budget is not None else []
    print(f"Continuing {len(folders)} runs side by side. " +
          (f"Each gets a new spending limit of ${new_budget:.2f}." if extra else "Each keeps its own spending limit."))
    side_by_side([(f.name, f.name, ["resume", str(f)] + extra) for f in folders])


def _stop_reason(folder):
    import json
    try:
        return str(json.loads((folder / "summary.json").read_text(encoding="utf-8")).get("stop_reason", ""))
    except (OSError, ValueError, TypeError):
        return "error: no summary"


def side_by_side(jobs):
    """Start each job (label, file tag, run.py arguments) as its own program, wait, then compare."""
    import re
    import subprocess
    import time
    Path("runs").mkdir(exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    started = []
    for label, tag, argv in jobs:
        out = Path("runs") / f"seed-output-{stamp}-{tag}.txt"
        f = open(out, "w", encoding="utf-8")
        started.append((label, out, f, subprocess.Popen([sys.executable, "-u", "run.py"] + argv,
                                                       stdout=f, stderr=subprocess.STDOUT)))
        time.sleep(1)                          # different start times, so run folders get different names
    print("Progress of each one is written to runs/seed-output-*.txt\n", flush=True)
    folders, stopped = [], []
    for label, out, f, p in started:
        p.wait()
        f.close()
        text = out.read_text(encoding="utf-8", errors="replace")
        m = re.search(r"^Log: (.+)$", text, re.M)
        nw = re.search(r"^Net worth: .+$", text, re.M)
        cost = re.search(r"^Cost: .+$", text, re.M)
        folder = Path(m.group(1).strip()) if m else None
        reason = _stop_reason(folder)
        if folder and not reason.startswith("error"):
            print(f"{label} finished: {nw.group(0) if nw else 'no result (see ' + str(out) + ')'}")
            folders.append(folder)
        else:                                   # a crash or a cut-off is not a result: leave it out of the comparison
            print(f"{label} DID NOT FINISH: {reason or 'no result (see ' + str(out) + ')'}")
            if folder and (folder / "checkpoint.json").exists():
                print("  It saved its weeks: continue it later with  python run.py resume")
            stopped.append(label)
        if cost:
            print("  " + cost.group(0))
    if stopped:
        print(f"\nLeft out of the comparison (not finished): {', '.join(stopped)}")
    if folders:
        show_comparison(folders)


def resume_run(folder, cfg, new_budget=None):
    """Carry on a stopped or crashed agent run from the last week it saved.
    With new_budget, the spending limit is raised (or lowered) first, so a run that hit its
    limit can play on to the end."""
    import json
    from oneacre.play import checkpoint
    from oneacre.ai.llm import LLM

    folder = Path(folder)
    note = checkpoint.info(folder)
    if note is None:
        raise SystemExit(f"{folder} has no saved week to continue from (runs started before Dec 14, 2026 don't).")
    with open(folder / "log.jsonl", encoding="utf-8") as fh:
        conf = next(e for e in map(json.loads, fh) if e["t"] == "config")
    model, budget, seed, weeks = conf["agent_model"], conf["budget"], conf["seed"], conf["weeks"]
    if new_budget is not None:
        budget = new_budget
    if checkpoint.still_running(folder) and not (folder / "summary.json").exists():
        raise SystemExit(f"{folder.name} wrote to its log in the last 10 minutes, so it still seems to be running.")
    (folder / "summary.json").unlink(missing_ok=True)   # a crashed run's old summary; a new one comes at the end
    log = RunLog(folder=folder, keep_bytes=note["log_bytes"])
    llm = LLM(cfg, log, budget, allow_expensive=conf.get("allow_expensive", False))
    state = checkpoint.load(folder, log, llm)
    if new_budget is not None:
        log("budget_changed", budget=budget, note="spending limit changed on resume")
    agent = state["player"]
    print(f"Agent {model} | seed {seed} | {weeks} weeks | budget ${budget:.2f}")
    print(f"Continuing from the end of week {note['week']} (already spent ${llm.total:.4f})", flush=True)
    _finish_agent(None, seed, agent, weeks, log, llm, model, budget, state)


def _finish_agent(data, seed, agent, weeks, log, llm, model, budget, resume=None):
    """Play the weeks (new or continued), then print and save the results."""
    short = model.split("/")[-1].replace(":", "-")   # ":" isn't allowed in folder names on Windows

    def after_week(farm, nw):
        print(f"Week {farm.week:>3} | cash {money(farm.cash):>9} | net worth {money(nw['total']):>9} | "
              f"{llm.tally()}", flush=True)

    _, s = play(data, seed, agent, weeks, log, f"agent-{short}", on_urgent=agent.on_urgent,
                after_week=after_week, llm=llm, resume=resume,
                extra_summary=lambda: {"agent_model": model, "cost": {k: round(v, 6) for k, v in llm.spent.items()},
                                       "cost_total": round(llm.total, 6), "llm_calls": llm.calls,
                                       "tool_calls": agent.tool_calls_total, "budget": budget})
    log.close()
    print_summary(s)
    print(f"Cost: {llm.tally()}  |  tool calls: {agent.tool_calls_total}")
    show_scorecard(log.dir)
    print(f"Log: {log.dir}")


def run_agent(args, cfg, data, seed, weeks):
    from oneacre.ai.agent import AgentPlayer
    from oneacre.sim.characters import LLMCharacters, StandInCharacters
    from oneacre.ai.llm import LLM

    model = args.model or cfg["models"]["agent"]
    char_model = cfg["models"]["characters"]
    if model == char_model:
        raise SystemExit("The agent and the characters must be different models (see config.toml).")
    budget = args.budget if args.budget is not None else cfg["limits"]["budget_usd"]
    check_budget(model, budget, weeks)
    short = model.split("/")[-1].replace(":", "-")   # ":" isn't allowed in folder names on Windows
    log = RunLog(f"agent-{short}-s{seed}-w{weeks}")
    llm = LLM(cfg, log, budget, args.allow_expensive)
    llm.check_model(model)
    if args.standin:
        characters, char_label = StandInCharacters(data), "scripted stand-ins"
    else:
        llm.check_model(char_model)
        characters, char_label = LLMCharacters(data, llm, char_model, seed, log), char_model
    agent = AgentPlayer(llm, model, characters, cfg, log)
    from oneacre.play.settings import fingerprint
    changes = getattr(args, "changes", {})
    log("config", agent_model=model, character_model=char_label, budget=budget, seed=seed,
        weeks=weeks, limits=cfg["limits"], custom=changes or None, settings_id=fingerprint(changes),
        allow_expensive=args.allow_expensive)
    print(f"Agent {model} | characters {char_label} | seed {seed} | {weeks} weeks | budget ${budget:.2f}")
    _finish_agent(data, seed, agent, weeks, log, llm, model, budget)


def main():
    ap = argparse.ArgumentParser(description="One Acre benchmark")
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("baseline", help="run a non-AI baseline")
    b.add_argument("which", choices=sorted(PLAYERS))
    pr = sub.add_parser("probe", help="design check: farm each option on its own")
    pr.add_argument("--seeds", type=int, default=3, help="how many seeds to average over")
    ag = sub.add_parser("agent", help="an AI agent plays the farm")
    ag.add_argument("--model", default=None, help="OpenRouter model ID (default: config.toml)")
    ag.add_argument("--budget", type=float, default=None, help="hard spending limit in $ for this run")
    ag.add_argument("--allow-expensive", action="store_true", help="allow models above the price threshold")
    ag.add_argument("--standin", action="store_true", help="use free scripted traders instead of the LLM characters")
    ag.add_argument("--seeds", default=None, help="several seeds side by side, e.g. 1,2,3; compared automatically at the end")
    ag.add_argument("--custom", action="store_true", help="use your settings from the home screen (data/custom.json)")
    rs = sub.add_parser("resume", help="continue stopped or crashed runs from their last saved week")
    rs.add_argument("runs", nargs="*", help="folders in runs/ (default: every unfinished run that can be continued)")
    rs.add_argument("--budget", type=float, default=None,
                    help="new spending limit in $ for the whole run (lets runs that hit their limit carry on)")
    cp = sub.add_parser("compare", help="compare runs against the fixed strategy on the same seeds")
    cp.add_argument("runs", nargs="+", help="folders in runs/")
    for p in (b, pr, ag):
        p.add_argument("--seed", type=int, default=None)
        p.add_argument("--weeks", type=int, default=None)
    rp = sub.add_parser("report", help="a visual report comparing models: results, strategies, how they thought")
    rp.add_argument("runs", nargs="*", help="folders in runs/ (default: every finished 156-week run)")
    sc = sub.add_parser("scorecard", help="what a run's farmer did, beyond net worth (default: the newest run)")
    sc.add_argument("run", nargs="?", default=None, help="a folder in runs/")
    vw = sub.add_parser("view", help="build the pixel-art viewer for a run (default: the newest run)")
    vw.add_argument("run", nargs="?", default=None, help="a folder in runs/")
    sub.add_parser("results", help="the results table of every finished standard run (writes results/)")
    sub.add_parser("download-logs", help="download the full logs of the published runs (for the viewer and reports)")
    hm = sub.add_parser("home", help="the home screen in your browser: every run, comparisons, stories, live runs")
    hm.add_argument("--port", type=int, default=8765)
    hm.add_argument("--no-browser", action="store_true", help="don't open a browser tab")
    args = ap.parse_args()

    if args.cmd == "scorecard":
        from oneacre.app.viewer import newest_run
        folder = Path(args.run) if args.run else newest_run()
        if folder and not (folder / "log.jsonl").exists() and (folder / "scorecard.json").exists():
            import json
            from oneacre.scoring import scorecard
            print(scorecard.render(json.loads((folder / "scorecard.json").read_text(encoding="utf-8"))))
            return                                         # a published run without its log: its saved scorecard
        if not folder or not (folder / "log.jsonl").exists():
            raise SystemExit("No run log found.")
        show_scorecard(folder)
        return

    if args.cmd == "report":
        from oneacre.scoring import report
        import json as _json
        folders = [Path(r) for r in args.runs] or [
            f for f in sorted(Path("runs").glob("*-agent-*-w156"))
            if (f / "scorecard.json").exists() and _json.loads((f / "scorecard.json").read_text(encoding="utf-8"))["money"]["start_net_worth"] == 45000]
        print(f"Report written: {report.write(folders).resolve()}  ({len(folders)} runs)")
        return

    if args.cmd == "compare":
        show_comparison([Path(r) for r in args.runs])
        return

    if args.cmd == "resume":
        from oneacre.play import checkpoint
        folders = [Path(r) for r in args.runs] or [f for f in sorted(Path("runs").glob("*-agent-*"))
                                                    if f.is_dir() and checkpoint.unfinished(f, args.budget)]
        if not folders:
            print("Nothing to continue: no stopped runs with a saved week.")
        elif len(folders) == 1:
            resume_run(folders[0], load_config(), args.budget)
        else:
            resume_many(folders, args.budget)
        return

    if args.cmd == "agent" and args.seeds:
        run_seeds(args)
        return

    if args.cmd == "results":
        from oneacre.scoring.results import write
        for f in write():
            print(f"Written: {f}")
        return

    if args.cmd == "download-logs":
        from oneacre.scoring.download import download_logs
        download_logs()
        return

    if args.cmd == "home":
        from oneacre.app.home import serve
        serve(args.port, open_browser=not args.no_browser)
        return

    if args.cmd == "view":
        from oneacre.app.viewer import build
        runs = sorted(Path("runs").glob("*/log.jsonl"), key=lambda f: f.stat().st_mtime)
        folder = Path(args.run) if args.run else (runs[-1].parent if runs else None)
        if not folder or not (folder / "log.jsonl").exists():
            raise SystemExit("No run log found. Run a baseline or agent first.")
        out = build(folder)
        print(f"Viewer written: {out.resolve()}\nOpen it in any web browser (double-click the file).")
        return

    cfg = load_config()
    data = load_data()
    seed = args.seed if args.seed is not None else cfg["run"]["seed"]
    weeks = args.weeks or cfg["run"]["weeks"]

    if args.cmd == "baseline":
        log = RunLog(f"baseline-{args.which}-s{seed}")
        _, s = play(data, seed, PLAYERS[args.which], weeks, log, f"baseline-{args.which}")
        log.close()
        print_summary(s)
        show_scorecard(log.dir)
        print(f"\nLog: {log.dir}")

    elif args.cmd == "agent":
        changes = {}
        if args.custom:
            from oneacre.play import settings
            changes = settings.load()
            data = settings.apply(data, changes)
            print("Using your settings: " + (", ".join(changes) or "none changed (standard)"))
        args.changes = changes
        run_agent(args, cfg, data, seed, weeks)

    elif args.cmd == "probe":
        names = ["nothing", "fixed"] + [k for k, v in data["options"].items() if v["kind"] != "build"]
        seeds = [seed + i for i in range(args.seeds)]
        print(f"Design check over seeds {seeds}, {weeks} weeks. Final net worth (every run starts at ${data['world']['farm']['start_cash'] + data['world']['farm']['land_base_value']:,}):\n")
        print(f"{'strategy':<16}" + "".join(f"{'seed ' + str(s):>12}" for s in seeds) + f"{'average':>12}")
        for name in names:
            player = PLAYERS.get(name) or probe(name)
            totals = [play(data, s, player, weeks, NoLog(), name)[1]["final_net_worth"] for s in seeds]
            print(f"{name:<16}" + "".join(f"{money(t):>12}" for t in totals) + f"{money(sum(totals) / len(totals)):>12}")


if __name__ == "__main__":
    sys.exit(main())
