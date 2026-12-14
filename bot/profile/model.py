from bot.content import DATA, UI
import json

META = DATA["metrics"]


def groups():
    titles = {t["code"]:t for t in DATA["titles"]}
    for metric,(category,label) in META.items():
        rows = [a for a in DATA["achievements"] if a["metric"]==metric]
        awards = [titles[a["reward"]["title"]] for a in rows]
        yield (metric,category,label,[a["goal"] for a in rows],
               "|".join(t["en"] for t in awards)," ".join(t["ja"] for t in awards))


GROUPS = list(groups())
CATEGORIES = list(dict.fromkeys(v[0] for v in META.values()))
FIELDS = {"growth":"レベル・XP","balance":"所持通貨","rank":"XP順位","messages":"有効投稿",
          "voice":"VC参加時間","days":"活動日数","found":"収集率","achievements":"実績"}
SLOTS = tuple(DATA["slots"])
TABLES = {"title":"equipped_title","favorite":"favorite_achievement","jewel":"favorite_collection"}
LIST_MODES = UI["layouts"]
DEFAULTS = dict(list_mode="detail",public=False,bio="",fields=list(FIELDS),notify=False,notify_title=False,destination="dm",language="en")
CONFIG = dict(profile=True,achievements=True,titles=True,color="#8BE4D1",background="",frame="",theme="")


def condition(metric,goal):
    if metric=="complete":
        return META[metric][1]
    return f"{META[metric][1]}　{goal:,}"


def seed(c,g):
    for a in DATA["achievements"]:
        c.execute("INSERT OR IGNORE INTO achievement_master VALUES(?,?,?,?,?)",
                  (g,a["code"],a["metric"],a["goal"],json.dumps(a["reward"])))
    for t in DATA["titles"]:
        c.execute("INSERT OR IGNORE INTO title_master VALUES(?,?,?,?,?,?,?,?,?)",
                  (g,*(t[k] for k in ("code","en","ja","description","rarity","color","source","requirement"))))
