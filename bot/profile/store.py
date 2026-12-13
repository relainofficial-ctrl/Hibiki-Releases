import json
import re
import time

from bot.activity.model import local
from bot.economy.model import SCALE
from bot.economy.store import config as economy_config, post, wallet
from bot.growth.model import UNIT
from bot.growth.store import credit, load
from bot.shop.model import ASSETS, require
from bot.shop.store import Shop, catalogue, holdings, own, version
from .model import LIST_MODES, CONFIG, DEFAULTS, FIELDS, SLOTS, TABLES, seed


def config(c,g):
    rev,data = c.execute("SELECT revision,data FROM profile_config WHERE guild=?",(g,)).fetchone()
    return rev,json.loads(data)


def rules(c,g):
    return {key:(metric,goal,json.loads(reward)) for key,metric,goal,reward in
            c.execute("SELECT code,metric,goal,reward FROM achievement_master WHERE guild=? ORDER BY rowid",(g,))}


def titles(c,g):
    return {code:dict(en=en,ja=ja,description=desc,rarity=r,color=color,source=src,requirement=req)
            for code,en,ja,desc,r,color,src,req in c.execute(
                "SELECT code,en,ja,description,rarity,color,source,requirement FROM title_master WHERE guild=? ORDER BY rowid",(g,))}


def prefs(c,g,m):
    row = c.execute("SELECT revision,data FROM profiles WHERE guild=? AND member=?",(g,m)).fetchone()
    result = {**DEFAULTS,**(json.loads(row[1]) if row else {})}
    result["revision"] = row[0] if row else 0
    for key,table in TABLES.items():
        selected = c.execute(f"SELECT code FROM {table} WHERE guild=? AND member=?",(g,m)).fetchone()
        result[key] = selected[0] if selected else ""
    equipped = dict(c.execute("SELECT category,code FROM equipment WHERE guild=? AND member=?",(g,m)))
    result.update({slot:equipped.get(slot,"") for slot in SLOTS})
    return result


def facts(c,g,m,items):
    args = g,m
    def scalar(sql):
        return c.execute(sql,args).fetchone()[0]
    messages,active,seconds,days = c.execute("""SELECT coalesce(sum(eligible),0),coalesce(sum(active),0),
        coalesce(sum(seconds),0),count(DISTINCT CASE WHEN messages>0 OR seconds>0 THEN (hour_utc+32400)/86400 END)
        FROM activity_hours WHERE guild=? AND member=?""",args).fetchone()
    player = load(c,g,m)
    seen = dict(c.execute("SELECT code,rarity FROM discovery_rarity WHERE guild=? AND member=?",args))
    rarities = set(seen.values()) | {r[0] for r in c.execute(
        "SELECT DISTINCT rarity FROM drop_history WHERE guild=? AND member=?",args)}
    _,cfg,pools = version(c,g)
    pool = {code for n,group in enumerate(pools) if cfg["weights"][n] for code in group}
    accessible = {x.code for x in items.values() if not x.retired and not x.limited and
                  ((x.selling and x.shop in ("regular","daily")) or
                   (x.code in pool and cfg["cap"] and (cfg["message"] or cfg["voice"])))}
    return dict(messages=messages,voice=active,seconds=seconds,days=days,level=100 if player.prestige else player.level,
                prestige=player.prestige,earned=wallet(c,g,m).earned,found=len(seen),
                complete=len(accessible.intersection(seen)),available=len(accessible),
                daily=scalar("SELECT count(*) FROM daily_receipts WHERE guild=? AND member=?"),
                orders=scalar("SELECT count(*) FROM shop_orders WHERE guild=? AND member=?"),
                drop=scalar("SELECT count(*) FROM drop_history WHERE guild=? AND member=?"),
                missions=scalar("""SELECT count(*) FROM mission_completions d JOIN mission_periods p ON p.id=d.period
                    JOIN mission_assignments a ON a.period=d.period AND a.slot=d.slot
                    WHERE p.guild=? AND p.member=? AND a.metric!='bonus'"""),
                **{f"rare{n}":int(n in rarities) for n in range(2,6)})


def grant(c,g,m,key,reward,target,now):
    if reward["xp"]:
        enabled = c.execute("SELECT enabled FROM xp_config WHERE guild=?",(g,)).fetchone()
        require(not enabled or enabled[0],"経験値システム停止中")
    if reward["coins"]:
        require(economy_config(c,g).enabled,"経済システム停止中")
    ref = f"achievement:{g}:{m}:{key}"
    c.execute("INSERT INTO achievement_history VALUES(?,?,?,?,?)",(g,m,key,now,str(target)))
    c.execute("INSERT INTO achievement_rewards VALUES(?,?,?,?,?)",(g,m,key,ref,json.dumps(reward)))
    if reward["xp"]:
        season = local(now).strftime("%Y-%m")
        c.execute("""INSERT INTO xp_ledger(event,guild,member,stamp,season,kind,amount,rate,state)
            VALUES(?,?,?,?,?,'achievement',1,?,'pending')""",(ref,g,m,now,season,reward["xp"]))
        credit(c,g,m,ref,season,reward["xp"]*UNIT)
    if reward["coins"]:
        receipt = post(c,g,m,ref,"credit","achievement",reward["coins"]*SCALE,now)
        require(not receipt.duplicate,"報酬IDが重複しています。")
    if reward["item"]:
        own(c,g,m,reward["item"],now,"achievement")


def evaluate(c,g,m):
    cfg = config(c,g)[1]
    master,items = rules(c,g),catalogue(c,g)
    now = int(time.time())
    done = dict(c.execute("SELECT code,stamp FROM achievement_history WHERE guild=? AND member=?",(g,m)))
    new,unlocked = [],[]
    # Each productive pass permanently completes at least one distinct rule.
    for _ in range(len(master)+1):
        values = facts(c,g,m,items)
        changed = False
        for key,(metric,goal,reward) in master.items():
            target = values["available"] if metric=="complete" else goal*(3600 if metric=="voice" else 1)
            amount = values[metric]
            if key in done:
                continue
            c.execute("""INSERT INTO achievement_progress VALUES(?,?,?,?,?)
                ON CONFLICT(guild,member,code) DO UPDATE SET amount=excluded.amount,target=excluded.target
                WHERE amount!=excluded.amount OR target!=excluded.target""",(g,m,key,str(amount),str(target)))
            if cfg["achievements"] and target and amount>=target:
                grant(c,g,m,key,reward,target,now)
                done[key] = now
                new.append(key)
                changed = True
        if not changed:
            break
    if cfg["titles"]:
        awards = {json.loads(r[0])["title"] for r in c.execute(
            "SELECT reward FROM achievement_rewards WHERE guild=? AND member=?",(g,m))}
        for code,t in titles(c,g).items():
            src,req = t["source"],t["requirement"]
            if (code in awards or (src=="achievement" and code not in master and req in done)
                    or (src in ("prestige","found","orders") and values[src]>=int(req))
                    or (src=="purchase" and c.execute(
                        "SELECT 1 FROM shop_orders WHERE guild=? AND member=? AND code=?",(g,m,req)).fetchone())):
                if c.execute("INSERT OR IGNORE INTO owned_titles VALUES(?,?,?,?)",(g,m,code,now)).rowcount:
                    unlocked.append(code)
    c.execute("DELETE FROM achievement_queue WHERE guild=? AND member=?",(g,m))
    return new,unlocked


def library(c,g,m):
    return dict(cfg=config(c,g)[1],prefs=prefs(c,g,m),rules=rules(c,g),titles=titles(c,g),
        season_titles={k:(f"入賞 {n}位" if t.startswith("p") else f"{n:,} XP") for k,t,n in c.execute(
            "SELECT title,tier,threshold FROM season_rewards WHERE guild=? AND title IS NOT NULL",(g,))},
        items=catalogue(c,g),owned=holdings(c,g,m),
        progress={k:(int(a),int(t)) for k,a,t in c.execute(
            "SELECT code,amount,target FROM achievement_progress WHERE guild=? AND member=?",(g,m))},
        done=dict(c.execute("SELECT code,stamp FROM achievement_history WHERE guild=? AND member=?",(g,m))),
        targets={k:int(v) for k,v in c.execute("SELECT code,target FROM achievement_history WHERE guild=? AND member=?",(g,m))},
        received={k:json.loads(v) for k,v in c.execute(
            "SELECT code,reward FROM achievement_rewards WHERE guild=? AND member=?",(g,m))},
        unlocked=dict(c.execute("SELECT code,stamp FROM owned_titles WHERE guild=? AND member=?",(g,m))))


def validate(c,g,m,draft,old):
    cfg = config(c,g)[1]
    require(draft["revision"]==old["revision"],"設定が更新されました。画面を開き直してください。")
    require(len(draft["bio"])<=90 and set(draft["fields"])<=set(FIELDS),"表示内容を確認してください。")
    require(draft["list_mode"] in LIST_MODES,"一覧形式を確認してください。")
    require(draft["language"] in ("ja","en"),"言語を確認してください。")
    for key,source in (("title","owned_titles"),("favorite","achievement_history")):
        feature = "titles" if key=="title" else "achievements"
        require(cfg[feature] or draft[key]==old[key],"機能停止中です。")
        if draft[key]:
            require(c.execute(f"SELECT 1 FROM {source} WHERE guild=? AND member=? AND code=?",
                              (g,m,draft[key])).fetchone(),"未獲得です。")
    for slot in (*SLOTS,"jewel"):
        if draft[slot]:
            require(c.execute("""SELECT 1 FROM inventory JOIN item_master USING(guild,code)
                WHERE guild=? AND member=? AND code=? AND qty>0 AND category=?""",
                (g,m,draft[slot],"collection" if slot=="jewel" else slot)).fetchone(),"未所持または種別が違います。")


class Profiles(Shop):
    async def initialize(self,now=None):
        await super().initialize(now)
        def init(c):
            c.execute("INSERT OR IGNORE INTO profile_config(guild,revision,data) VALUES(?,1,?)",
                      (self.g,json.dumps(CONFIG)))
            seed(c,self.g)
        await self.tx(init)

    async def process(self,user=None):
        g = self.g
        def batch(c):
            members = [str(user)] if user is not None else [r[0] for r in c.execute(
                "SELECT member FROM achievement_queue WHERE guild=? ORDER BY rowid LIMIT 20",(g,))]
            changes = {}
            for m in members:
                c.execute("SAVEPOINT awards")
                try:
                    changes[m] = evaluate(c,g,m)
                except Exception as exc:
                    c.execute("ROLLBACK TO awards")
                    c.execute("INSERT OR REPLACE INTO achievement_queue VALUES(?,?,?)",(g,m,type(exc).__name__))
                finally:
                    c.execute("RELEASE awards")
            return changes
        return await self.tx(batch)

    async def library(self,user):
        return await self.read(lambda c:library(c,self.g,str(user)))

    async def preferences(self,user):
        return await self.read(lambda c:prefs(c,self.g,str(user)))

    async def update(self,user,base,changes):
        g,m = self.g,str(user)
        def write(c):
            old = prefs(c,g,m)
            require(old==base,"設定または装備が変わりました。開き直してください。")
            require(set(changes)<=set(old)-{"revision"},"無効な設定です。")
            draft = {**old,**changes}
            validate(c,g,m,draft,old)
            for key,table in TABLES.items():
                if key in changes:
                    c.execute(f"DELETE FROM {table} WHERE guild=? AND member=?",(g,m))
                    if draft[key]:
                        c.execute(f"INSERT INTO {table} VALUES(?,?,?)",(g,m,draft[key]))
            for slot in SLOTS:
                if slot in changes:
                    c.execute("DELETE FROM equipment WHERE guild=? AND member=? AND category=?",(g,m,slot))
                    if draft[slot]:
                        c.execute("INSERT INTO equipment VALUES(?,?,?,?)",(g,m,slot,draft[slot]))
            data = {k:draft[k] for k in DEFAULTS}
            c.execute("INSERT OR REPLACE INTO profiles VALUES(?,?,?,?)",(g,m,old["revision"]+1,json.dumps(data)))
        await self.tx(write)

    async def settings(self):
        return await self.read(lambda c:config(c,self.g))

    async def configure(self,revision,*,cfg=None,rule=None,title=None):
        g = self.g
        def write(c):
            rev,previous = config(c,g)
            require(rev==revision,"設定が変更されました。")
            data = cfg if cfg is not None else previous
            require(re.fullmatch("#[0-9a-fA-F]{6}",data["color"]),"色は #RRGGBB です。")
            items = catalogue(c,g)
            for key in SLOTS:
                asset = data[key]
                require(not asset or any(x.asset==asset and x.category==key and not x.retired
                    and (ASSETS/(asset+".png")).exists() for x in items.values()),"素材IDを確認してください。")
            if rule:
                key,goal,reward = rule
                metric = rules(c,g)[key][0]
                require(1<=goal<=10**9 and (metric!="level" or goal<=100)
                        and (metric!="complete" and not metric.startswith("rare") or goal==1),"条件値が無効です。")
                require(0<=reward["xp"]<=100 and 0<=reward["coins"]<=50,"1件100 XP・50通貨までです。")
                require(not reward["title"] or reward["title"] in titles(c,g),"称号IDが無効です。")
                item = items.get(reward["item"])
                require(not c.execute("SELECT 1 FROM season_assets WHERE guild=? AND code=? AND purpose!='sale'",
                                      (g,reward["item"])).fetchone(),"限定報酬は指定できません。")
                require(not c.execute("SELECT 1 FROM title_master WHERE guild=? AND code=? AND source='season'",
                                      (g,reward["title"])).fetchone(),"限定称号は指定できません。")
                require(not reward["item"] or (item and not item.retired and item.category in (*SLOTS,"collection")),
                        "報酬アイテムを確認してください。")
                c.execute("UPDATE achievement_master SET goal=?,reward=? WHERE guild=? AND code=?",
                          (goal,json.dumps(reward),g,key))
            if title:
                key,en,ja,desc,r,color,source,req = title
                require(not re.match(r"s\d{6}_",key),"シーズン予約IDです。")
                require(re.fullmatch("[a-z0-9_-]{1,32}",key) and key not in titles(c,g)
                        and 0<len(en)<=36 and 0<len(ja)<=30 and 0<len(desc)<=90 and 0<=r<6
                        and re.fullmatch("#[0-9a-fA-F]{6}",color),"名称・ID・色・レアリティを確認してください。")
                require((source=="achievement" and req in rules(c,g)) or (source=="purchase" and req in items)
                        or (source in ("prestige","found","orders") and req.isdecimal() and 0<int(req)<=10**9)
                        or (source=="season" and re.fullmatch(r"[0-9]{4}-(0[1-9]|1[0-2])",req)),
                        "称号条件を確認してください。")
                c.execute("INSERT INTO title_master VALUES(?,?,?,?,?,?,?,?,?)",(g,*title))
            c.execute("UPDATE profile_config SET revision=revision+1,data=? WHERE guild=?",(json.dumps(data),g))
            c.execute("INSERT OR IGNORE INTO achievement_queue(guild,member) SELECT * FROM achievement_members WHERE guild=?",(g,))
        await self.tx(write)

    async def error(self,exc):
        await self.tx(lambda c:c.execute("UPDATE profile_config SET errors=errors+1,last_error=? WHERE guild=?",
                                         (type(exc).__name__,self.g)).rowcount)
