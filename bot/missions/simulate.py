"""Offline cohort comparison, using the production template catalogue and scoring."""
import random
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta

from bot.activity.model import JST, local
from bot.db import MIGRATIONS
from bot.growth.model import CURVES, CURRENT, UNIT
from .model import COUNTS, DAY_POINTS, KINDS, bounds, defaults, generate
from .store import templates

MODELS = [("低活動", 10, 30), ("標準", 30, 120), ("高活動", 60, 240),
          ("テキスト中心", 70, 0), ("VC中心", 0, 210)]


def expected(messages, minutes, probability):
    """Four weekly awards, independent completions, exact probability p for each goal."""
    base = 30*(messages*3 + minutes)
    xp = 5*base + 3000
    coins = base + 3000
    for kind, periods in zip(KINDS, (30, 4, 1)):
        share = .8*probability + .2*probability**sum(COUNTS[kind])
        xp += defaults(kind)["xp"]*periods*share
        coins += defaults(kind)["coins"]*periods*share
    return round(xp, 2), round(coins, 2)


def catalogue():
    with closing(sqlite3.connect(":memory:")) as c:
        c.execute("CREATE TABLE activity_events(id, kind, amount)")
        c.executescript((MIGRATIONS/"006_missions.sql").read_text(encoding="utf8"))
        return templates(c)


def simulate(messages, minutes, rate, rows):
    origin = datetime(2026, 6, 1, 12, tzinfo=JST)
    current, history = {}, {}
    quota = {key: 0 for key in KINDS}
    total_xp = total_coins = done = available = paid = budget = 0
    first = None
    cost = CURVES[CURRENT][-1]//UNIT
    for day in range(1, 366):
        now = int((origin+timedelta(days=day-1)).timestamp())
        total_xp += messages*15 + minutes*5 + 100
        total_coins += messages*3 + minutes + 100
        for kind in KINDS:
            start, end = bounds(kind, now)
            if kind not in current or current[kind]["start"] != start:
                if kind in current:
                    previous = current[kind]["days"]
                    history[kind] = min(messages, DAY_POINTS)*previous, min(minutes, DAY_POINTS*3)*60*previous
                seed = f"12:1:{kind}:{start}"
                goals = generate(kind, defaults(kind), rows, seed,
                                 (local(end).date()-local(start).date()).days, history.get(kind, (0, 0)))
                n = len(goals)-1
                quota[kind] += n*rate
                count, quota[kind] = divmod(quota[kind], 100)
                selected = random.Random(seed).sample(range(n), count)
                current[kind] = dict(start=start, goals=goals, selected=selected, taken=set(), days=0)
                available += n
                budget += sum(goal.xp for goal in goals)
            state = current[kind]
            state["days"] += 1
            d = state["days"]
            for index, goal in enumerate(state["goals"]):
                if index in state["taken"]:
                    continue
                if goal.metric == "bonus":
                    if len(state["taken"]) != goal.target:
                        continue
                elif (index not in state["selected"] or
                      goal.measure(min(messages, DAY_POINTS)*d, min(minutes, DAY_POINTS*3)*60*d, d, d) < goal.target):
                    continue
                else:
                    done += 1
                state["taken"].add(index)
                total_xp += goal.xp
                total_coins += goal.coins
                paid += goal.xp
        if total_xp >= cost and first is None:
            first = day
        if day == 30:
            report = (total_xp, total_coins, round(done/available*100, 1), round(paid/budget*100, 1))
        if day >= 30 and first:
            return *report, first
    raise ValueError("Projection exceeds one year")


if __name__ == "__main__":
    rows = catalogue()
    print("モデル,投稿/日,VC分/日,個別達成上限%,30日XP,30日通貨,実達成率%,ミッション報酬率%,初回転生日")
    for name, messages, minutes in MODELS:
        for rate in (100, 75, 50):
            print(name, messages, minutes, rate, *simulate(messages, minutes, rate, rows), sep=",")
