import json
import random
import re
import time
from dataclasses import replace

from bot.activity.model import local
from bot.economy.model import SCALE
from bot.economy.store import Economy, config, post
from bot.growth.store import load
from .model import Item, initial, require, settings, validate_config


def stamp(now=None):
    return int(time.time()) if now is None else now


def catalogue(c, guild):
    rows = c.execute("""SELECT code,name,description,icon,asset,category,rarity,price,salvage,shop,
        discount,starts,ends,prestige,level,selling,recyclable,droppable,role,season,retired,revision
        FROM item_master JOIN shop_products USING(guild,code) WHERE guild=? ORDER BY item_master.rowid""",
        (guild,))
    return {r[0]: Item(*r) for r in rows}


def persist(c, g, item, generated=False):
    item.validate(generated)
    floor = c.execute("SELECT min(paid) FROM shop_orders WHERE guild=? AND code=?", (g, item.code)).fetchone()[0]
    require(floor is None or item.salvage < floor, "過去の最低購入価格より低い分解額が必要です。")
    if item.role:
        require(not c.execute("SELECT 1 FROM item_master WHERE guild=? AND role=? AND code!=?",
                              (g, item.role, item.code)).fetchone(), "このロールは登録済みです。")
    c.execute("""INSERT INTO item_master VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        ON CONFLICT(guild,code) DO UPDATE SET name=excluded.name,description=excluded.description,
        icon=excluded.icon,asset=excluded.asset,rarity=excluded.rarity,recyclable=excluded.recyclable,
        droppable=excluded.droppable,season=excluded.season,retired=excluded.retired,revision=excluded.revision""",
        (g, item.code, item.name, item.description, item.icon, item.asset, item.category, item.rarity,
         item.recyclable, item.droppable, item.role, item.season, item.retired, item.revision))
    c.execute("INSERT OR REPLACE INTO shop_products VALUES(?,?,?,?,?,?,?,?,?,?,?)",
              (g, item.code, item.shop, item.price, item.discount, item.salvage, item.starts,
               item.ends, item.prestige, item.level, item.selling))


def version(c, g, revision=None):
    if revision is None:
        row = c.execute("SELECT revision,settings,pool FROM shop_versions WHERE guild=? ORDER BY revision DESC LIMIT 1",
                        (g,)).fetchone()
    else:
        row = c.execute("SELECT revision,settings,pool FROM shop_versions WHERE guild=? AND revision=?",
                        (g, revision)).fetchone()
    return row[0], json.loads(row[1]), json.loads(row[2])


def snapshot(c, g, cfg, revision, admin):
    validate_config(cfg)
    items = list(catalogue(c, g).values())
    require(sum(i.shop == "daily" and i.selling and not i.retired for i in items) >= 6,
            "日替わり候補は6件以上必要です。")
    pools = [[i.code for i in items if i.droppable and not i.retired and i.rarity == r] for r in range(6)]
    require(all(pool or not weight for pool, weight in zip(pools, cfg["weights"])),
            "確率が正のレアリティにはドロップ対象が必要です。")
    c.execute("INSERT INTO shop_versions VALUES(?,?,?,?,?,?)",
              (g, revision, json.dumps(cfg), json.dumps(pools), stamp(), str(admin)))


def rotation(c, g, items, now):
    day = local(now).date().isoformat()
    slots = dict(c.execute("SELECT slot,code FROM shop_rotation WHERE guild=? AND day=?", (g, day)))
    candidates = {i.code for i in items.values() if i.shop == "daily" and i.on_sale(now)}
    missing = [n for n in range(6) if slots.get(n) not in candidates]
    if missing:
        choices = sorted(candidates-set(slots.values()))
        for n, code in zip(missing, random.SystemRandom().sample(choices, len(missing))):
            slots[n] = code
            c.execute("INSERT OR REPLACE INTO shop_rotation VALUES(?,?,?,?)", (g, day, n, code))
    return [slots[n] for n in range(6)]


def own(c, g, m, code, now, method):
    args = g, m, code
    c.execute("""INSERT INTO inventory(guild,member,code,qty,updated) VALUES(?,?,?,1,?)
        ON CONFLICT(guild,member,code) DO UPDATE SET qty=qty+1,updated=excluded.updated""", (*args, now))
    c.execute("""INSERT INTO discoveries VALUES(?,?,?,?,?) ON CONFLICT(guild,member,code) DO UPDATE
        SET first_at=excluded.first_at,method=excluded.method WHERE excluded.first_at<first_at""",
        (*args, now, method))


def holdings(c, g, m):
    return {code: (qty, locked, first, method, equipped) for code, qty, locked, first, method, equipped
            in c.execute("""SELECT i.code,i.qty,i.locked,d.first_at,d.method,e.code IS NOT NULL
                FROM inventory i JOIN discoveries d USING(guild,member,code)
                LEFT JOIN equipment e USING(guild,member,code) WHERE i.guild=? AND i.member=?""", (g,m))}


def salvage_plan(c, g, m, single=None):
    items = catalogue(c, g)
    result = []
    for code, (qty, locked, _, _, equipped) in sorted(holdings(c, g, m).items()):
        i = items[code]
        if (single and single != code) or qty < 2 or locked or equipped or not i.recyclable or not i.salvage:
            continue
        if i.role and c.execute("""SELECT 1 FROM role_sync WHERE guild=? AND member=? AND role=?
                                   AND (wanted=1 OR state='pending')""", (g,m,i.role)).fetchone():
            continue
        result.append((code, 1 if single else qty-1, i.salvage, i.revision))
    return result


def queue_role(c, g, m, role, wanted):
    c.execute("""INSERT INTO role_sync VALUES(?,?,?,?,'pending',?,NULL,1)
        ON CONFLICT(guild,member,role) DO UPDATE SET wanted=excluded.wanted,state='pending',
        changed=excluded.changed,error=NULL,revision=revision+1""", (g,m,role,wanted,stamp()))


class Shop:
    def __init__(self, db, guild):
        self.bank = Economy(db, guild)
        self.g = str(guild)
        self.tx = self.bank.tx
        self.read = self.bank.read_snapshot

    async def initialize(self, now=None):
        def write(c):
            if not c.execute("SELECT 1 FROM shop_versions WHERE guild=?", (self.g,)).fetchone():
                for item in initial(stamp(now)):
                    persist(c, self.g, item)
                snapshot(c, self.g, settings(), 1, "system")
                c.execute("UPDATE drop_events SET revision=1 WHERE guild=? AND revision IS NULL", (self.g,))
        await self.tx(write)

    async def config(self):
        return await self.read(lambda c: version(c, self.g)[:2])

    async def save(self, admin, rev, *, cfg=None, item=None, create=False, role_check=None):
        def write(c):
            current, old_cfg, _ = version(c, self.g)
            require(current == rev, "設定が変更されました。開き直してください。")
            if item:
                before = catalogue(c, self.g).get(item.code)
                require(not create or not re.match(r"s\d{6}_",item.code),"シーズン予約IDです。")
                require((not before) == create, "商品IDが重複、または未登録です。")
                if before:
                    require((before.category, before.role, before.revision) ==
                            (item.category, item.role, item.revision), "種別・ロールの変更または古い設定です。")
                generated = c.execute("SELECT purpose FROM season_assets WHERE guild=? AND code=?",
                                      (self.g,item.code)).fetchone()
                require(not generated or (generated[0]=="sale" and item.asset==item.code and not item.droppable),
                        "シーズン報酬は販売・変更できません。")
                item.validate(bool(generated))
                if item.role and (create or (not item.retired and item.selling)):
                    require(not c.execute("SELECT 1 FROM hibiki_roles WHERE guild=? AND role=?", (self.g,str(item.role))).fetchone(), "管理ロールは販売できません。")
                    require(role_check and role_check(item.role), "管理可能な装飾ロールだけ登録できます。")
                persist(c, self.g, replace(item, revision=rev+1),bool(generated))
            snapshot(c, self.g, cfg if cfg is not None else old_cfg, rev+1, admin)
        await self.tx(write)

    async def data(self, user, now=None):
        def read(c):
            g, m = self.g, str(user)
            items = catalogue(c, g)
            rev, cfg, _ = version(c,g)
            return items, holdings(c,g,m), rotation(c,g,items,stamp(now)), rev, cfg, config(c,g).unit
        return await self.tx(read)

    async def buy(self, user, item, ref, now=None, role_check=None, day=None):
        g, m = self.g, str(user)
        def write(c):
            t = stamp(now)
            require(not c.execute("SELECT 1 FROM shop_orders WHERE guild=? AND reference=?", (g,ref)).fetchone(),
                    "この注文は処理済みです。")
            require(version(c,g)[1]["enabled"] and config(c,g).enabled, "ショップまたは経済システムが停止中です。")
            items = catalogue(c,g)
            current = items.get(item.code)
            require(current == item and current.on_sale(t), "販売終了または商品情報が変更されました。")
            if current.shop == "daily":
                require((not day or day == local(t).date().isoformat()) and
                        item.code in rotation(c,g,items,t), "日替わり商品が更新されました。")
            p = load(c,g,m)
            require(p.level >= current.level and p.prestige >= current.prestige, "購入条件を満たしていません。")
            if current.role:
                require(role_check and role_check(current.role), "ロールが削除されたか、権限を確認できません。")
            receipt = post(c,g,m,"shop:"+ref,"debit","shop",current.cost*SCALE,t)
            require(not receipt.duplicate, "処理済みです。")
            own(c,g,m,current.code,t,current.shop)
            c.execute("INSERT INTO shop_orders VALUES(?,?,?,?,?,?,?)",
                      (g,ref,m,current.code,current.shop,current.cost,t))
            return receipt
        return await self.tx(write)

    async def lock(self, user, code, value):
        await self.tx(lambda c: c.execute("UPDATE inventory SET locked=? WHERE guild=? AND member=? AND code=?",
                                         (value,self.g,str(user),code)).rowcount)

    async def equip(self, user, code, active, role_check=None):
        g, m = self.g, str(user)
        def write(c):
            items = catalogue(c,g)
            item = items[code]
            require(holdings(c,g,m).get(code,(0,))[0] > 0, "未所持です。")
            require(item.category != "collection", "収集専用です。")
            if active and item.role:
                require(not item.retired and role_check and role_check(item.role), "安全に装備できないロールです。")
            previous = c.execute("SELECT code FROM equipment WHERE guild=? AND member=? AND category=?",
                                 (g,m,item.category)).fetchone()
            if previous and (active or previous[0] == code):
                old = items[previous[0]]
                if old.role and (not active or old.code != code):
                    queue_role(c,g,m,old.role,False)
                c.execute("DELETE FROM equipment WHERE guild=? AND member=? AND category=?", (g,m,item.category))
            if active:
                c.execute("INSERT INTO equipment VALUES(?,?,?,?)", (g,m,item.category,code))
                if item.role:
                    queue_role(c,g,m,item.role,True)
            return bool(item.role)
        return await self.tx(write)

    async def plan(self, user, code=None):
        return await self.read(lambda c: salvage_plan(c,self.g,str(user),code))

    async def dismantle(self, user, plan, ref, code=None):
        g, m = self.g, str(user)
        def write(c):
            require(not c.execute("SELECT 1 FROM salvage_history WHERE guild=? AND reference=?", (g,ref)).fetchone(),
                    "分解済みです。")
            require(config(c,g).enabled, "経済システムが停止中です。")
            require(plan and plan == salvage_plan(c,g,m,code), "分解対象または価格が変わりました。")
            total = sum(qty*value for _,qty,value,_ in plan)
            t = stamp()
            for key, qty, _, _ in plan:
                changed = c.execute("""UPDATE inventory SET qty=qty-?,updated=? WHERE guild=? AND member=?
                    AND code=? AND qty>? AND locked=0""", (qty,t,g,m,key,qty)).rowcount
                require(changed, "保護されたアイテムです。")
            receipt = post(c,g,m,"salvage:"+ref,"credit","salvage",total*SCALE,t)
            require(not receipt.duplicate, "処理済みです。")
            c.execute("INSERT INTO salvage_history VALUES(?,?,?,?,?,?)", (g,ref,m,json.dumps(plan),total,t))
            return receipt
        return await self.tx(write)

    async def overview(self):
        def read(c):
            g = (self.g,)
            orders, sold = c.execute("SELECT count(*),coalesce(sum(paid),0) FROM shop_orders WHERE guild=?",g).fetchone()
            broken = c.execute("SELECT items,total FROM salvage_history WHERE guild=?",g).fetchall()
            count = sum(sum(r[1] for r in json.loads(items)) for items,_ in broken)
            drops = dict(c.execute("SELECT rarity,count(*) FROM drop_history WHERE guild=? GROUP BY rarity",g))
            faults = c.execute("SELECT count(*) FROM drop_events WHERE guild=? AND error IS NOT NULL",g).fetchone()[0]
            roles = c.execute("SELECT count(*) FROM role_sync WHERE guild=? AND state='pending'",g).fetchone()[0]
            return orders, sold, count, sum(v for _,v in broken), drops, faults, roles
        return await self.read(read)
