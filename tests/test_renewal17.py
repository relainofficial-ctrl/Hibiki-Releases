import asyncio
import copy
import json
import shutil
import sqlite3
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from bot.content import DATA, decode, encode
from bot.manager import activate, recovery, validate
from bot.db import Database,MIGRATIONS
from bot.growth.model import CURVES,UNIT,Player,advance
from bot.seasons.ranking import board
from bot.seasons.store import Seasons
from bot.shop.store import catalogue
from bot.profile.store import Profiles
from ops.content_pack import compile_draft
from ops.reset_lab import Lab, T, G, fingerprint, TABLES, KEEP, CLEAR


class Content(unittest.TestCase):
    def test_exchange(self):
        candidate=dict(DATA,revision=2)
        self.assertEqual(decode(compile_draft(json.dumps(candidate).encode())),candidate)
        with self.assertRaises(ValueError):
            compile_draft(json.dumps(DATA).encode())
        with self.assertRaises(ValueError):
            decode(encode(DATA)+b"revision,3\n")

    def test_schema(self):
        for mutate in (lambda d:d["items"].append(d["items"][0]),
                       lambda d:d["items"][0].update(salvage=100000),
                       lambda d:d["items"][0].update(asset="../bad"),
                       lambda d:d["drops"].update(weights=[0]*6),
                       lambda d:d["growth"]["curves"].update({"1":[90000,90]}),
                       lambda d:d["growth"].update(xp=[True,0]),
                       lambda d:d["groups"]["活動"].append("prestige"),
                       lambda d:d["achievements"][0]["reward"].update(title="invalid"),
                       lambda d:d["achievements"][0]["reward"].update(coins=51),
                       lambda d:d["titles"][0].update(requirement="missing"),
                       lambda d:d["missions"].update(day=[0,1]),
                       lambda d:d["ui"].update(embed="invalid")):
            candidate=copy.deepcopy(DATA)
            mutate(candidate)
            with self.assertRaises(ValueError):
                validate(candidate)

    def test_legacy_level_and_carry(self):
        for key,curve in CURVES.items():
            for level,xp in enumerate(curve,1):
                self.assertEqual(advance(Player(curve=key),xp).level,level)
        player=Player(curve=1,automatic=True,prestige=8,progress=59999*UNIT)
        result=advance(player,1*UNIT+2*64800*UNIT+59)
        self.assertEqual((result.prestige,result.curve,result.progress),(11,2,59))

    def test_sql_paging_and_privacy(self):
        with tempfile.TemporaryDirectory() as tmp:
            db=Database(Path(tmp)/"synthetic.db")
            db._initialize(12,MIGRATIONS)
            def exercise(c):
                s=SimpleNamespace(state="open",key="2026-06")
                for i in range(24):
                    m=str(100+i)
                    c.execute("INSERT INTO users(guild_id,user_id,stats_public) VALUES('12',?,1)",(m,))
                    v=str(10**30 if i==0 else 600 if 8<=i<=13 else (30-i)*60 if i<8 else (24-i)*30)
                    c.execute("INSERT INTO xp_scores VALUES('12',?,'',?)",(m,v))
                r=board(c,G,s,"xp","123",1,T)
                self.assertEqual((r.rows[0][2],r.rows[4][2],r.mine,r.own),(9,15,24,"0.50 XP"))
                c.execute("UPDATE users SET stats_public=0 WHERE user_id='100'")
                c.execute("INSERT INTO season_preferences(guild,member,participating) VALUES('12','101',0)")
                r=board(c,G,s,"xp","100",-1,T)
                self.assertEqual((r.mine,r.own,r.rows[0][0]),(None,None,"102"))
                self.assertEqual(board(c,G,s,"xp","123",99,T).page,2)
            db._transaction(exercise)


class Changes(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db=Database(Path(self.tmp.name)/"synthetic.db")
        await self.db.initialize(12)
        self.db._transaction(activate,G)
        await Seasons(self.db,12).initialize(T)
        await Profiles(self.db,12).initialize(T)

    async def test_012_upgrade(self):
        folder=Path(self.tmp.name)/"sql"
        folder.mkdir()
        for f in sorted(MIGRATIONS.glob("*.sql"))[:12]:
            shutil.copy(f,folder)
        db=Database(folder/"old.db")
        await db.initialize(12,folder)
        await Profiles(db,12).initialize(T)
        await Seasons(db,12).initialize(T)
        db._transaction(lambda c:c.execute("INSERT INTO xp_players VALUES('12','9','70000','6',10,1,1,2)"))
        def snap(c):
            return {k:c.execute(f'SELECT * FROM "{k}" ORDER BY rowid').fetchall() for k in TABLES-{"content_history"}}
        before=db._transaction(snap)
        await db.initialize(12)
        db._transaction(activate,G)
        after=db._transaction(snap)
        self.assertEqual(after["schema_migrations"].pop()[0],13)
        self.assertEqual(before,after)

    async def test_apply_restart_restore(self):
        d=copy.deepcopy(DATA)
        d["revision"]=2
        d["items"][0]["price"]=1250
        d["growth"]["xp"]=[18,4]
        d["titles"][0]["ja"]="始まり"
        d["templates"][0]["base"]=4
        d["missions"]["day"]=[320,160]
        d["season"]["minimum"]=5200
        for _ in range(2):
            self.db._transaction(activate,G,d)
        def read(c):
            return (catalogue(c,G)["background_1"].price,
                    c.execute("SELECT message_rate FROM xp_config").fetchone()[0],
                    c.execute("SELECT count(*) FROM content_history").fetchone()[0])
        self.assertEqual(self.db._transaction(read),(1250,18,2))
        with self.assertRaises(ValueError):
            self.db._transaction(activate,G,DATA)
        # Future scheduled overrides must be resolved before another change.
        restore=self.db._transaction(recovery,G,1)
        with self.assertRaises(ValueError):
            self.db._transaction(activate,G,restore)
        self.assertEqual(self.db._transaction(read),(1250,18,2))

    async def test_price_restore(self):
        d=copy.deepcopy(DATA)
        d["revision"]=2
        d["items"][0]["price"]=1250
        self.db._transaction(activate,G,d)
        restored=self.db._transaction(recovery,G,1)
        self.db._transaction(activate,G,restored)
        self.assertEqual(self.db._transaction(catalogue,G)["background_1"].price,1000)

    async def test_rollback_conflict(self):
        self.db._transaction(lambda c:c.execute("UPDATE shop_products SET price=1200 WHERE code='background_1'"))
        d=copy.deepcopy(DATA)
        d["revision"]=2
        d["growth"]["xp"][0]=30
        d["items"][0]["price"]=1150
        before=self.db._transaction(fingerprint)
        with self.assertRaises(ValueError):
            self.db._transaction(activate,G,d)
        self.assertEqual(before,self.db._transaction(fingerprint))

    async def test_concurrent_publish(self):
        a,b=copy.deepcopy(DATA),copy.deepcopy(DATA)
        a["revision"]=b["revision"]=2
        a["growth"]["xp"][0]=16
        b["growth"]["xp"][0]=17
        results=await asyncio.gather(*(asyncio.to_thread(self.db._transaction,activate,G,x) for x in (a,b)),return_exceptions=True)
        self.assertEqual(sum(isinstance(x,ValueError) for x in results),1)
        self.assertEqual(results.count(None),1)


class Reset(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.lab=Lab()
        self.addCleanup(self.lab.tmp.cleanup)
        await self.lab.build()
        self.counts,self.token=self.lab.preview()

    async def test_replay(self):
        lab=self.lab
        self.assertEqual(len(self.counts),93)
        self.assertTrue(all(v[0]>0 for v in lab.before.values()))
        self.assertTrue(all(not self.counts[k] for k in KEEP))
        lab.apply(self.token)
        with self.assertRaisesRegex(ValueError,"already reset"):
            lab.apply(self.token)
        await lab.restart()
        await lab.restart()
        self.assertTrue(all(lab.after[k][0]==0 for k in CLEAR))
        self.assertEqual(lab.copy._transaction(lambda c:c.execute("SELECT message,digest,checked FROM permanent_panels").fetchone()),("42","",0))
        self.assertEqual(lab.copy._transaction(lambda c:c.execute("SELECT stats_public FROM users").fetchone()),(0,))

    async def test_rollback(self):
        lab=self.lab
        with self.assertRaises(RuntimeError):
            lab.apply(self.token,fail=True)
        self.assertEqual(lab.before,lab.copy._transaction(fingerprint))
        with self.assertRaises(sqlite3.IntegrityError):
            lab.copy._transaction(lambda c:c.execute("DELETE FROM season_snapshot"))

    async def test_unclassified(self):
        self.lab.copy._transaction(lambda c:c.execute("CREATE TABLE unexpected(id)"))
        with self.assertRaisesRegex(ValueError,"unclassified"):
            self.lab.apply(self.token)

    async def test_bad_archive(self):
        with self.lab.archive.open("ab") as f:
            f.write(b"synthetic")
        with self.assertRaisesRegex(ValueError,"approval"):
            self.lab.apply(self.token)

    async def test_reject_stale(self):
        self.lab.copy._transaction(lambda c:c.execute("UPDATE users SET compact=1"))
        with self.assertRaisesRegex(ValueError,"stale"):
            self.lab.apply(self.token)

    async def test_cosmetic_role_review(self):
        from ops.reset_lab import role_review
        from bot.shop.model import Item
        from bot.shop.store import persist,own
        def seed(c):
            for rid in ("55","56"):
                x=Item("color"+rid,"色","色","+", "gem_01","role",1,5000,0,role=rid)
                persist(c,G,x)
                own(c,G,rid,x.code,T,"test")
                c.execute("INSERT INTO equipment VALUES(?,?,'role',?)",(G,rid,x.code))
            return role_review(c)
        self.assertEqual(self.lab.copy._transaction(seed),[("56","56")])

    async def test_new_activity_after_restart(self):
        from bot.activity.store import record
        from bot.growth.store import GrowthStore
        from bot.economy.store import Economy
        lab=self.lab
        lab.apply(self.token)
        await lab.restart()
        for _ in range(2):
            lab.copy._transaction(record,G,44,10,"m:new",T+10,"",[])
        xp=GrowthStore(lab.copy,12)
        bank=Economy(lab.copy,12)
        await xp.process()
        await bank.process()
        self.assertEqual((await xp.profile(44,T+20))[1],15*UNIT)
        self.assertEqual(await bank.balance(44),3)
