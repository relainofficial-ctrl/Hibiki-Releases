import json

from bot.shop.model import COLORS, RARITIES

# Metric, category, condition, milestones, English and Japanese title names.
GROUPS = [
    ("messages","投稿","有効投稿",[100,500,1000,5000,10000,50000],
     "First Step|Regular|Storyteller|Wordsmith|Chronicler|Legend","第一歩 常連 語り手 文筆家 記録者 伝説"),
    ("voice","VC","有効VC（時間）",[1,10,50,100,500,1000],
     "Echo|Listener|Night Walker|Resonance|Virtuoso|Harmonia","残響 聞き手 夜の旅人 共鳴 名手 調和"),
    ("days","継続","活動日数",[7,30,100,365],
     "Wanderer|Pathfinder|Veteran|Evergreen","旅人 開拓者 熟練者 常緑"),
    ("daily","継続","デイリー受取",[30,100],"Sunrise|Daybreak","朝日 黎明"),
    ("level","育成","到達レベル",[10,25,50,75,100],
     "Rookie|Scout|Ranger|Guardian|Pinnacle","新星 斥候 遊撃手 守護者 頂点"),
    ("prestige","育成","転生回数",[1,5,10,25,50,100],
     "Reborn|Ascendant|Stargazer|Celestial|Transcendent|Limitless","新生 昇華 星詠み 天上 超越 無限"),
    ("earned","経済","累計獲得通貨",[1000,10000,100000,1000000],
     "Saver|Trader|Magnate|Tycoon","貯蓄家 商人 富豪 大富豪"),
    ("orders","経済","購入回数",[1,10,100],"Explorer|Patron|Connoisseur","探索者 後援者 目利き"),
    ("drop","収集","無料ドロップ",[1],"Lucky Star","幸運の星"),
    *[(f"rare{n}","収集",RARITIES[n]+" 獲得",[1],en,ja)
      for n,en,ja in zip(range(2,6),["Sapphire","Amethyst","Solar","Mirage"],["蒼玉","紫水晶","太陽","幻影"])],
    ("found","収集","発見種類数",[5,10,20],"Collector|Curator|Archivist","収集家 学芸員 典蔵家"),
    ("complete","収集","現行常設品コンプリート",[1],"Museum Keeper","館長"),
    ("missions","ミッション","ミッション達成",[1,10,100,500,1000],
     "Seeker|Challenger|Achiever|Trailblazer|Vanguard","探求者 挑戦者 達成者 先駆者 先導者")
]
META = {m:(cat,label) for m,cat,label,*_ in GROUPS}
CATEGORIES = list(dict.fromkeys(v[0] for v in META.values()))
FIELDS = {"growth":"レベル・XP","balance":"所持通貨","rank":"XP順位","messages":"有効投稿",
          "voice":"VC参加時間","days":"活動日数","found":"収集率","achievements":"実績"}
SLOTS = ("background","frame","theme")
TABLES = {"title":"equipped_title","favorite":"favorite_achievement","jewel":"favorite_collection"}
LIST_MODES = {"detail":"詳細一覧","compact":"コンパクト一覧","text":"文字一覧"}
DEFAULTS = dict(list_mode="detail",public=False,bio="",fields=list(FIELDS),notify=False,notify_title=False,destination="dm",language="en")
CONFIG = dict(profile=True,achievements=True,titles=True,color="#8BE4D1",background="",frame="",theme="")


def condition(metric,goal):
    if metric=="complete":
        return META[metric][1]
    return f"{META[metric][1]}　{goal:,}"


def seed(c,g):
    for metric,cat,label,goals,names,japanese in GROUPS:
        for i,(goal,en,ja) in enumerate(zip(goals,names.split("|"),japanese.split(),strict=True)):
            code = f"{metric}_{goal}"
            rarity = int(metric[-1]) if metric.startswith("rare") else round(i*5/max(1,len(goals)-1))
            if metric=="complete":
                rarity = 5
            reward = dict(title=code,xp=0,coins=0,item="")
            c.execute("INSERT OR IGNORE INTO achievement_master VALUES(?,?,?,?,?)",
                      (g,code,metric,goal,json.dumps(reward)))
            c.execute("INSERT OR IGNORE INTO title_master VALUES(?,?,?,?,?,?,?,?,?)",
                      (g,code,en,ja,cat+"の実績称号",rarity,f"#{COLORS[rarity]:06X}","achievement",code))
