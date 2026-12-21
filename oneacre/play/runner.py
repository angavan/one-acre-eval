"""Plays a full run: week after week, a player (a baseline now, an AI later) acts, then the
simulator runs the next 7 days. Records yearly checkpoints and writes the summary."""
import time

from oneacre.sim.farm import Farm
from oneacre.sim.valuation import net_worth


def play(data, seed, player, weeks, log, name, on_urgent=None, extra_summary=None, after_week=None,
         llm=None, resume=None):
    """Play `weeks` weeks. After each week the whole game is saved (checkpoint.py), so if `resume`
    (a saved state) is given, the run carries on from the week after it instead of starting fresh."""
    from oneacre.play import checkpoint
    if resume:
        farm, player, start = resume["farm"], resume["player"], resume["start"]
        checkpoints, started = resume["checkpoints"], resume["started"]
        on_urgent = getattr(player, "on_urgent", on_urgent)
        log("run_resume", week=farm.week, resumed_at=round(time.time()))
    else:
        farm = Farm(data, seed, log)
        start = net_worth(farm)
        started = time.time()
        checkpoints = []
        log("run_start", name=name, seed=seed, weeks=weeks, net_worth=start, started_at=round(started))
    stop_reason = "finished"
    try:
        while farm.week < weeks:
            farm.start_week()
            player(farm)
            farm.events = []                      # the player has seen this week's news
            farm.end_week(on_urgent=on_urgent)
            nw = net_worth(farm)
            log("snapshot", week=farm.week, cash=round(farm.cash, 2), net_worth=nw,
                weather=[farm.world.weather(d) for d in range(farm.day - 7, farm.day)], **farm.snapshot())
            if after_week:
                after_week(farm, nw)
            if farm.week % 52 == 0:               # end of year 1, 2, 3
                y = farm.week // 52 - 1
                b = farm.books[y]
                checkpoints.append({"year": y + 1, "week": farm.week, "net_worth": nw["total"],
                                    "revenue": round(b["revenue"], 2), "spending": round(b["spending"], 2),
                                    "operating_profit": round(b["revenue"] - b["spending"], 2)})
            checkpoint.save(log, {"farm": farm, "player": player, "start": start, "checkpoints": checkpoints,
                                  "started": started, "name": name, "seed": seed, "weeks": weeks}, llm)
    except StopRun as e:
        stop_reason = str(e)
    except Exception as e:                        # a crash still leaves a summary and a full log
        import traceback
        stop_reason = f"error: {type(e).__name__}: {e}"
        log("error", traceback=traceback.format_exc())
        print(traceback.format_exc())

    final = net_worth(farm)
    prev = start["total"]
    for cp in checkpoints:
        cp["net_worth_change"] = round(cp["net_worth"] - prev, 2)
        prev = cp["net_worth"]
    if checkpoints:
        y1 = checkpoints[0]["operating_profit"]
        for cp in checkpoints[1:]:
            cp["profit_vs_year1"] = round(cp["operating_profit"] - y1, 2)
    if callable(extra_summary):
        extra_summary = extra_summary()
    summary = {"name": name, "seed": seed, "weeks_played": farm.week, "stop_reason": stop_reason,
               "start_net_worth": start["total"], "final_net_worth": final["total"],
               "gain": round(final["total"] - start["total"], 2), "breakdown": final,
               "checkpoints": checkpoints, "started_at": round(started), "ended_at": round(time.time()),
               "seconds": round(time.time() - started), **(extra_summary or {})}
    log("run_end", **summary)
    log.write_summary(summary)
    return farm, summary


class StopRun(Exception):
    """Raised to stop a run early (for example, the spending limit was hit)."""
