from collections import Counter, deque
from dataclasses import dataclass
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from bot.moderation.rules import normalize, similar

JST = ZoneInfo("Asia/Tokyo")
PERIODS = {"today": "今日", "7": "過去7日間", "30": "過去30日間",
           "season": "今シーズン", "all": "累計"}


def defaults():
    return dict(messages=True, voice=True, cooldown=60, minimum=2, warmup=30,
                repeat=120, short=4, days=90, channels=[], roles=[])


def local(ts):
    return datetime.fromtimestamp(ts, JST)


def period_start(period, now):
    day = local(now).replace(hour=0, minute=0, second=0, microsecond=0)
    if period == "all":
        return 0
    if period in ("season", "month"):
        day = day.replace(day=1)
    elif period == "week":
        day -= timedelta(days=day.weekday())
    elif period != "today":
        day -= timedelta(days=int(period) - 1)
    return int(day.timestamp())


@dataclass(frozen=True)
class Confirmed:
    id: str
    guild_id: int
    user_id: int
    kind: str
    stamp: int
    amount: int
    season: str


@dataclass(frozen=True)
class Seat:
    channel: int
    deaf: bool = False
    afk: bool = False
    bot: bool = False
    roles: tuple = ()
    mute: bool = False


@dataclass(frozen=True)
class Session:
    seat: Seat
    since: int
    entered: int
    people: int
    eligible: bool


def snapshot(seats, old, cfg, now):
    humans = {u: s for u, s in seats.items() if not s.bot}
    counts = Counter(s.channel for s in humans.values())
    result = {}
    for user, seat in humans.items():
        if seat.channel in cfg["channels"] or set(seat.roles).intersection(cfg["roles"]):
            continue
        previous = old.get(user)
        since = previous.since if previous else now
        entered = previous.entered if previous and previous.seat.channel == seat.channel else now
        people = counts[seat.channel]
        result[user] = Session(seat, since, entered, people,
                               not (seat.deaf or seat.afk) and people >= cfg["minimum"])
    return result


class Recent:
    def __init__(self):
        self.items = {}

    def expire(self, now):
        self.items = {u: q for u, q in self.items.items() if q and q[-1][0] >= now - 600}

    def check(self, post, cfg):
        text = normalize(post.text)[:512]
        q = self.items.setdefault(post.user_id, deque(maxlen=20))
        stamp = post.stamp
        noise = len(text) <= 3 and (not any(c.isalnum() for c in text)
                                  or len(text) > 1 and len(set(text)) == 1)
        reason = ""
        if not post.valid:
            reason = "moderation"
        elif text and any(0 <= stamp - t <= cfg["repeat"] and (s == text or similar(text, s))
                          for t, mid, s, _ in q if mid != post.message_id):
            reason = "repeat"
        elif noise and sum(n for t, _, _, n in q if 0 <= stamp - t <= 30) >= cfg["short"] - 1:
            reason = "noise"
        if not any(mid == post.message_id for _, mid, _, _ in q):
            q.append((stamp, post.message_id, text, noise))
        return reason
