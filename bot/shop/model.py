import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from bot.activity.model import JST, local

RARITIES = ("COMMON", "UNCOMMON", "RARE", "EPIC", "LEGENDARY", "MYTHIC")
COLORS = (0xCBD5E4, 0x81DDB1, 0x88BBFF, 0xC6A4FF, 0xFFDA83, 0xFF94AD)
RARITY_JA = ("コモン","アンコモン","レア","エピック","伝説","神話")
VALUES = (20, 50, 150, 400, 1000, 3000)
CATEGORIES = {"background": "背景", "frame": "フレーム", "theme": "テーマ", "role": "装飾ロール",
              "collection": "コレクション", "prestige": "転生限定", "season": "シーズン限定"}
SHOPS = {"regular": "常設", "daily": "日替わり", "limited": "期間限定", "none": "非売品"}
RANKS = {"vc": "累計有効VC時間", "vc_month": "今月の有効VC時間",
         "messages": "累計有効投稿", "messages_month": "今月の有効投稿", "collection": "図鑑収集率"}
ASSETS = Path(__file__).with_name("assets")


class ShopError(ValueError):
    pass


def require(condition, message):
    if not condition:
        raise ShopError(message)


def settings():
    return dict(enabled=True, message=100, voice=300, cap=3, weights=[6000, 2500, 1000, 400, 90, 10])


def validate_config(cfg):
    weights = cfg["weights"]
    require(len(weights) == 6 and sum(weights) == 10000, "レアリティの合計を100％にしてください。")
    require(all(type(n) is int and 0 <= n <= 10000 for n in [*weights, cfg["message"], cfg["voice"]]),
            "確率は0〜100％、小数第2位までです。")
    require(type(cfg["cap"]) is int and 0 <= cfg["cap"] <= 100, "上限は0〜100です。")


@dataclass(frozen=True)
class Item:
    code: str
    name: str
    description: str
    icon: str
    asset: str
    category: str
    rarity: int
    price: int
    salvage: int
    shop: str = "regular"
    discount: int = 0
    starts: int = 0
    ends: int = 0
    prestige: int = 0
    level: int = 1
    selling: bool = True
    recyclable: bool = True
    droppable: bool = False
    role: str | None = None
    season: str = ""
    retired: bool = False
    revision: int = 0

    @property
    def cost(self):
        return self.price*(100-self.discount)//100

    @property
    def limited(self):
        return self.shop == "limited" or self.category in ("season", "prestige") or bool(self.season)

    def on_sale(self, now):
        return (self.selling and not self.retired and self.shop != "none" and self.starts <= now
                and (not self.ends or now < self.ends))

    def validate(self, generated=False):
        require(re.fullmatch(r"[a-z0-9_-]{1,32}", self.code), "商品IDは半角小文字・数字・_・-です。")
        require(self.category in CATEGORIES and self.shop in SHOPS and 0 <= self.rarity < 6, "分類が無効です。")
        require(0 < len(self.name.strip()) <= 40 and 0 < len(self.description) <= 180
                and 0 < len(self.icon) <= 16, "名称・説明・アイコンを確認してください。")
        require(re.fullmatch(r"[a-z0-9_-]{1,32}", self.asset) and (generated or (ASSETS/(self.asset+".png")).is_file()),
                "登録済みの画像IDを指定してください。")
        require(0 < self.price <= 100000000 and 0 <= self.discount <= 99 and 0 <= self.salvage < self.cost,
                "分解額は割引後の最低販売価格より低く設定してください。")
        require(1 <= self.level <= 100 and 0 <= self.prestige <= 1000000, "購入条件が範囲外です。")
        require(not self.ends or self.starts < self.ends, "販売期間を確認してください。")
        require(self.shop == "limited" or not (self.starts or self.ends), "期間指定には期間限定店を選択してください。")
        if self.shop == "limited":
            require(self.starts and self.ends, "販売開始と終了日時が必要です。")
        require(not self.season or re.fullmatch(r"[0-9]{4}-(0[1-9]|1[0-2])", self.season), "シーズンはYYYY-MM形式です。")
        require(self.category != "season" or (self.season and self.shop == "limited"), "限定期間とシーズンが必要です。")
        require(self.category != "prestige" or self.prestige >= 1, "転生1回以上の条件が必要です。")
        require((self.category == "role") == bool(self.role), "ロール登録を確認してください。")
        if self.category == "role":
            require(re.fullmatch(r"[1-9][0-9]{0,19}",self.role) and self.shop in ("regular","limited"),
                    "装飾ロールは常設店または期間限定店に登録してください。")
        require(not self.droppable or (self.category == "collection" and not self.limited
                and self.prestige == 0 and self.level == 1), "ドロップは条件なしの常設コレクションのみです。")


def initial(now):
    dt = local(now)
    start = datetime(dt.year, dt.month, 1, tzinfo=JST)
    end = datetime(dt.year+int(dt.month == 12), dt.month%12+1, 1, tzinfo=JST)
    palettes = ["薄明", "青磁", "日輪", "紫苑", "氷河", "紅霞"]
    for key, prices, icon in (("background", [1000,1200,1500,1800,2000,8500], "▧"),
                              ("frame", [2000,2400,2800,3400,4000,10000], "◇"),
                              ("theme", [2500,3000,3500,4200,5000,12500], "◈")):
        for i, price in enumerate(prices):
            code = f"{key}_{i+1}"
            yield Item(code, palettes[i]+"の"+CATEGORIES[key], f"{palettes[i]}の配色を使ったプロフィール用の{CATEGORIES[key]}。",
                       icon, code, key, i, price, VALUES[i], "daily" if 1 <= i <= 4 else "regular")
    names = ["月の砂", "星の欠片", "霜の粒", "翡翠の葉", "青い芽", "風の種", "潮の鏡", "水の紋", "深海の灯",
             "夢の結晶", "夜の鍵", "彗星の尾", "太陽の環", "黎明の冠", "金の羅針盤", "星雲の核", "永遠の花", "暁の心臓"]
    for idx, name in enumerate(names):
        r = idx//3
        code = f"gem_{idx+1:02}"
        price = (600, 1600, 5000, 8500, 14000, 20000)[r]
        yield Item(code, name, f"星の標本シリーズ No.{idx+1:02}。図鑑に記録される収集品。", "✧",
                   code, "collection", r, price, VALUES[r], "regular" if idx%3 == 0 else "none",
                   droppable=True)
    yield Item("ascend", "星詠みの紋章", "初回転生を記念する装飾。", "✦", "ascend",
               "prestige", 4, 18000, 1000, "limited", starts=int(start.timestamp()),
               ends=int(datetime(dt.year+1, dt.month, 1, tzinfo=JST).timestamp()), prestige=1)
    yield Item("solstice", "季節の光輪", "導入シーズン限定の装飾。", "✺", "solstice", "season",
               3, 9000, 400, "limited", starts=int(start.timestamp()), ends=int(end.timestamp()),
               season=start.strftime("%Y-%m"))
    yield Item("festival", "星祭のメダル", "星祭イベントの記念品。", "✹", "festival", "collection",
               2, 6000, 150, "limited", starts=int(start.timestamp()), ends=int(end.timestamp()),
               season=start.strftime("%Y-%m"))
