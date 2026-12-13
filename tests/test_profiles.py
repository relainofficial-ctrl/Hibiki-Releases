import asyncio
import io
import shutil
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, patch

from PIL import Image

from bot.activity.store import Ledger, record
from bot.db import Database, MIGRATIONS
from bot.growth.store import score
from bot.profile.cards import Renderer, decode, render
from bot.profile.model import GROUPS
from bot.profile.present import card_data, milestone, requirement
from bot.profile.preview import BASE, avatar
from bot.profile.store import Profiles
from bot.shop.model import ShopError
from bot.shop.store import own

NOW = 1780239600


class ProfilesTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.db = Database(self.root/"bot.db")
        await self.db.initialize(12)
        self.s = Profiles(self.db,12)
        await self.s.initialize(NOW)

    async def update(self,**changes):
        await self.s.update(1,await self.s.preferences(1),changes)

    async def data(self,owner=True,detail=False,draft=None):
        return await card_data(self.s,1,owner,detail,"ひびき","Hibiki",draft)

    async def activity(self,n=100,seconds=3600):
        def write(c):
            for j in range(n):
                record(c,"12",1,2,f"m:{j}",NOW+j*60,"",[])
            record(c,"12",1,2,"v:1",NOW,"",[],seconds=seconds+10,active=seconds)
        await self.s.tx(write)

    async def reward(self,key,goal,**fields):
        rev,_ = await self.s.settings()
        reward = (await self.s.library(1))["rules"][key][2]
        await self.s.configure(rev,rule=(key,goal,{**reward,**fields}))

    async def test_masters(self):
        book = await self.s.library(1)
        self.assertEqual(len(book["rules"]),50)
        self.assertEqual(len(book["titles"]),50)
        for metric,_,_,goals,*_ in GROUPS:
            for goal in goals:
                self.assertEqual(book["rules"][f"{metric}_{goal}"][:2],(metric,goal))
        self.assertFalse(book["prefs"]["notify"] or book["prefs"]["notify_title"])

    async def test_exact_activity_and_progress(self):
        await self.activity()
        changes = await self.s.process()
        self.assertEqual(set(changes["1"][0]),{"voice_1","messages_100"})
        book = await self.s.library(1)
        self.assertEqual(book["progress"]["voice_10"],(3600,36000))
        self.assertEqual(book["progress"]["messages_500"],(100,500))
        self.assertFalse(await self.s.process())

    async def test_short_of_goal(self):
        await self.activity(99,3599)
        self.assertEqual((await self.s.process())["1"],([],[]))

    async def test_all_fifty(self):
        values = {m:max(goals) for m,_,_,goals,*_ in GROUPS}
        values.update(voice=3600000,available=36,complete=36)
        with patch("bot.profile.store.facts",return_value=values):
            self.assertEqual(len((await self.s.process(1))["1"][0]),50)
            self.assertEqual((await self.s.process(1))["1"],([],[]))
        self.assertEqual(len((await self.s.library(1))["unlocked"]),50)
        self.assertEqual(await self.s.bank.balance(1),0)

    async def test_preexisting_activity(self):
        folder = self.root/"old"
        folder.mkdir()
        for sql in sorted(MIGRATIONS.glob("*.sql"))[:7]:
            shutil.copy(sql,folder)
        db = Database(self.root/"legacy.db")
        await db.initialize(12,folder)
        self.s = Profiles(db,12)
        await self.activity()
        await self.s.bank.grant(1,1400,"test","seed")
        await db.initialize(12)
        await self.s.initialize()
        self.assertIn("messages_100",(await self.s.process())["1"][0])
        self.assertEqual(await self.s.bank.balance(1),1400)
        self.assertEqual(await self.s.read(lambda c:score(c,"12","1","")),0)
        self.assertFalse(await self.s.read(lambda c:c.execute("PRAGMA foreign_key_check").fetchall()))

    async def test_rewards_chain_concurrent(self):
        await self.reward("messages_100",100,xp=100,coins=50,item="gem_18")
        await self.reward("earned_1000",1000,coins=10)
        await self.s.bank.grant(1,950,"test","seed")
        await self.activity()
        await asyncio.gather(*(self.s.process(1) for _ in range(4)))
        book = await self.s.library(1)
        self.assertIn("earned_1000",book["done"])
        self.assertIn("rare5_1",book["done"])
        self.assertEqual(book["owned"]["gem_18"][0],1)
        self.assertEqual(await self.s.bank.balance(1),1010)
        self.assertEqual(await self.s.read(lambda c:score(c,"12","1","")),6000)
        self.assertTrue(await self.s.bank.audit())
        self.assertEqual(len(book["done"]),len(book["received"]))

    async def test_rollback_restart(self):
        await self.reward("messages_100",100,xp=60,coins=30,item="background_1")
        await self.activity()
        with patch("bot.profile.store.own",side_effect=RuntimeError):
            self.assertEqual(await self.s.process(),{})
        self.assertFalse((await self.s.library(1))["done"])
        self.assertEqual(await self.s.bank.balance(1),0)
        self.assertEqual(await self.s.read(lambda c:score(c,"12","1","")),0)
        other = Profiles(self.db,12)
        await other.initialize()
        self.assertIn("messages_100",(await other.process())["1"][0])
        self.assertEqual(await other.bank.balance(1),30)
        self.assertFalse(await other.process())

    async def test_earned_not_revoked(self):
        await self.activity()
        await self.s.process()
        before = (await self.s.library(1))["done"]
        await self.reward("messages_100",50000,coins=25)
        await self.s.process()
        book = await self.s.library(1)
        self.assertEqual(book["done"],before)
        self.assertEqual(milestone(book,"messages_100"),("messages",100))
        self.assertIn("50,000",requirement("messages_100",book))
        self.assertEqual(book["received"]["messages_100"]["coins"],0)

    async def test_limits(self):
        for fields in ({"coins":51},{"xp":101},{"item":"ascend"},{"title":"fake"}):
            with self.assertRaises(ShopError):
                await self.reward("messages_100",100,**fields)

    async def test_economy_pause_and_resume(self):
        await self.reward("messages_100",100,coins=45)
        await self.activity()
        await self.s.bank.configure(replace(await self.s.bank.config(),enabled=False))
        self.assertEqual(await self.s.process(),{})
        self.assertEqual(await self.s.bank.balance(1),0)
        await self.s.bank.configure(replace(await self.s.bank.config(),enabled=True))
        await self.s.process()
        self.assertEqual(await self.s.bank.balance(1),45)

    async def test_daily_mission_level(self):
        def write(c):
            c.execute("INSERT INTO xp_players VALUES('12','1','0','5',1,1,1,1)")
            for day in range(30):
                c.execute("INSERT INTO daily_receipts VALUES('12','1',?,?,1,?)",(str(day),NOW,str(day)))
            c.execute("INSERT INTO mission_periods VALUES(1,'12','1','day',0,1,0,0,0,0)")
            for slot,kind in enumerate(("messages","bonus")):
                c.execute("INSERT INTO mission_assignments VALUES(1,?,?,?,1,?,1,0,0,1)",(slot,kind,kind,kind))
                c.execute("INSERT INTO mission_completions VALUES(1,?,?)",(slot,NOW))
        await self.s.tx(write)
        done = (await self.s.process())["1"][0]
        self.assertTrue({"prestige_5","level_100","daily_30","missions_1"}<=set(done))
        self.assertEqual((await self.s.library(1))["progress"]["missions_10"],(1,10))

    async def test_inventory_sync_and_preview(self):
        await self.s.tx(lambda c:own(c,"12","1","frame_2",NOW,"daily"))
        p = await self.s.preferences(1)
        data = await self.data(draft={**p,"frame":"frame_2"})
        self.assertEqual(data["frame"],"frame_2")
        self.assertFalse((await self.s.preferences(1))["frame"])
        await self.update(frame="frame_2")
        self.assertTrue((await self.s.library(1))["owned"]["frame_2"][4])
        await self.s.equip(1,"frame_2",False)
        self.assertFalse((await self.s.preferences(1))["frame"])

    async def test_unearned_and_stale(self):
        p = await self.s.preferences(1)
        for key,value in (("background","background_1"),("title","level_10"),("jewel","gem_02"),("favorite","messages_100")):
            with self.assertRaises(ShopError):
                await self.update(**{key:value})
        await self.update(bio="自己紹介")
        with self.assertRaises(ShopError):
            await self.s.update(1,p,{"public":True})

    async def test_titles_and_favorite(self):
        await self.activity()
        await self.s.process()
        await self.update(title="messages_100",favorite="voice_1",language="ja")
        self.assertEqual((await self.data())["title"],"第一歩")
        self.assertIn("お気に入り実績",dict((await self.data(detail=True))["metrics"]))
        await self.update(title="voice_1")
        self.assertEqual((await self.data())["title"],"残響")
        await self.update(title="")
        self.assertNotIn("title",await self.data())

    async def test_purchase_title(self):
        await self.s.configure(1,title=("amber","Amber","琥珀","装飾",2,"#F0BA3E","purchase","background_1"))
        await self.s.bank.grant(1,2000,"test","seed")
        item = (await self.s.data(1))[0]["background_1"]
        await self.s.buy(1,item,"ref")
        await self.s.process()
        self.assertIn("amber",(await self.s.library(1))["unlocked"])

    async def test_accessible_collection(self):
        items = (await self.s.library(1))["items"]
        await self.s.save(3,1,item=replace(items["frame_1"],selling=False))
        def write(c):
            for item in items.values():
                if not item.limited and item.code!="frame_1":
                    own(c,"12","1",item.code,NOW,"regular")
        await self.s.tx(write)
        self.assertIn("complete_1",(await self.s.process())["1"][0])

    async def test_private_default(self):
        with self.assertRaises(ShopError):
            await self.data(False)
        await self.update(public=True)
        self.assertNotIn("level",await self.data(False))
        self.assertFalse((await self.data(False,True))["metrics"])
        self.assertIn("level",await self.data())

    async def test_privacy_intersection(self):
        await self.update(public=True)
        await self.s.bank.grant(1,777,"test","ref")
        ledger = Ledger(self.db,12,lambda *args:None)
        await ledger.visibility(1,True)
        self.assertNotIn("777 C",str(await self.data(False)))
        await self.s.bank.preferences(1,public=True)
        self.assertIn("777 C",str(await self.data(False)))
        await ledger.visibility(1,False)
        self.assertNotIn("777 C",str(await self.data(False)))
        self.assertFalse((await self.data(False))["summary"])

    async def test_select_statistics(self):
        await self.update(fields=["voice"])
        self.assertEqual(len((await self.data(detail=True))["metrics"]),1)
        self.assertNotIn("level",await self.data())

    async def test_wallet_hidden_from_favorite(self):
        await self.s.bank.grant(1,1200,"test","money")
        await self.s.process()
        await Ledger(self.db,12,None).visibility(1,True)
        await self.update(public=True,title="earned_1000",favorite="earned_1000")
        self.assertNotIn("title",await self.data(False))
        self.assertNotIn("累計獲得通貨",str(await self.data(False,True)))
        self.assertIn("累計獲得通貨",str(await self.data(True,True)))

    async def test_switches(self):
        rev,cfg = await self.s.settings()
        await self.s.configure(rev,cfg=dict(cfg,profile=False,achievements=False,titles=False))
        await self.activity()
        self.assertEqual((await self.s.process())["1"],([],[]))
        with self.assertRaises(ShopError):
            await self.data()
        await self.s.configure(2,cfg=cfg)
        self.assertIn("messages_100",(await self.s.process())["1"][1])


class Rendering(unittest.IsolatedAsyncioTestCase):
    async def test_custom_japanese_long(self):
        default = await asyncio.to_thread(render,BASE)
        for key,asset in (("background","background_3"),("frame","frame_2"),("theme","theme_4")):
            self.assertNotEqual(default,await asyncio.to_thread(render,{**BASE,key:asset}))
        png = await asyncio.to_thread(render,dict(BASE,name="日本語LongUsername"*20),avatar())
        with Image.open(io.BytesIO(png)) as im:
            self.assertEqual(im.size,(1600,900))
            im.verify()

    async def test_avatar_failure(self):
        asset = NS(key="x",read=AsyncMock(side_effect=TimeoutError))
        asset.replace=lambda **kw:asset
        self.assertEqual(await Renderer().image(1,True,BASE,asset),await asyncio.to_thread(render,BASE))
        with self.assertRaises(ValueError):
            decode(b"A"*2100000)
        with self.assertRaises(OSError):
            decode(b"not a PNG")

    async def test_cache_scopes_and_expiry(self):
        engine = Renderer()
        with patch("bot.profile.cards.render",return_value=b"ok") as draw:
            for owner in (True,True,False,False):
                await engine.image(1,owner,BASE)
            self.assertEqual(draw.call_count,2)
            engine.invalidate(1)
            self.assertFalse(engine.cache)
            await engine.image(1,True,BASE)
            engine.ttl=0
            await engine.image(2,True,BASE)
            await engine.image(2,True,BASE)
            self.assertEqual(draw.call_count,5)

    async def test_preview_files(self):
        docs = Path(__file__).resolve().parents[1]/"docs"
        for name in ("profile-default","profile-customized","profile-prestige","profile-detail","profile-private",
                     "achievement-preview","title-preview"):
            with Image.open(docs/(name+".png")) as im:
                self.assertEqual(im.size,(1600,900))
                im.verify()
