import re
from dataclasses import dataclass

from bot.missions.model import bounds, GRACE
from bot.shop.model import require

STATES = {"open":"開催中","closing":"集計中・暫定","final":"確定済み"}
PALETTE = ["#82C7FF","#F6AACC","#95DDC1","#FFB19B","#A6D58C","#9CBBFF",
           "#6FDFDA","#FFC887","#E5B884","#D8A3ED","#DCA18D","#9ACFEB"]
NAMES = ["初光","薄氷","芽吹き","花霞","若葉","雨音","星河","夕凪","月影","紫苑","紅葉","雪明り"]
TYPES = {"collection":"記念品","theme":"テーマ","background":"背景","frame":"フレーム"}
METRICS = {"xp_month":"シーズンXP","xp":"累計XP","prestige":"転生回数","season":"シーズン獲得通貨",
           "earned":"累計獲得通貨","balance":"所持通貨","messages_month":"シーズン有効投稿","messages":"累計有効投稿",
           "vc_month":"シーズン有効VC","vc":"累計有効VC","days":"シーズン有効活動日数",
           "collection":"全体収集率","available":"現在入手可能な品の収集率","limited":"シーズン限定収集率",
           "achievements":"実績達成数","completion":"実績達成率"}
COINS = {"season","earned","balance"}
MONTHLY = {"xp_month","messages_month","vc_month","days","season","limited"}


def defaults():
    return dict(enabled=True,name="",color="",days=7,minimum=5000,
                goals=[5000,15000,30000,45000,60000,90000],
                items=["collection","theme","background","frame","title","collection"],
                top="collection",prices=[8000,10000,12000])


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
