from collections import Counter
from functools import lru_cache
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
        fields = dict(zip(keys,("sum(eligible)", "sum(active)",
                        "count(DISTINCT CASE WHEN eligible>0 OR active>0 THEN (hour_utc+32400)/86400 END)")))
        selected = [key for key in keys if key in metrics]
        sql = "SELECT member," + ",".join(fields[key] for key in selected) + " FROM activity_hours WHERE guild=?"
        if monthly:
            sql += " AND hour_utc>=? AND hour_utc<?"
        for key in selected:
            data[key] = ({},1)
        for member,*values in query(sql+" GROUP BY member",*((s.start,s.end) if monthly else ())):
            for key,value in zip(selected,values):
                if value:
                    data[key][0][member]=value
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
        targets = {k:v for k,v in targets.items() if k in metrics}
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
    if metric=="completion":
        return f"{value:,}件・{100*value/max(1,denom):.1f}%"
    if metric in ("collection","available","limited"):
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
    own: str|None = None


# SQL text only. Never retain a member's scores or visibility across interactions.

SOURCES = {"xp":("xp_scores","units"), "xp_month":("xp_scores","units"),
           "prestige":("xp_players","prestige"), "earned":("wallets","earned"),
           "balance":("wallets","balance"), "season":("coin_seasons","earned")}


@lru_cache(maxsize=32)
def source(metric, final):
    table,field = ("season_snapshot","score") if final else SOURCES[metric]
    period = " AND r.season=:period" if final or table in ("xp_scores","coin_seasons") else ""
    if final:
        period += " AND r.metric=:metric"
    coin = """ AND EXISTS (SELECT 1 FROM coin_preferences p
        WHERE p.guild=r.guild AND p.member=r.member AND p.public=1)""" if metric in COINS else ""
    return field, f""" FROM {table} r
        WHERE r.guild=:guild {period} AND r.{field}!='0'
        AND EXISTS (SELECT 1 FROM users u WHERE u.guild_id=r.guild AND u.user_id=r.member AND u.stats_public=1)
        AND NOT EXISTS (SELECT 1 FROM season_preferences s
                        WHERE s.guild=r.guild AND s.member=r.member AND s.participating=0){coin}"""


def sql_board(c,g,s,metric,m,page):
    final=s.state=="final"
    col,sql=source(metric,final)
    params=dict(guild=g,period="" if metric=="xp" and not final else s.key,metric=metric,me=m)
    def one(q):
        return c.execute(q,params).fetchone()
    total=one("SELECT count(*)"+sql)[0]
    pages=max(1,(total+9)//10)
    page=min(max(0,page),pages-1)
    start=page*10
    stop=min(total,start+10)
    reverse=total-stop<start
    params.update(offset=total-stop if reverse else start,size=stop-start)
    fields=f"r.member,r.{col},"+("r.denominator,r.place" if final else "1,0")
    order="r.place,r.member" if final else f"length(r.{col}) DESC,r.{col} DESC,r.member"
    if reverse:
        order="r.place DESC,r.member DESC" if final else f"length(r.{col}),r.{col},r.member DESC"
    rows=c.execute("SELECT "+fields+sql+" ORDER BY "+order+" LIMIT :size OFFSET :offset",params).fetchall()
    if reverse:
        rows.reverse()
    own=one("SELECT "+fields+sql+" AND r.member=:me")
    unit=currency(c,g).unit
    def fmt(v,d):
        return format_score(metric,int(v),d,unit)
    def greater(value):
        params["v"]=value
        return sql+f" AND (length(r.{col}),r.{col})>(length(:v),:v)"
    def place(value):
        return 1+one("SELECT count(*)"+greater(value))[0]
    mine=previous=gap=score=None
    if own:
        _,v,d,pos=own
        score=fmt(v,d)
        mine=pos if final else place(v)
        if mine>1:
            row=one(f"SELECT r.{col}"+greater(v)+f" ORDER BY length(r.{col}),r.{col} LIMIT 1")
            if row:
                gap=fmt(int(row[0])-int(v),d)
        params["prior"]=s.key
        old=one("""SELECT place FROM season_snapshot WHERE guild=:guild AND member=:me AND metric=:metric
                 AND season=(SELECT max(season) FROM season_final WHERE guild=:guild AND season<:prior)""")
        previous=old[0] if old else None
    out=[]
    for idx,(uid,v,d,pos) in enumerate(rows):
        if not final:
            if idx==0:
                pos=start+1
                if page:
                    # Only earlier ties can move the first result above the page boundary.
                    params.update(first=uid,v=v)
                    pos-=one("SELECT count(*)"+sql+
                             f" AND length(r.{col})=length(:v) AND r.{col}=:v AND r.member<:first")[0]
            else:
                pos=out[-1][2] if rows[idx-1][1]==v else page*10+idx+1
        out.append((uid,fmt(v,d),pos))
    return Result(out,mine,previous,gap,pages,page,score)


def board(c,g,s,metric,m,page,now):
    if metric not in METRICS:
        raise ValueError("unknown metric")
    if s.state=="final" or metric in SOURCES:
        return sql_board(c,g,s,metric,m,page)
    visible = visibility(c,g)
    data = scores(c,g,s,now,[metric])
    values = public_scores(data,metric,visible)
    pages = max(1,(len(values)+9)//10)
    page = min(pages-1,max(0,page))
    start = page*10
    denom = data[metric][1]
    unit = currency(c,g).unit
    def fmt(v):
        return format_score(metric,v,denom,unit)
    # Only retain the nearest end of the public board for shallow pages.
    from heapq import nsmallest,nlargest
    end=min(start+10,len(values))
    order=lambda uid:(-values[uid],uid)
    if end*5<len(values):
        ids=nsmallest(end,values,key=order)[start:]
    elif (len(values)-start)*5<len(values):
        ids=nlargest(len(values)-start,values,key=order)[::-1][:10]
    else:
        ids=sorted(values,key=order)[start:end]
    rows=[]
    for i,uid in enumerate(ids):
        v=values[uid]
        if not i:
            pos=1+sum(x>v for x in values.values()) if start else 1
        elif v!=values[ids[i-1]]:
            pos=start+i+1
        rows.append((uid,fmt(v),pos))
    mine=previous=gap=own=None
    if m in values:
        val=values[m]
        own=fmt(val)
        mine=1
        higher=None
        for v in values.values():
            if v>val:
                mine+=1
                if higher is None or v<higher:
                    higher=v
        if higher is not None:
            gap=fmt(higher-val)
        old=c.execute("""SELECT place FROM season_snapshot WHERE guild=? AND metric=? AND member=?
            AND season=(SELECT max(season) FROM season_final WHERE guild=? AND season<?)""",
            (g,metric,m,g,s.key)).fetchone()
        previous=old[0] if old else None
    return Result(rows,mine,previous,gap,pages,page,own)
