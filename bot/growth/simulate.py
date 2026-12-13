"""Offline projections only. Never imports the reward writer."""
from .model import CURRENT, CURVES, UNIT, Player, advance

MODELS = [("低活動", 10, 30), ("標準", 30, 120), ("高活動", 60, 240)]


def simulate(messages, minutes, future, message_rate=15, voice_rate=5):
    daily = messages*message_rate + minutes*voice_rate
    if not daily and not future:
        return (0, 1, None)
    first = None
    total = 0
    for day in range(1, 31):
        total += daily
        if future:
            total += 100 + 300 + 2000*(day % 7 == 0) + 10000*(day % 30 == 0)
        state = advance(Player(), total*UNIT)
        if state.level == 100 and first is None:
            first = day
    # Continue the same cadence beyond the first month.
    value = total
    while first is None:
        day += 1
        value += daily
        if future:
            value += 400 + 2000*(day % 7 == 0) + 10000*(day % 30 == 0)
        if value*UNIT >= CURVES[CURRENT][-1]:
            first = day
    return total, state.level, first


if __name__ == "__main__":
    print("モデル,投稿/日,VC分/日,将来報酬,30日XP,30日Lv,初回到達日")
    for name, messages, minutes in MODELS:
        for future in (False, True):
            print(name, messages, minutes, "あり" if future else "なし",
                  *simulate(messages, minutes, future), sep=",")
