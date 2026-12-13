import calendar
import hashlib
import math
import random
from dataclasses import dataclass
from datetime import timedelta

from bot.activity.model import local, period_start

NAMES = {"check": "デイリー報酬", "day": "デイリー", "week": "ウィークリー", "month": "シーズン"}
KINDS = ("day", "week", "month")
COUNTS = {"day": (1, 2), "week": (2, 3), "month": (3, 5)}
DEFAULT = {"check": (100, 100), "day": (300, 150), "week": (2000, 1000), "month": (10000, 5000)}
GRACE = 7*86400
DAY_POINTS = 20


def bounds(kind, now):
    start = period_start("today" if kind in ("check", "day") else kind, now)
    dt = local(start)
    days = {"check": 1, "day": 1, "week": 7, "month": calendar.monthrange(dt.year, dt.month)[1]}
    return start, int((dt+timedelta(days=days[kind])).timestamp())


def defaults(kind):
    xp, coins = DEFAULT[kind]
    return dict(enabled=True, xp=xp, coins=coins, difficulty=2, templates={})


def split(total, n):
    individual = (total*4+2)//5
    base, more = divmod(individual, n)
    return [base+int(i < more) for i in range(n)] + [total-individual]


@dataclass(frozen=True)
class Goal:
    code: str
    title: str
    common: bool
    metric: str
    target: int
    xp: int
    coins: int

    def measure(self, messages, voice, days, claims):
        minutes = voice // 180
        if self.metric == "days":
            value = days
        elif self.metric == "claims":
            value = claims
        elif self.metric == "points":
            value = messages + minutes
        elif self.metric == "message":
            value = messages
        elif self.metric == "voice_only":
            value = minutes
        elif self.metric == "mixed":
            value = max(messages, minutes, 2*min(messages, minutes))
        else:
            value = max(messages, minutes)
        return min(value, self.target)

    def label(self):
        n = self.target
        if self.metric == "bonus":
            return "全達成"
        if self.metric == "days":
            return f"{n}日活動"
        if self.metric == "claims":
            return f"デイリー報酬 {n}回"
        if self.metric == "points":
            return f"活動 {n}pt"
        if self.metric == "message":
            return f"投稿 {n}件"
        if self.metric == "voice_only":
            return f"VC {3*n}分"
        alt = f"投稿 {n}件 または VC {3*n}分"
        if self.metric == "voice":
            return f"VC {3*n}分 または 投稿 {n}件"
        if self.metric == "mixed":
            return f"{math.ceil(n/2)}件＋{3*math.ceil(n/2)}分 または " + alt
        return alt


def generate(kind, cfg, templates, seed, remaining, history=(0, 0), daily=True,
             messages=True, voice=True, capacity=None):
    if not cfg["enabled"] or not (messages or voice) or capacity == 0:
        return []
    common, personal = COUNTS[kind]
    n = common + personal
    xp, coins = split(cfg["xp"], n), split(cfg["coins"], n)
    rng = random.Random(hashlib.sha256(seed.encode()).digest())
    options = []
    for code, title, metric, base in templates:
        base = cfg["templates"].get(code, base)
        if not base or (metric == "claims" and not daily):
            continue
        if kind == "day" and metric == "days":
            continue
        options.append((code, title, metric, base))
    # Common slots are independent of the member and their previous activity.
    shared = [row for row in options if row[2] not in ("days", "claims")]
    fixed = shared[:common]
    pool = [row for row in options if row not in fixed]
    rng.shuffle(pool)
    # Select a preferred route after drawing the target, so prior volume cannot
    # change the number of points needed, even in a partial final week.
    preference = "voice" if history[1] > history[0]*180 else "choice" if history[0] else ""
    # Sample across bands so every member gets some accessible goals.
    pool.sort(key=lambda row: row[3] // 7)
    # A stratified choice from contiguous slices avoids drawing only hard templates.
    bands = [pool[i*len(pool)//personal:(i+1)*len(pool)//personal] for i in range(personal)]
    selected = [rng.choice(band) for band in bands if band]
    used, result = set(), []
    for code, title, metric, base in fixed + selected:
        if metric in ("days", "claims"):
            factor = {"day": 1, "week": 1, "month": 4}[kind]
            target = min(remaining, max(1, base*factor))
        else:
            # Common targets fit one active day even for a late joiner.
            factor = 1 if len(result) < common else min(remaining, {"day": 1, "week": 4, "month": 16}[kind])
            target = min(remaining*DAY_POINTS, max(1, round(base*factor*{1: .8, 2: 1, 3: 1.2}[cfg["difficulty"]])))
            if capacity is not None:
                target = min(target, capacity)
            if preference and len(result) >= common and metric in ("voice", "choice"):
                metric = preference
            if not voice:
                metric = "message"
            elif not messages:
                metric = "voice_only"
        key = ("choice" if metric == "voice" else metric, target)
        while key in used and target > 1:
            target -= 1
            key = (key[0], target)
        if key in used:
            # Resolve collisions with another feasible threshold, never duplicate a condition.
            limit = remaining if metric in ("days", "claims") else (capacity or 500)
            target = next((v for v in range(1, limit+1) if (key[0], v) not in used), None)
            if not target:
                continue
            key = (key[0], target)
        used.add(key)
        i = len(result)
        result.append(Goal(code, title, i < common, metric, target, xp[i], coins[i]))
    if len(result) != n:
        return []
    result.append(Goal("bonus", "全達成", True, "bonus", n, xp[-1], coins[-1]))
    return result
