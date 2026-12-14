import time

from bot.economy.store import config as money, wallet
from bot.growth.model import CURVES, number, xp_text
from bot.growth.store import load, score, season_at
from bot.shop.model import require
from .model import SLOTS, condition
from .store import config, facts, library, prefs, validate


def scope(c,g,m):
    row = c.execute("""SELECT u.stats_public,coalesce(p.public,0)
        FROM users u LEFT JOIN coin_preferences p ON p.guild=u.guild_id AND p.member=u.user_id
        WHERE guild_id=? AND user_id=?""",(g,m)).fetchone()
    stats,coins = row or (False,False)
    return bool(stats),bool(stats and coins)


def rank(c,g,m,period):
    from bot.seasons.ranking import source
    _,sql=source("xp_month" if period else "xp",False)
    args=dict(guild=g,period=period,me=m)
    score=c.execute("SELECT r.units"+sql+" AND r.member=:me",args).fetchone()
    if not score:
        return "対象外"
    args["units"]=score[0]
    count=c.execute("SELECT count(*)"+sql+
        " AND (length(r.units),r.units)>(length(:units),:units)",args).fetchone()[0]
    return f"{count+1:,}位"


def snapshot(c,g,m,owner,detail,name,brand,draft=None):
    rev,cfg = config(c,g)
    require(cfg["profile"],"プロフィール機能は停止中です。")
    current = prefs(c,g,m)
    require(owner or current["public"],"このプロフィールは非公開です。")
    if draft is not None:
        require(owner,"本人のみ変更できます。")
        validate(c,g,m,draft,current)
    p = draft or current
    stats,coins = scope(c,g,m)
    view = set(p["fields"]) if owner or stats else set()
    if not owner and not coins:
        view.discard("balance")
    season = season_at(time.time())
    data = dict(name=name,brand=brand,season=season,detail=detail,color=cfg["color"],bio=p["bio"],
                summary=[],metrics=[],revision=[rev,p["revision"],stats,coins])
    book = library(c,g,m)
    items = book["items"]
    for key in SLOTS:
        data[key] = items[p[key]].asset if p[key] else cfg[key]
    costume=c.execute("SELECT code FROM equipment WHERE guild=? AND member=? AND category='outfit'",(g,m)).fetchone()
    if costume and costume[0] in items and (owner or stats):
        data["outfit"]=items[costume[0]].asset
    if p["jewel"]:
        data["jewel"] = items[p["jewel"]].asset
    selected = [data.get(k,"") for k in (*SLOTS,"jewel")]
    data["_assets"] = dict(c.execute("SELECT code,png FROM season_assets WHERE guild=? AND code IN (?,?,?,?)",
                                     (g,*selected)))
    opt = c.execute("SELECT participating FROM season_preferences WHERE guild=? AND member=?",(g,m)).fetchone()
    participating = not opt or bool(opt[0])
    if not owner and not participating:
        view.discard("rank")
    if not owner and (not participating or not stats):
        for slot in (*SLOTS,"jewel"):
            if data.get(slot) in data["_assets"]:
                data.pop(slot)
        data["_assets"] = {}
    if p["title"] and cfg["titles"] and (owner or stats):
        title = book["titles"][p["title"]]
        rule = book["rules"].get(title["requirement"])
        economic = title["source"] in ("orders","purchase") or (rule and rule[0] in ("earned","orders"))
        if (owner or coins or not economic) and (owner or participating or title["source"]!="season"):
            data.update(title=title[p["language"]],title_color=title["color"])
    if "growth" in view:
        player = load(c,g,m)
        curve = CURVES[player.curve]
        target = curve[min(99,player.level)]
        start = curve[player.level-1]
        remaining = max(0,target-player.progress)
        data.update(level=player.level,prestige=player.prestige,
                    ratio=1 if target==start else min(1,max(0,(player.progress-start)/(target-start))),
                    remaining=f"次まで {xp_text(remaining)} XP" if remaining else "最高レベル")
        data["summary"].append(("累計経験値",xp_text(score(c,g,m,""))+" XP"))
    if "balance" in view:
        data["summary"].append(("所持通貨",number(wallet(c,g,m).balance)+" "+money(c,g).unit))
    if "rank" in view:
        data["summary"].append(("今季 / 累計順位",rank(c,g,m,season)+" / "+rank(c,g,m,"")))
        if detail:
            best = c.execute("""SELECT min(place) FROM season_snapshot
                WHERE guild=? AND member=? AND metric='xp_month'""",(g,m)).fetchone()[0]
            wins = c.execute("""SELECT count(*) FROM season_eligibility WHERE guild=? AND member=?
                AND prize_place BETWEEN 1 AND 10""",(g,m)).fetchone()[0]
            gifts = c.execute("""SELECT count(r.item),count(r.title) FROM season_deliveries d
                JOIN season_rewards r USING(guild,season,tier) WHERE guild=? AND member=?""",(g,m)).fetchone()
            data["honors"] = (f"今季 {rank(c,g,m,season)}　 過去最高 {str(best)+'位' if best else '—'}　"
                              f"入賞 {wins}回　 限定称号 {gifts[1]}種　 記念品 {gifts[0]}種")
    if detail and view:
        values = facts(c,g,m,items)
        for key,label,value in (
            ("messages","有効メッセージ",f"{values['messages']:,} 件"),
            ("voice","VC参加時間",f"{values['seconds']//3600:,} 時間 {values['seconds']//60%60} 分"),
            ("days","活動日数",f"{values['days']:,} 日"),
            ("found","コレクション収集率",f"{values['found']/len(items):.1%}")):
            if key in view:
                data["metrics"].append((label,value))
        if "achievements" in view and cfg["achievements"]:
            data["metrics"].append(("実績",f"{len(book['done'])} / {len(book['rules'])}"))
            if p["favorite"]:
                metric,goal = milestone(book,p["favorite"])
                if owner or coins or metric not in ("earned","orders"):
                    data["metrics"].append(("お気に入り実績",condition(metric,goal)))
    if detail:
        for key in ("summary","level","prestige","ratio","remaining"):
            data.pop(key,None)
    return data


async def card_data(store,user,owner,detail,name,brand,draft=None):
    return await store.read(lambda c:snapshot(c,store.g,str(user),owner,detail,name,brand,draft))


def reward_text(reward,book):
    parts = []
    if reward["title"]:
        parts.append(book["titles"][reward["title"]]["en"])
    if reward["item"]:
        parts.append(book["items"][reward["item"]].name)
    if reward["xp"]:
        parts.append(f"{reward['xp']} XP")
    if reward["coins"]:
        parts.append(f"{reward['coins']} 通貨")
    return " ・ ".join(parts) or "なし"


def milestone(book,key):
    metric,goal,_ = book["rules"][key]
    if key in book["targets"]:
        goal = book["targets"][key]//(3600 if metric=="voice" else 1)
    return metric,goal


def requirement(code,book):
    t = book["titles"][code]
    key = t["requirement"]
    routes = [condition(*book["rules"][k][:2]) for k,(_,_,reward) in book["rules"].items()
              if reward["title"]==code]
    match t["source"]:
        case "achievement":
            if code not in book["rules"]:
                routes.append(condition(*book["rules"][key][:2]))
        case "purchase":
            routes.append(book["items"][key].name+" 購入")
        case "season":
            reward = book["season_titles"].get(code)
            routes.append(key+" "+(reward or "シーズン（配布未開始）"))
        case other:
            routes.append(condition(other,int(key)))
    return " / ".join(dict.fromkeys(routes))[:300] or "現在は配布終了"
