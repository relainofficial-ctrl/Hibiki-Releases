import re
import unicodedata
from collections import Counter, OrderedDict, deque
from dataclasses import dataclass, field

import emoji

# label, threshold, window seconds (0 = one message), severity
RULES = {
    "flood": ("高速投稿", 8, 6, 1),
    "repeat": ("同一・類似文", 4, 20, 1),
    "mentions": ("大量メンション", 8, 0, 2),
    "invite": ("未許可の招待", 1, 0, 1),
    "words": ("禁止ワード", 1, 0, 1),
    "emoji": ("大量絵文字", 25, 0, 1),
    "lines": ("大量改行", 15, 0, 1),
    "join": ("大量参加", 10, 15, 3),
    "channel_create": ("チャンネル作成", 5, 15, 3),
    "channel_delete": ("チャンネル削除", 3, 15, 3),
    "role_create": ("ロール作成", 5, 15, 3),
    "role_delete": ("ロール削除", 3, 15, 3),
    "ban": ("大量BAN", 3, 15, 3),
    "kick": ("大量キック", 3, 15, 3),
}
AUDIT = {"channel_create", "channel_delete", "role_create", "role_delete", "ban", "kick"}
ACTIONS = {"記録": "log", "削除": "delete", "警告": "warn", "タイムアウト": "timeout",
           "キック": "kick", "BAN": "ban"}
LABEL = {value: key for key, value in ACTIONS.items()}
INVITE = re.compile(r"(?<![\w.-])(?:discord\.gg|discord(?:app)?\.com/invite)/([\w-]+)", re.I)
MENTION = re.compile(r"<@(?:[!&])?(\d+)>")
CUSTOM = re.compile(r"<a?:\w+:\d+>")


def defaults():
    return dict(test=True, days=30, channel=0, minutes=10, roles=[], channels=[],
                allowed=[], words=[], steps=["warn", "delete", "timeout"], severe="timeout",
                rules={k: [True, n, sec, level] for k, (_, n, sec, level) in RULES.items()})


def normalize(text):
    return unicodedata.normalize("NFKC", text).casefold().strip()


def similar(a, b):
    # Bigram overlap on bounded inputs. Fuzzy hits never authorize sanctions.
    if min(len(a), len(b)) < 6 or min(len(a), len(b)) < .8 * max(len(a), len(b)):
        return False
    def pairs(s):
        return Counter(zip(s, s[1:]))
    return 2 * sum((pairs(a) & pairs(b)).values()) >= .8 * (len(a) + len(b) - 2)


@dataclass(frozen=True)
class Hit:
    key: str
    count: int
    level: int
    reason: str
    certain: bool = True


@dataclass(frozen=True)
class Activity:
    guild_id: int
    user_id: int
    message_id: int
    hits: tuple[Hit, ...]
    channel_id: int = 0
    stamp: int = 0
    roles: tuple = ()
    parent_id: int | None = None
    text: str = field(default="", repr=False, compare=False)

    @property
    def valid(self):
        return not self.hits


class Detector:
    def __init__(self):
        self.windows = OrderedDict()

    def expire(self, now):
        while self.windows and next(iter(self.windows.values()))[-1][0] < now - 300:
            self.windows.popitem(last=False)

    def window(self, key, event_id, now, seconds, value=None):
        self.expire(now)
        items = self.windows.pop(key, deque(maxlen=100))
        if len(self.windows) >= 5000:
            self.windows.popitem(last=False)
        self.windows[key] = items
        while items and items[0][0] < now - seconds:
            items.popleft()
        if any(row[1] == event_id for row in items):
            return None
        items.append((now, event_id, value))
        return items

    def burst(self, config, key, actor, event_id, now, detail=""):
        enabled, limit, seconds, level = config["rules"][key]
        if enabled:
            items = self.window((key, actor), event_id, now, seconds)
            if items and len(items) >= limit:
                return Hit(key, len(items), level, f"{seconds}秒に{len(items)}件 {detail}".strip(), False)

    def message(self, config, user, mid, now, content, edited=False):
        hits = []
        text = normalize(content)
        for key, (enabled, limit, seconds, level) in config["rules"].items():
            if not enabled or key in AUDIT or key == "join":
                continue
            certain = True
            if key == "flood":
                if edited:
                    continue
                rows = self.window((key, user), mid, now, seconds)
                count = len(rows or [])
            elif key == "repeat":
                if not text:
                    continue
                if edited:
                    prior = self.windows.get((key,user), ())
                    rows = [r for r in prior if r[1]!=mid and now-seconds<=r[0]<=now]
                    rows.append((now,mid,text))
                else:
                    rows = self.window((key, user), mid, now, seconds, text)
                if not rows or len(rows) < limit:
                    continue
                count = sum(row[2] == text for row in rows)
                if count < limit:
                    certain = False
                    count += sum(s != text and similar(s[:512], text[:512]) for _, _, s in rows)
            elif key == "mentions":
                count = len(set(MENTION.findall(content)))
            elif key == "invite":
                count = sum(code not in config["allowed"] for code in INVITE.findall(content))
            elif key == "words":
                count = sum(text.count(normalize(w)) for w in config["words"])
            elif key == "emoji":
                count = len(CUSTOM.findall(content)) + emoji.emoji_count(CUSTOM.sub("", content))
            elif key == "lines":
                count = content.count("\n")
            else:
                continue
            if count >= limit:
                reason = (f"{seconds}秒に" if seconds else "") + f"{count}件 / 閾値{limit}"
                hits.append(Hit(key, count, level, reason if certain else "類似候補 " + reason, certain))
        return tuple(hits)


def decide(config, hit, previous):
    if not hit.certain:
        return "log"
    if hit.level == 3:
        return config["severe"]
    steps = config["steps"]
    return steps[min(previous + hit.level - 1, len(steps) - 1)]
