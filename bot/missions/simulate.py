from bot.growth import model as growth_model
"""Offline cohort comparison, using the production template catalogue and scoring."""
import random
from datetime import datetime, timedelta

from bot.activity.model import JST, local
from bot.content import DATA

MSG, VC = DATA["growth"]["xp"]
CMSG, CVC = DATA["growth"]["coins"]
from bot.growth.model import CURVES, UNIT
from .model import COUNTS, DAY_POINTS, KINDS, bounds, defaults, generate

MODELS = [("低活動", 10, 30), ("標準", 30, 120), ("高活動", 60, 240),
          ("テキスト中心", 70, 0), ("VC中心", 0, 210)]


def expected(messages, minutes, probability):
    """Four weekly awards, independent completions, exact probability p for each goal."""
    base = 30*(messages*CMSG + minutes*CVC)
    xp = 30*(messages*MSG + minutes*VC + defaults("check")["xp"])
    coins = base + 30*defaults("check")["coins"]
    for kind, periods in zip(KINDS, (30, 4, 1)):
        share = .8*probability + .2*probability**sum(COUNTS[kind])
        xp += defaults(kind)["xp"]*periods*share
        coins += defaults(kind)["coins"]*periods*share
    return round(xp, 2), round(coins, 2)


def catalogue():
    return [(x["code"],x["title"],x["metric"],x["base"]) for x in DATA["templates"]]


def simulate(messages, minutes, rate, rows):
    origin = datetime(2026, 6, 1, 12, tzinfo=JST)
    current, history = {}, {}
    quota = {key: 0 for key in KINDS}
    total_xp = total_coins = done = available = paid = budget = 0
    first = None
    cost = CURVES[growth_model.CURRENT][-1]//UNIT
    for day in range(1, 366):
        now = int((origin+timedelta(days=day-1)).timestamp())
        total_xp += messages*MSG + minutes*VC + defaults("check")["xp"]
        total_coins += messages*CMSG + minutes*CVC + defaults("check")["coins"]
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
