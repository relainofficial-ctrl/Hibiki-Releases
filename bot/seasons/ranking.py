from collections import Counter
from dataclasses import dataclass

from bot.economy.store import config as currency
from bot.growth.model import number, xp_text
from bot.shop.store import catalogue,version
from .model import COINS, METRICS


def preferences(c,g,m):
    row = c.execute("""SELECT participating,start_notice,end_notice,reward_notice
        FROM season_preferences WHERE guild=? AND member=?""",(g,m)).fetchone()
    return dict(zip(("participating","start_notice","end_notice","reward_notice"),map(bool,row or (1,0,0,0))))


def visibility(c,g):
    rows = c.execute("""SELECT u.user_id,coalesce(p.public,0) FROM users u
        LEFT JOIN season_preferences s ON s.guild=u.guild_id AND s.member=u.user_id
        LEFT JOIN coin_preferences p ON p.guild=u.guild_id AND p.member=u.user_id
        WHERE u.guild_id=? AND u.stats_public=1 AND coalesce(s.participating,1)=1""",(g,))
    return {m:bool(coin) for m,coin in rows}


def places(values):
    result = {}
    previous = None
    for n,(member,value) in enumerate(sorted(values.items(),key=lambda p:(-p[1],p[0])),1):
        if previous!=value:
            place = n
            previous = value
        result[member] = place
    return result


def scores(c,g,s,now,metrics=METRICS):
    """Integer units and a shared denominator per metric avoid floating point ties."""
    data = {}
    def query(sql,*values):
        return c.execute(sql,(g,*values))
    for key,(table,col,period) in {
            "xp":("xp_scores","units",""),"xp_month":("xp_scores","units",s.key),
            "prestige":("xp_players","prestige",None),"season":("coin_seasons","earned",s.key),
            "earned":("wallets","earned",None),"balance":("wallets","balance",None)}.items():
        if key in metrics:
            suffix = "" if period is None else " AND season=?"
            rows = query(f"SELECT member,{col} FROM {table} WHERE guild=?"+suffix,*(() if period is None else (period,)))
            data[key] = ({m:int(v) for m,v in rows if int(v)>0},1)
    for monthly,keys in [(False,("messages","vc")),(True,("messages_month","vc_month","days"))]:
        if not set(keys).intersection(metrics):
            continue
        totals = [dict() for _ in keys]
        sql = """SELECT member,sum(eligible),sum(active),
            count(DISTINCT CASE WHEN eligible>0 OR active>0 THEN (hour_utc+32400)/86400 END)
            FROM activity_hours WHERE guild=?"""
        if monthly:
            sql += " AND hour_utc>=? AND hour_utc<?"
        for m,*values in query(sql+" GROUP BY member",*((s.start,s.end) if monthly else ())):
            for dest,value in zip(totals,values):
                if value:
                    dest[m] = value
        data.update({k:(dest,1) for k,dest in zip(keys,totals)})
    if {"achievements","completion"}.intersection(metrics):
        total = query("SELECT count(*) FROM achievement_master WHERE guild=?").fetchone()[0]
        counts = dict(query("SELECT member,count(*) FROM achievement_history WHERE guild=? GROUP BY member"))
        data.update(achievements=(counts,1),completion=(counts,total))
    if {"collection","available","limited"}.intersection(metrics):
        items = catalogue(c,g)
        _,cfg,pools = version(c,g)
        drops = {k for n,group in enumerate(pools) if cfg["weights"][n] and cfg["cap"]
                 and (cfg["message"] or cfg["voice"]) for k in group}
        selling = cfg["enabled"] and currency(c,g).enabled
        targets = {"collection":set(items),"limited":{k for k,x in items.items() if x.season==s.key},
                   "available":{k for k,x in items.items() if k in drops or (selling and x.on_sale(now))}}
        # Daily candidates count throughout their rotation, not just the six displayed today.
        counts = {key:Counter() for key in targets}
        for m,code in query("SELECT member,code FROM discoveries WHERE guild=?"):
            for key,ids in targets.items():
                if code in ids:
                    counts[key][m]+=1
        data.update({k:(counts[k],len(ids)) for k,ids in targets.items()})
    return data


def public_scores(data,key,visible):
    return {m:v for m,v in data[key][0].items() if m in visible and (key not in COINS or visible[m])}


def qualified(data,visible,cfg):
    days = data["days"][0]
    return places({m:v for m,v in public_scores(data,"xp_month",visible).items()
                   if days.get(m,0)>=cfg["days"] and v>=cfg["minimum"]*60})


def format_score(metric,value,denom,unit):
    if metric in COINS:
        return number(value)+" "+unit
    if metric in ("xp","xp_month"):
        return xp_text(value)+" XP"
    if metric in ("collection","available","limited","completion"):
        return f"{100*value/max(1,denom):.2f}%"
    if metric in ("vc","vc_month"):
        return f"{value//3600:,}時間{value//60%60:02}分{value%60:02}秒"
    return number(value)+("日" if metric=="days" else "回" if metric=="prestige" else "件")


@dataclass
class Result:
    rows: list
    mine: int|None
    previous: int|None
    gap: str|None
    pages: int
    page: int


def board(c,g,s,metric,m,page,now):
    visible = visibility(c,g)
    if s.state=="final":
        rows = [(member,int(value),denom,pos) for member,value,denom,pos in c.execute(
            """SELECT member,score,denominator,place FROM season_snapshot WHERE guild=? AND season=?
               AND metric=? ORDER BY place,member""",(g,s.key,metric))
            if member in visible and (metric not in COINS or visible[member])]
    else:
        data = scores(c,g,s,now,[metric])
        values = public_scores(data,metric,visible)
        rows = [(u,values[u],data[metric][1],p) for u,p in places(values).items()]
    mine = previous = gap = None
    unit = currency(c,g).unit
    for index,(uid,v,d,pos) in enumerate(rows):
        if uid!=m:
            continue
        mine = pos
        higher = next((r[1] for r in reversed(rows[:index]) if r[1]>v),None)
        if higher is not None:
            gap = format_score(metric,higher-v,d,unit)
        old = c.execute("""SELECT place FROM season_snapshot WHERE guild=? AND metric=? AND member=?
            AND season=(SELECT max(season) FROM season_final WHERE guild=? AND season<?)""",
            (g,metric,m,g,s.key)).fetchone()
        previous = old[0] if old else None
        break
    pages = max(1,(len(rows)+9)//10)
    page = min(pages-1,max(0,page))
    return Result([(uid,format_score(metric,v,d,unit),pos) for uid,v,d,pos in rows[page*10:page*10+10]],
                  mine,previous,gap,pages,page)
