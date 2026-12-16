from bot.growth import model as growth_model
"""Offline projections only. Never imports the reward writer."""
from bot.content import DATA
from .model import CURVES, UNIT, Player, advance

MODELS = [("低活動", 10, 30), ("標準", 30, 120), ("高活動", 60, 240)]


def simulate(messages, minutes, future, message_rate=None, voice_rate=None):
    if message_rate is None:message_rate=DATA["growth"]["xp"][0]
    if voice_rate is None:voice_rate=DATA["growth"]["xp"][1]
    rewards=DATA["missions"]
    bonus=lambda d: sum(rewards[k][0] for k,n in (("check",1),("day",1),("week",7),("month",30)) if d%n==0)
    daily = messages*message_rate + minutes*voice_rate
    if not daily and (not future or not bonus(210)):
        return (0, 1, None)
    first = None
    total = 0
    for day in range(1, 31):
        total += daily
        if future:
            total += bonus(day)
        state = advance(Player(), total*UNIT)
        if state.level == 100 and first is None:
            first = day
    # Continue the same cadence beyond the first month.
    value = total
    while first is None:
        day += 1
        value += daily
        if future:
            value += bonus(day)
        if value*UNIT >= CURVES[growth_model.CURRENT][-1]:
            first = day
    return total, state.level, first


if __name__ == "__main__":
    print("モデル,投稿/日,VC分/日,将来報酬,30日XP,30日Lv,初回到達日")
    for name, messages, minutes in MODELS:
        for future in (False, True):
            print(name, messages, minutes, "あり" if future else "なし",
                  *simulate(messages, minutes, future), sep=",")
