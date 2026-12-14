import json
from datetime import timedelta
from dataclasses import astuple

from bot.activity.model import local
from bot.growth.store import score,season_at
from bot.missions.model import GRACE,bounds
from bot.missions.store import Award,config as mission_config,increment,pay
from bot.shop.model import Item,require
from bot.shop.store import Shop,own,persist,stamp
from .art import art
from .model import Season,deadline,defaults,validate,PALETTE,NAMES,TYPES,METRICS
from .ranking import board,places,preferences,public_scores,qualified,scores,visibility


def history(c,g):
    return [Season(*r[1:]) for r in c.execute("SELECT * FROM seasons WHERE guild=? ORDER BY start DESC",(g,))]


def settings(c,g,revision):
    return json.loads(c.execute("SELECT settings FROM season_versions WHERE guild=? AND revision=?",
                                (g,revision)).fetchone()[0])


def notify(c,g,key,kind,body):
    field = {"start":"start_notice","end":"end_notice"}[kind]
    c.execute(f"""INSERT OR IGNORE INTO season_notifications SELECT guild,?,member,?,?
        FROM season_preferences WHERE guild=? AND {field}=1""",(key,kind,body,g))


def register(c,g,s,cfg):
    prefix = "s"+s.key.replace("-","")+"_"
    def create(tag,category,label,rarity,price=0,tint=None):
        code = prefix+tag
        item = Item(code,f"S{s.number:02} {label}",s.name+" ・ "+label,"◇",code,category,rarity,
                    price or 1,0,"limited" if price else "none",starts=s.start if price else 0,
                    ends=s.end if price else 0,selling=bool(price),recyclable=False,season=s.key)
        persist(c,g,item,True)
        c.execute("INSERT INTO season_assets VALUES(?,?,?,?,?)",
                  (g,s.key,code,"sale" if price else tag,art(category,s.number,tint or s.color,tag)))
        return code
    for n,kind in enumerate(("background","theme","frame")):
        create("shop"+str(n),kind,"月彩の"+TYPES[kind],4,cfg["prices"][n])
    def reward(tier,threshold,label,kind,rarity,title=False,tint=None):
        item = create(tier,kind,label,rarity,tint=tint) if kind!="title" else None
        c.execute("INSERT INTO season_rewards VALUES(?,?,?,?,?,?,?)",
                  (g,s.key,tier,threshold,item,prefix+tier if title else None,label))
    for n,(metal,color) in enumerate(zip(("ゴールド","シルバー","ブロンズ"),("#FFD472","#BCCFE0","#E8A778")),1):
        reward(f"p{n}",n,metal+"フレーム","frame",6-n,True,color)
    reward("p10",10,"上位入賞"+TYPES[cfg["top"]],cfg["top"],3)
    for n,(goal,kind) in enumerate(zip(cfg["goals"],cfg["items"])):
        label = "シーズンマスター" if kind=="title" else (
            "参加" if n==0 else "特別" if n==5 else "限定")+TYPES[kind]
        reward(f"a{n}",goal,label,kind,min(5,n+1),kind=="title")


def open_month(c,g,start,number,now):
    key = season_at(start)
    end = bounds("month",start)[1]
    rev,effective = c.execute("""SELECT revision,effective FROM season_versions
        WHERE guild=? AND effective<=? ORDER BY revision DESC LIMIT 1""",(g,start)).fetchone()
    cfg = settings(c,g,rev)
    index = local(start).month-1
    name = (cfg["name"] if effective==start else "") or NAMES[index]
    color = (cfg["color"] if effective==start else "") or PALETTE[index]
    s = Season(key,number,name,color,start,end,deadline(end),rev,cfg["enabled"],"open","")
    c.execute("INSERT INTO seasons VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",(g,*astuple(s)))
    if s.enabled:
        register(c,g,s,cfg)
        if now<end:
            notify(c,g,key,"start",f"S{number:02} {name} が始まりました。ランキングからシーズンを確認できます。")


def recover(c,g,now):
    # Explicit claims only. Unclaimed, expired missions never turn into automatic awards.
    rows = c.execute("""SELECT rowid,member,period,slot,requested,earned FROM deferred_missions
                        WHERE guild=? ORDER BY rowid LIMIT 100""",(g,)).fetchall()
    for rowid,m,pid,slot,requested,earned in rows:
        c.execute("SAVEPOINT deferred")
        try:
            if pid:
                kind,xp,coins = c.execute("""SELECT kind,xp,coins FROM mission_assignments a
                    JOIN mission_periods p ON p.id=a.period WHERE p.guild=? AND p.member=? AND p.id=? AND a.slot=?""",
                    (g,m,pid,slot)).fetchone()
                rid = f"missions:{g}:{m}:{pid}:{slot}"
                if not c.execute("SELECT 1 FROM mission_rewards WHERE reward=?",(rid,)).fetchone():
                    pay(c,g,m,kind,rid,now,earned,xp,coins,Award(),pid,slot)
            else:
                day = local(requested).date()
                rid = f"missions:{g}:{m}:check:{day}"
                old = c.execute("SELECT streak FROM daily_receipts WHERE guild=? AND member=? AND day=?",
                                (g,m,(day-timedelta(days=1)).isoformat())).fetchone()
                if c.execute("INSERT OR IGNORE INTO daily_receipts VALUES(?,?,?,?,?,?)",
                             (g,m,str(day),requested,(old[0] if old else 0)+1,rid)).rowcount:
                    cfg = mission_config(c,g,"check",requested)
                    pay(c,g,m,"check",rid,now,requested,cfg["xp"],cfg["coins"],Award())
                    increment(c,g,m,requested,"check",1)
            c.execute("DELETE FROM deferred_missions WHERE rowid=?",(rowid,))
        except Exception as exc:
            c.execute("ROLLBACK TO deferred")
            c.execute("""UPDATE deferred_missions SET error=?,
                      rowid=(SELECT max(rowid)+1 FROM deferred_missions) WHERE rowid=?""",(type(exc).__name__,rowid))
        finally:
            c.execute("RELEASE deferred")


def blockers(c,g,s):
    reasons = []
    for label,table,field,cond in (
        ("XP","xp_ledger","stamp","state IN ('pending','error')"),
        ("通貨","coin_queue","stamp","state IN ('pending','error')"),
        ("ミッション進捗","mission_inputs","stamp","processed=0"),
        ("ドロップ","drop_events","stamp","processed=0"),
        ("受取保留・障害または機能停止","deferred_missions","earned","1")):
        count = c.execute(f"SELECT count(*) FROM {table} WHERE guild=? AND {field}>=? AND {field}<? AND {cond}",
                          (g,s.start,s.end)).fetchone()[0]
        if count:
            reasons.append(f"{label} {count}件")
    return " ・ ".join(reasons)


def pending_reviews(c,g,s):
    # Take a single cut of the achievement queue once the other ledgers are drained.
    # Later activity in the new month cannot keep an older season open forever.
    if c.execute("INSERT OR IGNORE INTO season_review VALUES(?,?,'')",(g,s.key)).rowcount:
        c.execute("""INSERT INTO season_review SELECT guild,?,member FROM achievement_queue
                     WHERE guild=?""",(s.key,g))
    pending,errors = c.execute("""SELECT count(*),count(q.error) FROM season_review r
        JOIN achievement_queue q USING(guild,member) WHERE r.guild=? AND r.season=?""",(g,s.key)).fetchone()
    return f"実績判定待ち {pending}件（エラー {errors}件）" if pending else ""


def freeze(c,g,s,now):
    cfg = settings(c,g,s.revision)
    visible = visibility(c,g)
    data = scores(c,g,s,now)
    for key in METRICS:
        values = public_scores(data,key,visible)
        c.executemany("INSERT INTO season_snapshot VALUES(?,?,?,?,?,?,?)",
            [(g,s.key,key,m,str(values[m]),data[key][1],p) for m,p in places(values).items()])
    ranks = qualified(data,visible,cfg)
    for m,units in data["xp_month"][0].items():
        place = ranks.get(m)
        c.execute("INSERT INTO season_eligibility VALUES(?,?,?,?,?,?,?)",
                  (g,s.key,m,m in visible,data["days"][0].get(m,0),str(units),place))
        tiers = [f"a{n}" for n,threshold in enumerate(cfg["goals"]) if units>=threshold*60]
        if place and place<=10:
            tiers.append(f"p{place}" if place<=3 else "p10")
        c.executemany("INSERT INTO season_queue(guild,season,member,tier) VALUES(?,?,?,?)",
                      [(g,s.key,m,t) for t in tiers])
    c.execute("INSERT INTO season_final VALUES(?,?,?,?)",(g,s.key,now,len(ranks)))
    c.execute("UPDATE seasons SET state='final',reason='' WHERE guild=? AND season=?",(g,s.key))


def settle(c,g,now):
    recover(c,g,now)
    waiting = False
    for s in reversed(history(c,g)):
        if s.end>now or s.state=="final":
            continue
        if not s.enabled:
            c.execute("UPDATE seasons SET state='final',reason='開催なし' WHERE guild=? AND season=?",(g,s.key))
            continue
        if s.state=="open":
            notify(c,g,s.key,"end",f"{s.key} {s.name} が終了しました。報酬受取の猶予期間を経て順位を確定します。")
        last = c.execute("""SELECT max(p.end) FROM mission_completions d JOIN mission_periods p ON d.period=p.id
            WHERE p.guild=? AND d.stamp>=? AND d.stamp<?""",(g,s.start,s.end)).fetchone()[0]
        limit = max(s.deadline,(last or s.end)+GRACE)
        reason = blockers(c,g,s)
        if waiting:
            reason = "前シーズンの確定待ち ・ "+reason
        if now<limit:
            reason = "受取期限待ち　"+reason
        if not reason:
            reason = pending_reviews(c,g,s)
        if reason:
            c.execute("UPDATE seasons SET state='closing',deadline=?,reason=? WHERE guild=? AND season=?",
                      (limit,reason.strip(),g,s.key))
            waiting = True
        else:
            freeze(c,g,s,now)
            c.execute("DELETE FROM season_review WHERE guild=? AND season=?",(g,s.key))


def deliver(c,g,now,limit):
    rows = c.execute("""SELECT q.id,q.season,q.member,q.tier,r.item,r.title,r.label,s.number,s.color
        FROM season_queue q JOIN season_rewards r USING(guild,season,tier) JOIN seasons s USING(guild,season)
        WHERE q.guild=? AND s.state='final' ORDER BY q.attempts,q.id LIMIT ?""",(g,limit)).fetchall()
    success = 0
    for key,season,m,tier,item,title,label,num,color in rows:
        c.execute("SAVEPOINT dispatch")
        try:
            if c.execute("INSERT OR IGNORE INTO season_deliveries VALUES(?,?,?,?,?)",
                         (g,season,m,tier,now)).rowcount:
                if item:
                    own(c,g,m,item,now,"season")
                if title:
                    en,ja,tint = {"p1":("Gold","金賞","#FFD472"),"p2":("Silver","銀賞","#BCCFE0"),
                        "p3":("Bronze","銅賞","#E8A778"),"a4":("Master","マスター",color)}[tier]
                    c.execute("INSERT OR IGNORE INTO title_master VALUES(?,?,?,?,?,?,?,?,?)",
                        (g,title,f"S{num:02} {en}",f"S{num:02} {ja}",label,5,tint,"season",season))
                    c.execute("INSERT OR IGNORE INTO owned_titles VALUES(?,?,?,?)",(g,m,title,now))
                if preferences(c,g,m)["reward_notice"]:
                    c.execute("""INSERT INTO season_notifications VALUES(?,?,?,'reward',?)
                        ON CONFLICT(guild,season,member,kind) DO UPDATE SET body=body||' ・ '||excluded.body""",
                        (g,season,m,label+("＋称号" if item and title else "")))
            c.execute("DELETE FROM season_queue WHERE id=?",(key,))
            success += 1
        except Exception as exc:
            c.execute("ROLLBACK TO dispatch")
            c.execute("UPDATE season_queue SET attempts=attempts+1,error=? WHERE id=?",(type(exc).__name__,key))
        finally:
            c.execute("RELEASE dispatch")
    return success


class Seasons(Shop):
    async def initialize(self,now=None):
        await super().initialize(now)
        await self.tick(now)

    async def tick(self,now=None):
        t = stamp(now)
        g = self.g
        def advance(c):
            current = bounds("month",t)[0]
            c.execute("INSERT OR IGNORE INTO season_versions VALUES(?,1,?,?,?,?)",
                      (g,current,json.dumps(defaults()),"system",t))
            last = c.execute("SELECT end,number FROM seasons WHERE guild=? ORDER BY number DESC LIMIT 1",(g,)).fetchone()
            start,n = last or (current,0)
            if start<=current:
                open_month(c,g,start,n+1,t)
                return bounds("month",start)[1]<=current
            return False
        while await self.tx(advance):
            pass
        await self.tx(lambda c:settle(c,g,t))

    async def distribute(self,now=None,limit=100):
        return await self.tx(lambda c:deliver(c,self.g,stamp(now),limit))

    async def seasons(self):
        return await self.read(lambda c:history(c,self.g))

    async def schedule(self,revision,cfg,admin,now=None,expected=None):
        validate(cfg)
        t = stamp(now)
        end = bounds("month",t)[1]
        require(not expected or expected==end,"月が変わりました。開き直してください。")
        def write(c):
            latest = c.execute("SELECT max(revision) FROM season_versions WHERE guild=?",(self.g,)).fetchone()[0]
            require(latest==revision,"設定は更新されました。")
            c.execute("INSERT INTO season_versions VALUES(?,?,?,?,?,?)",
                      (self.g,revision+1,end,json.dumps(cfg),str(admin),t))
        await self.tx(write)

    async def prefs(self,user,**fields):
        g,m = self.g,str(user)
        def write(c):
            p = preferences(c,g,m)
            require(fields.keys()<=p.keys(),"設定が無効です。")
            p.update(fields)
            if fields:
                c.execute("INSERT OR REPLACE INTO season_preferences VALUES(?,?,?,?,?,?)",(g,m,*p.values()))
            return p
        return await self.tx(write)

    async def rank(self,user,metric,key=None,page=0,now=None):
        def read(c):
            rows = history(c,self.g)
            s = next((r for r in rows if r.key==key),rows[0])
            return s,board(c,self.g,s,metric,str(user),page,stamp(now))
        return await self.read(read)
