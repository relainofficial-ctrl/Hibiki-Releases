from collections import Counter,defaultdict
from dataclasses import dataclass,field
from statistics import median
from time import time

from bot.activity.model import local,period_start
from bot.economy.views import SOURCES
from bot.shop.model import RARITIES
from .periods import DAY,bucket,comparison

CHARTS = {"activity":"サーバー活動推移","heatmap":"曜日・時間帯","channels":"チャンネル別活動",
          "compare":"投稿・VC比較","levels":"レベル分布","cycles":"転生回数分布",
          "economy":"発行・消費推移","balances":"残高分布","sales":"商品別販売数",
          "missions":"ミッション達成率","rarity":"レアリティ別獲得数","moderation":"検知推移",
          "xp":"経験値発行推移","supply":"通貨残高推移","vc_heat":"VC曜日・時間帯","vc_channels":"VCチャンネル別時間"}
DEFAULT = dict(overview="compare",community="activity",messages="heatmap",vc="vc_heat",growth="levels",
               economy="economy",missions="missions",collection="rarity",moderation="moderation")


def ratio(a,b):
    return 100*a/b if b else None


def fmt(v,suffix=""):
    if v is None:
        return "データ不足"
    return (f"{v:,.1f}" if isinstance(v,float) else f"{v:,}")+suffix


@dataclass
class Report:
    window:object
    k:int
    unit:str
    sections:dict=field(default_factory=lambda:defaultdict(dict))
    charts:dict=field(default_factory=dict)
    previous:dict=field(default_factory=dict)
    changes:dict=field(default_factory=dict)
    tips:list=field(default_factory=list)

    def add(self,section,name,value,unit=""):
        self.sections[section][name]=(value,unit)


class Guard:
    def __init__(self,c,g,k):
        self.k=k
        self.public=set()
        self.money=set()
        for m,coins in c.execute("""SELECT u.user_id,p.public FROM users u
            LEFT JOIN coin_preferences p ON p.guild=u.guild_id AND p.member=u.user_id
            LEFT JOIN season_preferences s ON s.guild=u.guild_id AND s.member=u.user_id
            WHERE u.guild_id=? AND u.stats_public=1 AND coalesce(s.participating,1)=1""",(g,)):
            self.public.add(m)
            if coins:
                self.money.add(m)

    def ok(self,people,money=False):
        ids=set(people)
        hidden=len(ids-(self.money if money else self.public))
        return len(ids)>=self.k and (hidden==0 or hidden>=self.k)

    def safe(self,people,value,money=False):
        return value if self.ok(people,money) else None

    def rate(self,numer,denom,money=False):
        a,b=set(numer),set(denom)
        a &= b
        if not self.ok(b,money) or (a and not self.ok(a,money)) or (b-a and not self.ok(b-a,money)):
            return None
        return ratio(len(a),len(b))


def query_report(c,g,w,unit,guard,started):
    out=Report(w,guard.k,unit)
    a,b=w.start,w.end
    def q(sql,*args):
        return c.execute(sql,(g,*args))
    def rows(table,fields,ts="stamp",extra=""):
        return q(f"SELECT {fields} FROM {table} WHERE guild=? AND {ts}>=? AND {ts}<? "+extra,a,b)
    def ids(table,ts="stamp",extra=""):
        return {m for m, in rows(table,"DISTINCT member",ts,extra)}
    def add(name,value,unit=""):
        out.add(section,name,value,unit)
    def breakdown(title,totals,groups,money=False,scale=1):
        if not totals:
            add(title,None)
        return {key:guard.safe(groups[key],value*scale,money) for key,value in totals.items()}
    def expose(title,values,unit=""):
        if not values:
            add(title,None)
        for key,v in values.items():
            add(title+" "+str(key),v,unit)
    def distribute(title,pairs,money=False):
        counts=Counter()
        groups=defaultdict(set)
        for m,key in pairs:
            counts[key]+=1
            groups[key].add(m)
        result=breakdown(title,counts,groups,money)
        expose(title,result,"人")
        return result

    stamps={}
    def tick(t):
        if t not in stamps:
            stamps[t]=bucket(t,unit)
        return stamps[t]
    activity=defaultdict(set)
    time_people=defaultdict(set)
    heat_people=defaultdict(set)
    channel_people=defaultdict(set)
    trend=Counter()
    heat=Counter()
    channels=Counter()
    users=set()
    voice=set()
    active=set()
    valid_people,invalid_people,vc_people=set(),set(),set()
    eligible=0
    for m,ch,h,msg,valid,seconds,vc in rows("activity_hours","member,channel,hour_utc,messages,eligible,seconds,active","hour_utc"):
        key=tick(h)
        if h not in activity:
            dt=local(h)
            activity[h]=(dt.weekday(),dt.hour)
        if valid+vc:
            active.add(m)
            time_people[key].add(m)
        if valid:
            valid_people.add(m)
        if msg>valid:
            invalid_people.add(m)
        if vc:
            vc_people.add(m)
        eligible+=valid
        for mode,value in enumerate((msg,seconds,vc)):
            if not value:
                continue
            (users if mode==0 else voice).add(m)
            trend[mode,key]+=value
            time_people[mode,key].add(m)
            if mode<2:
                cell=(mode,activity[h])
                heat[cell]+=value
                heat_people[cell].add(m)
                channels[mode,ch]+=value
                channel_people[mode,ch].add(m)
    def series(mode,scale):
        return {key:guard.safe(time_people[i,key],n*scale) for (i,key),n in sorted(trend.items()) if i==mode}
    msg=guard.safe(users,sum(n for (i,_),n in trend.items() if i==0))
    seconds=guard.safe(voice,sum(n for (i,_),n in trend.items() if i==1))
    valid_vc=guard.safe(vc_people,sum(n for (i,_),n in trend.items() if i==2))
    count=guard.safe(active,len(active))
    out.charts["activity"]={"活動者":{key:guard.safe(group,len(group)) for key,group in sorted(time_people.items(),key=lambda x:str(x[0])) if isinstance(key,str)}}
    out.charts["compare"]={"投稿 件":series(0,1),"VC 時間":series(1,1/3600)}
    for i,section in enumerate(("messages","vc")):
        scale=1 if not i else 1/3600
        suffix="件" if not i else "時間"
        if not i:
            add("総投稿",msg,"件")
            split=msg is not None and all(not group or guard.ok(group) for group in (valid_people,invalid_people))
            add("有効投稿",eligible if split else None,"件")
            add("無効投稿",msg-eligible if split else None,"件")
            add("投稿者",guard.safe(users,len(users)),"人")
        else:
            add("総VC",seconds/3600 if seconds is not None else None,"時間")
            add("有効VC",valid_vc/3600 if valid_vc is not None else None,"時間")
            add("VC参加者",guard.safe(voice,len(voice)),"人")
            add("参加者平均",seconds/len(voice)/60 if seconds is not None else None,"分")
            peak=q("SELECT max(peak) FROM analytics_days WHERE guild=? AND day>=? AND day<?",a,b).fetchone()[0]
            add("観測最大同時参加",guard.safe(voice,peak),"人")
        totals={ch:guard.safe(channel_people[j,ch],v*scale) for (j,ch),v in channels.items() if j==i}
        out.charts["channels" if not i else "vc_channels"]={suffix:totals}
        expose("チャンネル",{f"<#{k}>":v for k,v in totals.items()},suffix)
        cells={cell:guard.safe(heat_people[j,cell],v*scale) for (j,cell),v in heat.items() if j==i}
        out.charts["heatmap" if not i else "vc_heat"]={suffix:cells}
        for n,length in enumerate((7,24)):
            for idx in range(length):
                keys=[k for k in heat if k[0]==i and k[1][n]==idx]
                people=set().union(*(heat_people[k] for k in keys))
                name="月火水木金土日"[idx]+"曜" if not n else f"{idx:02}時"
                add(name,guard.safe(people,sum(heat[k] for k in keys)*scale),suffix)

    section="community"
    sample=q("SELECT max(day) FROM analytics_days WHERE guild=? AND day>=? AND day<?",a,b).fetchone()[0]
    roster=dict(q("SELECT member,first_join FROM analytics_presence WHERE guild=? AND day=?",sample))
    observed=q("SELECT count(*) FROM analytics_days WHERE guild=? AND day>=? AND day<?",a,b).fetchone()[0]
    monitored=bool(started and (w.total or (started<=a and observed==w.days)) and sample is not None)
    population=guard.safe(roster,len(roster)) if sample==b-DAY else None
    add("総メンバー",population,"人")
    newcomers=ids("membership_events",extra="AND joined=1")
    for action,label in ((1,"新規参加"),(0,"退出")):
        members=ids("membership_events",extra=f"AND joined={action}")
        add(label,guard.safe(members,len(members)) if monitored else None,"人")
    add("有効活動者",count,"人")
    add("アクティブ率",guard.rate(active,roster) if monitored else None,"%")
    prev=set() if w.total else {r[0] for r in q("""SELECT DISTINCT member FROM activity_hours
        WHERE guild=? AND hour_utc>=? AND hour_utc<? AND eligible+active>0""",w.previous.start,a)}
    add("継続活動率",guard.rate(active,prev),"%")
    add("新規定着率",guard.rate(roster,newcomers) if monitored else None,"%")

    section="growth"
    current=a<=time()<b
    levels={m:(lvl,int(p)) for m,lvl,p in q("SELECT member,level,prestige FROM xp_players WHERE guild=?")} if current else {}
    add("平均レベル（現在）",guard.safe(levels,sum(v[0] for v in levels.values())/max(1,len(levels))))
    out.charts["levels"]={"人数":distribute("Lv.",[(m,f"{(v[0]-1)//10*10+1}–{(v[0]-1)//10*10+10}") for m,v in levels.items()])}
    out.charts["cycles"]={"人数":distribute("転生",[(m,str(v[1]) if v[1]<10 else "10+") for m,v in levels.items()])}
    xp=Counter()
    earners=defaultdict(set)
    for m,t,n in rows("xp_ledger","member,processed,units","processed","AND state='done'"):
        xp[tick(t)]+=int(n)
        earners[tick(t)].add(m)
    xpchart=breakdown("XP発行",xp,earners,scale=1/60)
    out.charts["xp"]={"XP":dict(sorted(xpchart.items()))}
    add("発行XP",guard.safe(set().union(*earners.values()),sum(xp.values())/60))
    expose("XP",dict(sorted(xpchart.items())))
    firsts=dict(q("""SELECT member,min(processed) FROM xp_ledger WHERE guild=? AND state='done'
        AND units!='0' GROUP BY member"""))
    lengths={m:(t-firsts[m])/DAY for m,t in rows("xp_history","member,stamp",extra="AND first_cycle='1'")
             if m in firsts and firsts[m]<=t}
    add("初転生までの平均",guard.safe(lengths,sum(lengths.values())/max(1,len(lengths))),"日")
    seasons=list(q("SELECT season,end FROM seasons WHERE guild=? AND enabled=1 AND start<? AND end>? ORDER BY start",b,a))
    if not seasons:
        add("シーズン参加率",None)
        add("到達率",None)
    for key,end in seasons:
        points={m:int(n) for m,n in q("SELECT member,units FROM xp_scores WHERE guild=? AND season=?",key) if int(n)}
        group={m for m, in q("SELECT member FROM analytics_presence WHERE guild=? AND day=?",min(end-DAY,sample or 0))}
        add(key+" 参加率",guard.rate(points,group),"%")
        for threshold, in q("SELECT threshold FROM season_rewards WHERE guild=? AND season=? AND tier LIKE 'a%'",key):
            add(f"{key} {threshold:,}XP",guard.rate({m for m,n in points.items() if n>=threshold*60},points),"%")

    section="economy"
    movements=[Counter(),Counter()]
    parties=[defaultdict(set),defaultdict(set)]
    buckets=[Counter(),Counter()]
    traders=[defaultdict(set),defaultdict(set)]
    months=Counter()
    month_people=defaultdict(set)
    owners=[set(),set()]
    issue_dates=set()
    balances=Counter()
    for m,t,d,source,value in q("SELECT member,stamp,direction,source,amount FROM coin_transactions WHERE guild=? AND stamp<?",b):
        n=int(value)
        if not n:
            continue
        i=int(d=="debit")
        balances[m]+=(-n if i else n)
        if t<a:
            continue
        owners[i].add(m)
        if not i:
            issue_dates.add((t+32400)//DAY)
        movements[i][source]+=n
        parties[i][source].add(m)
        buckets[i][tick(t)]+=n
        traders[i][tick(t)].add(m)
        month=tick(t)[:7] if unit!="week" else bucket(t,"month")
        months[month]+=(-n if i else n)
        month_people[month].add(m)
    total=sum(balances.values())
    safe_total=guard.safe(balances,total,True)
    add("総流通量",safe_total)
    add("平均残高",guard.safe(balances,total/max(1,len(balances)),True))
    add("中央値残高",guard.safe(balances,median(balances.values()) if balances else None,True))
    out.charts["balances"]={"人数":distribute("残高",[(m,"0" if not v else "1–999" if v<1000 else
        "1千–1万未満" if v<10000 else "1万–5万未満" if v<50000 else "5万以上") for m,v in balances.items()],True)}
    flows={}
    amounts=[]
    for j,name in enumerate(("発行","消費")):
        amount=guard.safe(owners[j],sum(movements[j].values()),True)
        amounts.append(amount)
        add(name+"量",amount)
        flows[name]=dict(sorted(breakdown(name,buckets[j],traders[j],True).items()))
        for src,v in movements[j].items():
            add(name+" "+SOURCES.get(src,src),guard.safe(parties[j][src],v,True))
    issued,spent=amounts
    net=issued-spent if None not in amounts else None
    consumption=ratio(spent,issued) if net is not None else None
    add("純増加",net)
    add("消費率",consumption,"%")
    expose("月間純増",breakdown("月間純増",months,month_people,True))
    out.charts["economy"]=flows
    stock={}
    running=total
    for key in sorted(buckets[0].keys()|buckets[1].keys(),reverse=True):
        if guard.ok(traders[0][key]|traders[1][key],True):
            stock[key]=safe_total if running==total else guard.safe(balances,running,True)
        running-=buckets[0][key]-buckets[1][key]
    out.charts["supply"]={"残高":dict(sorted(stock.items()))}
    bias=None
    if issued:
        main=max(movements[0],key=movements[0].get)
        bias=guard.safe(parties[0][main],ratio(movements[0][main],issued),True)
        if bias is not None:
            add("最大発行元 "+SOURCES.get(main,main),bias,"%")
    sales=Counter()
    buyers=defaultdict(set)
    monthly=set()
    for m,code in rows("shop_orders","member,code"):
        sales[code]+=1
        buyers[code].add(m)
        if code.startswith("s") and "_shop" in code:
            monthly.add(m)
    customers=set().union(*buyers.values())
    add("購入率",guard.rate(customers,roster,True) if monitored else None,"%")
    add("月替わり購入率",guard.rate(monthly,roster,True) if monitored else None,"%")
    products=list(q("""SELECT i.code,i.name,p.price*(100-p.discount)/100 FROM item_master i JOIN shop_products p
        USING(guild,code) WHERE i.guild=? AND p.selling=1 AND i.retired=0 AND p.shop!='none'
        AND p.starts<? AND (p.ends=0 OR p.ends>?)""",b,a))
    labels=dict(q("SELECT code,name FROM item_master WHERE guild=?"))
    sold=breakdown("販売数",sales,buyers,True)
    out.charts["sales"]={"個":{labels.get(k,k):v for k,v in sold.items()}}
    expose("販売",{labels.get(k,k):v for k,v in sold.items()},"個")
    day_rate=issued/len(owners[0])/w.days if issued and not w.total else None
    for code,label,price in products:
        add(label+" 獲得目安",price/day_rate if day_rate else None,"日")
    for new,title in [(True,"新規"),(False,"既存")]:
        cohort={m for m,t in roster.items() if t is not None and (t>=a)==new}
        add(title+" 平均購入余力",guard.safe(cohort,sum(balances[m] for m in cohort)/max(1,len(cohort)),True)
            if monitored and not w.total else None)
    broken=Counter()
    import json
    for m,items in rows("salvage_history","member,items"):
        broken[m]+=sum(r[1] for r in json.loads(items))
    add("分解数",guard.safe(broken,sum(broken.values()),True),"個")
    drops=Counter(m for m, in rows("drop_history","member"))
    add("ドロップ数",guard.safe(drops,sum(drops.values())),"個")
    if not w.total and w.days>=28 and len(issue_dates)>=28 and len(owners[0])>=max(20,guard.k) and consumption is not None:
        if consumption<60:
            out.tips.append("消費率が60%未満です。新作や月替わり商品の構成を検討してください。")
        if consumption>110:
            out.tips.append("消費が発行を上回っています。価格と購入余力を確認してください。")
        if bias and bias>70:
            out.tips.append("最大発行元が70%超です。報酬配分を確認してください。")
        if not out.tips:
            out.tips.append("基準内です。推移を継続して確認してください。")
    if not out.tips:
        out.tips.append("調整提案は保留です。28日以上・発行対象20人以上の推移を確認してください。")

    section="missions"
    claims={(m,day) for m,day in rows("daily_receipts","member,day")}
    person_days={(m,local(day).date().isoformat()) for m,day in rows("analytics_presence","member,day","day")}
    daily=None
    if monitored and person_days and all(not subset or guard.ok({m for m,_ in subset}) for subset in
                                        (person_days,claims & person_days,person_days-claims)):
        daily=ratio(len(claims & person_days),len(person_days))
    add("デイリー受取率",daily,"%")
    missions=Counter()
    complete=Counter()
    claimed=0
    assigned=defaultdict(set)
    completed=defaultdict(set)
    unfinished=set()
    unpaid=set()
    done=set()
    paid=set()
    for m,t,d,r in q("""SELECT p.member,p.start,d.stamp,r.stamp FROM mission_periods p
        JOIN mission_assignments a ON a.period=p.id LEFT JOIN mission_completions d USING(period,slot)
        LEFT JOIN mission_rewards r USING(period,slot) WHERE p.guild=? AND p.start>=? AND p.start<?
        AND a.metric!='bonus'""",a,b):
        key=tick(t)
        missions[key]+=1
        assigned[key].add(m)
        if d is not None:
            complete[key]+=1
            done.add(m)
            completed[key].add(m)
            if r is None:
                unpaid.add(m)
        else:
            unfinished.add(m)
        if r is not None:
            claimed+=1
            paid.add(m)
    def guarded_fraction(x,y,n,d):
        return ratio(n,d) if d and all(not group or guard.ok(group) for group in (x,y)) else None
    add("ミッション達成率",guarded_fraction(done,unfinished,sum(complete.values()),sum(missions.values())),"%")
    add("報酬受取率",guarded_fraction(paid,unpaid,claimed,sum(complete.values())),"%")
    out.charts["missions"]={"達成率 %":{key:guarded_fraction(completed[key],assigned[key]-completed[key],complete[key],n) for key,n in sorted(missions.items())}}

    section="collection"
    for label,table,master,ts in (("実績達成率","achievement_history","achievement_master","stamp"),
                                  ("平均収集率","discoveries","item_master","first_at")):
        records=Counter(m for m, in q(f"SELECT member FROM {table} WHERE guild=? AND {ts}<?",b) if m in roster)
        size=q(f"SELECT count(*) FROM {master} WHERE guild=?").fetchone()[0]
        add(label,guard.safe(records,ratio(sum(records.values()),size*len(roster))) if current and guard.ok(roster) else None,"%")
    equipped={m for m, in q("SELECT member FROM equipped_title WHERE guild=?")}
    edited={m for m, in q("""SELECT member FROM equipment WHERE guild=? AND category IN ('frame','theme','background')
        UNION SELECT member FROM favorite_achievement WHERE guild=? UNION SELECT member FROM favorite_collection WHERE guild=?""",g,g)}
    edited.update(m for m,data in q("SELECT member,data FROM profiles WHERE guild=?") if json.loads(data).get("bio"))
    add("称号装備率",guard.rate(equipped,roster) if current else None,"%")
    add("プロフィール変更率",guard.rate(edited|equipped,roster) if current else None,"%")
    rarities=Counter()
    collectors=defaultdict(set)
    if started and (w.total or started<=a):
        for m,r,n in rows("analytics_items","member,rarity,amount"):
            rarities[RARITIES[r]]+=n
            collectors[RARITIES[r]].add(m)
    items=breakdown("取得数",rarities,collectors)
    expose("取得",items,"個")
    out.charts["rarity"]={"個":items}

    section="moderation"
    detections=Counter()
    actors=defaultdict(set)
    kinds=Counter()
    targets=defaultdict(set)
    for m,t,kind in rows("mod_events","actor,detected_at,kind","detected_at"):
        detections[tick(t)]+=1
        kinds[kind]+=1
        if m.isdecimal():
            actors[tick(t)].add(m)
            targets[kind].add(m)
    alerts=guard.safe(set().union(*actors.values()),sum(detections.values()))
    add("検知",alerts,"件")
    from bot.moderation.rules import RULES
    for key,n in kinds.items():
        add(RULES[key][0] if key in RULES else key,guard.safe(targets[key],n),"件")
    out.charts["moderation"]={"件":dict(sorted(breakdown("検知推移",detections,actors).items()))}
    section="overview"
    for category,key in (("community","総メンバー"),("community","有効活動者"),("messages","総投稿"),("messages","有効投稿"),
            ("vc","有効VC"),("economy","発行量"),("economy","消費量"),("economy","純増加"),("moderation","検知")):
        add(key,*out.sections[category][key])
    return out


def compare(c,g,w,unit):
    k,started=c.execute("SELECT minimum,started FROM analytics_config WHERE guild=?",(g,)).fetchone()
    guard=Guard(c,g,k)
    result=query_report(c,g,w,unit,guard,started)
    if not w.total:
        old=query_report(c,g,w.previous,unit,guard,started)
        for section,values in result.sections.items():
            for key,(value,_) in values.items():
                before=old.sections[section].get(key,(None,None))[0]
                if value is not None and before is not None:
                    result.previous[section,key]=before
                result.changes[section,key]=comparison(value,before)
    return result
