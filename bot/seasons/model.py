from bot.content import DATA, UI
import re
from dataclasses import dataclass

from bot.missions.model import bounds, GRACE
from bot.shop.model import require

STATES = {"open":"開催中","closing":"集計中・暫定","final":"確定済み"}
PALETTE = DATA["palette"]
NAMES = DATA["months"]
TYPES = {"collection":"記念品","theme":"テーマ","background":"背景","frame":"フレーム"}
METRICS = DATA["ranking"]
COINS = {"season","earned","balance"}
MONTHLY = {"xp_month","messages_month","vc_month","days","season","limited"}


def defaults():
    from copy import deepcopy
    return deepcopy(DATA["season"])


def validate(cfg):
    require(0<=len(cfg["name"])<=24 and (not cfg["color"] or re.fullmatch("#[a-fA-F0-9]{6}",cfg["color"])),
            "名称は24文字以内、色は #RRGGBB です。")
    require(1<=cfg["days"]<=28 and 1<=cfg["minimum"]<=10**8,"参加日数は1〜28、XPは正の値です。")
    goals = cfg["goals"]
    require(len(goals)==6 and goals==sorted(set(goals)) and 0<goals[0] and goals[-1]<=10**8,
            "到達XPを小さい順に6個指定してください。")
    require(len(cfg["items"])==6 and cfg["items"][4]=="title" and cfg["top"] in TYPES
            and all(v in TYPES for n,v in enumerate(cfg["items"]) if n!=4),"報酬の種類を確認してください。")
    require(len(cfg["prices"])==3 and all(1<=v<=10**8 for v in cfg["prices"]),"販売価格を3個指定してください。")


def deadline(end):
    return max(end,bounds("week",end-1)[1])+GRACE


@dataclass(frozen=True)
class Season:
    key: str
    number: int
    name: str
    color: str
    start: int
    end: int
    deadline: int
    revision: int
    enabled: bool
    state: str
    reason: str
