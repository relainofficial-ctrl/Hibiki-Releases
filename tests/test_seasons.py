import asyncio
import io
import shutil
import sqlite3
import tempfile
import unittest
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from bot.activity.model import JST
from bot.db import Database,MIGRATIONS
from bot.missions.model import bounds,GRACE
from bot.missions.store import MissionStore,Paused
from bot.profile.cards import render
from bot.profile.present import card_data
from bot.profile.store import Profiles
from bot.seasons.model import defaults,deadline,METRICS
from bot.seasons.simulate import populate
from bot.seasons.store import Seasons
from bot.shop.model import ShopError


def ts(year,month,day=1):
    return int(datetime(year,month,day,tzinfo=JST).timestamp())


START = ts(2028,1)
END = ts(2028,2)
CLOSE = ts(2028,2,14)


class Monthly(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name)
        self.db = Database(self.path/"test.db")
        await self.db.initialize(12)
        self.profiles = Profiles(self.db,12)
        await self.profiles.initialize(START)
        self.store = Seasons(self.db,12)
        await self.store.initialize(START)
        self.s = (await self.store.seasons())[0]

    async def rows(self,sql,*args):
        return await self.store.read(lambda c:c.execute(sql,args).fetchall())

    async def write(self,sql,*args):
        return await self.store.tx(lambda c:c.execute(sql,args).rowcount)

    async def add(self,uid,xp=5000,days=7,public=True,s=None):
        await self.store.tx(lambda c:populate(c,"12",s or self.s,uid,xp,days,public))

    async def freeze(self):
        await self.profiles.process()
        await self.store.tick(CLOSE)

    async def test_review_barrier(self):
        await self.add(1)
        await self.store.tick(CLOSE)
        self.assertIn("実績判定待ち",(await self.store.seasons())[1].reason)
        await self.profiles.process(1)
        await self.add(2,s=(await self.store.seasons())[0])
        await self.store.tick(CLOSE+1)
        self.assertEqual((await self.store.seasons())[1].state,"final")

    async def rank(self,uid=1,metric="xp_month",page=0,key="2028-01"):
        return (await self.store.rank(uid,metric,key,page,CLOSE))[1]

    async def ready(self):
        await self.write("INSERT INTO mission_periods(id,guild,member,kind,start,end) VALUES(1,'12','1','week',?,?)",
                         *bounds("week",END-1))
        await self.write("INSERT INTO mission_assignments VALUES(1,0,'chat','chat',1,'choice',1,200,50,1)")
        await self.write("INSERT INTO mission_completions VALUES(1,0,?)",END-1)
        return MissionStore(self.db,12)

    def test_deadlines(self):
        self.assertEqual(deadline(END),CLOSE)
        self.assertEqual(deadline(ts(2028,5)),ts(2028,5,8))
        self.assertEqual(deadline(ts(2029,1)),ts(2029,1,8))
        self.assertEqual(bounds("month",ts(2028,2,29))[1],ts(2028,3))

    async def test_year_and_outage(self):
        await self.store.tick(ts(2029,1))
        rows = await self.store.seasons()
        self.assertEqual([r.number for r in rows],list(range(13,0,-1)))
        self.assertEqual(rows[0].key,"2029-01")
        self.assertEqual(rows[1].state,"closing")
        self.assertTrue(all(r.state=="final" for r in rows[2:]))
        self.assertEqual(rows[-2].end-rows[-2].start,29*86400)
        self.assertEqual(await self.rows("SELECT count(*) FROM season_queue"),[(0,)])

    async def test_concurrent_month_boundary(self):
        await self.store.tick(END-1)
        self.assertEqual(len(await self.store.seasons()),1)
        await asyncio.gather(self.store.tick(END),self.store.tick(END))
        self.assertEqual([s.state for s in await self.store.seasons()],["open","closing"])
        await self.store.tick(CLOSE-1)
        self.assertEqual((await self.store.seasons())[1].state,"closing")
        await asyncio.gather(self.freeze(),self.freeze())
        self.assertEqual(await self.rows("SELECT count(*) FROM season_final"),[(1,)])

    async def test_late_claim(self):
        await self.add(1,4900)
        await self.store.bank.preferences(1,public=True)
        missions = await self.ready()
        await self.store.tick(END+GRACE)
        self.assertEqual((await self.store.seasons())[1].state,"closing")
        self.assertEqual((await missions.claim(1,1,CLOSE-1)).xp,200)
        await self.freeze()
        self.assertEqual(await self.rows("SELECT season,stamp,attributed FROM mission_rewards"),
                         [("2028-01",CLOSE-1,END-1)])
        self.assertEqual((await self.rank()).rows, [("1","5,100 XP",1)])
        self.assertEqual((await self.rank(metric="season")).rows,[("1","50 C",1)])

    async def test_expired_without_claim(self):
        missions = await self.ready()
        await self.freeze()
        self.assertEqual((await missions.claim(1,1,CLOSE)).count,0)
        self.assertFalse(await self.rows("SELECT * FROM season_queue"))

    async def test_paused_reward_blocks_until_recovered(self):
        missions = await self.ready()
        await self.store.bank.configure(replace(await self.store.bank.config(),enabled=False))
        with self.assertRaises(Paused):
            await missions.claim(1,1,CLOSE-1)
        await self.freeze()
        self.assertIn("受取保留",(await self.store.seasons())[1].reason)
        await self.store.bank.configure(replace(await self.store.bank.config(),enabled=True))
        await self.store.tick(CLOSE+40)
        await self.profiles.process()
        await self.store.tick(CLOSE+41)
        self.assertEqual((await self.store.seasons())[1].state,"final")
        self.assertEqual(await self.rows("SELECT season,stamp FROM mission_rewards"),[("2028-01",CLOSE+40)])
        self.assertEqual(await self.store.bank.balance(1),50)

    async def test_pending_activity(self):
        await self.write("INSERT INTO activity_events VALUES('m','12','1','valid_message',?,1,'2028-01')",START)
        await self.freeze()
        reason = (await self.store.seasons())[1].reason
        for term in ["XP","通貨","ドロップ","ミッション"]:
            self.assertIn(term,reason)
        self.assertFalse(await self.rows("SELECT * FROM season_final"))
        for table in ["xp_ledger","coin_queue"]:
            await self.write(f"UPDATE {table} SET state='done'")
        for table in ["drop_events","mission_inputs"]:
            await self.write(f"UPDATE {table} SET processed=1")
        await self.freeze()
        self.assertEqual((await self.store.seasons())[1].state,"final")

    async def test_public_ties_and_minimum(self):
        for uid,xp,days in [(1,6000,7),(2,6000,7),(3,5000,7),(4,60000,6),(5,4999,15)]:
            await self.add(uid,xp,days)
        await self.freeze()
        self.assertEqual(await self.rows("SELECT member,prize_place FROM season_eligibility ORDER BY member"),
                         [("1",1),("2",1),("3",3),("4",None),("5",None)])
        self.assertEqual(await self.rows("SELECT tier FROM season_queue WHERE tier LIKE 'p%' ORDER BY member"),
                         [("p1",),("p1",),("p3",)])
        await self.store.distribute(CLOSE)
        self.assertEqual(await self.rows("SELECT count(*) FROM owned_titles WHERE code='s202801_p1'"),[(2,)])

    async def test_private_rewards(self):
        await self.add(1,90000,1,False)
        await self.freeze()
        self.assertFalse((await self.rank()).rows)
        self.assertEqual(await self.store.distribute(CLOSE),6)
        self.assertEqual(await self.rows("SELECT count(*) FROM owned_titles"),[(1,)])
        self.assertEqual(await self.rows("SELECT count(*) FROM inventory"),[(5,)])
        self.assertFalse(await self.rows("SELECT * FROM coin_transactions"))
        self.assertFalse(await self.rows("SELECT * FROM xp_ledger"))

    async def test_hidden_after_final(self):
        await self.add(1,6000)
        await self.add(2,5000)
        await self.add(3,9000,7,False)
        await self.freeze()
        await self.write("UPDATE users SET stats_public=0 WHERE user_id='1'")
        await self.write("UPDATE users SET stats_public=1 WHERE user_id='3'")
        self.assertEqual((await self.rank(2)).rows,[("2","5,000 XP",2)])
        self.assertIsNone((await self.rank(2)).gap)
        await self.store.distribute(CLOSE)
        self.assertEqual(await self.rows("SELECT member FROM season_deliveries WHERE tier='p1'"),[("1",)])
        with self.assertRaises(sqlite3.IntegrityError):
            await self.write("UPDATE season_snapshot SET place=99")
        with self.assertRaises(sqlite3.IntegrityError):
            await self.write("DELETE FROM season_snapshot")

    async def test_participation_and_wallet(self):
        await self.add(1,5000)
        await self.store.bank.grant(1,500,"test","seed")
        self.assertFalse((await self.rank(metric="balance")).rows)
        await self.store.bank.preferences(1,public=True)
        self.assertTrue((await self.rank(metric="balance")).rows)
        await self.store.prefs(1,participating=False)
        await self.freeze()
        for metric in METRICS:
            self.assertFalse((await self.rank(metric=metric)).rows)
        await self.store.prefs(1,participating=True)
        self.assertFalse((await self.rank()).rows)
        self.assertEqual(await self.store.distribute(CLOSE),1)

    async def test_single_prize_and_restart(self):
        await self.add(1,90000)
        await self.freeze()
        self.assertEqual(await self.store.distribute(CLOSE,2),2)
        reopened = Seasons(self.db,12)
        await reopened.initialize(CLOSE+1)
        self.assertEqual(sum(await asyncio.gather(reopened.distribute(CLOSE),self.store.distribute(CLOSE))),5)
        self.assertEqual(await reopened.distribute(CLOSE),0)
        self.assertEqual(await self.rows("SELECT max(qty) FROM inventory"),[(1,)])
        self.assertEqual(await self.rows("SELECT count(*) FROM season_deliveries"),[(7,)])

    async def test_failed_delivery_retry(self):
        await self.add(1)
        await self.freeze()
        before = await self.rows("SELECT * FROM owned_titles ORDER BY code")
        with patch("bot.seasons.store.own",side_effect=RuntimeError):
            self.assertEqual(await self.store.distribute(CLOSE),0)
        self.assertEqual(await self.rows("SELECT DISTINCT error FROM season_queue"),[("RuntimeError",)])
        self.assertEqual(await self.rows("SELECT * FROM owned_titles ORDER BY code"),before)
        self.assertEqual(await self.store.distribute(CLOSE),2)

    async def test_gap_and_page(self):
        for uid in range(1,13):
            await self.add(uid,6000-uid)
        result = await self.rank(12,page=1)
        self.assertEqual((result.gap,result.mine,result.pages,len(result.rows)),("1 XP",12,2,2))
        await self.freeze()
        self.assertEqual(await self.rows("SELECT count(*) FROM season_queue WHERE tier='p10'"),[(7,)])
        feb = (await self.store.seasons())[0]
        await self.add(12,s=feb)
        self.assertEqual((await self.rank(12,key=feb.key)).previous,12)

    async def test_all_metrics(self):
        await self.add(1,12000)
        await self.store.bank.grant(1,20000,"test","seed")
        await self.store.bank.preferences(1,public=True)
        await self.write("INSERT INTO coin_seasons VALUES('12','1','2028-01','20000')")
        await self.write("INSERT INTO xp_players VALUES('12','1','0','2',1,0,1,1)")
        item = (await self.store.data(1,START))[0]["s202801_shop0"]
        await self.store.buy(1,item,"order",START)
        standard = (await self.store.data(1,START))[0]["background_1"]
        await self.store.buy(1,standard,"regular",START)
        await self.profiles.process(1)
        for metric in METRICS:
            result = await self.rank(metric=metric)
            self.assertEqual(result.mine,1,metric)
        self.assertEqual((await self.rank(metric="days")).rows[0][1],"7日")

    async def test_settings_next_month(self):
        cfg = dict(defaults(),name="星空",color="#314159",minimum=9000)
        await self.store.schedule(1,cfg,3,START)
        with self.assertRaises(ShopError):
            await self.store.schedule(1,cfg,3,START)
        await self.add(1)
        await self.freeze()
        self.assertEqual(await self.rows("SELECT prize_place FROM season_eligibility"),[(1,)])
        feb = (await self.store.seasons())[0]
        self.assertEqual((feb.name,feb.color),("星空","#314159"))
        with self.assertRaises(ShopError):
            await self.store.schedule(2,dict(cfg,goals=[900,1]),3,END)

    async def test_paused_season(self):
        await self.store.schedule(1,dict(defaults(),enabled=False),3,START)
        await self.store.tick(END)
        self.assertFalse((await self.store.seasons())[0].enabled)
        self.assertEqual(await self.rows("SELECT count(*) FROM season_assets WHERE season='2028-02'"),[(0,)])

    async def test_art_and_exclusivity(self):
        images = await self.rows("SELECT code,png FROM season_assets ORDER BY code")
        self.assertEqual(len(images),12)
        self.assertEqual(len({png for _,png in images}),12)
        for _,png in images:
            Image.open(io.BytesIO(png)).verify()
        await self.store.initialize(START)
        self.assertEqual(images,await self.rows("SELECT code,png FROM season_assets ORDER BY code"))
        items,_,_,rev,*_ = await self.store.data(1,START)
        with self.assertRaises(ShopError):
            await self.store.save(1,rev,item=replace(items["s202801_p1"],selling=True,shop="regular"))
        sale = items["s202801_shop0"]
        self.assertFalse(sale.on_sale(END))
        await self.store.save(1,rev,item=replace(sale,starts=END,ends=CLOSE))
        self.assertTrue((await self.store.data(1,END))[0][sale.code].on_sale(END))

    async def test_profile(self):
        await self.add(1,90000)
        await self.freeze()
        await self.store.distribute(CLOSE)
        p = await self.profiles.preferences(1)
        await self.profiles.update(1,p,dict(title="s202801_p1",frame="s202801_p1",background="s202801_a2",
                                           theme="s202801_a1",jewel="s202801_a5",public=True))
        detail = await card_data(self.profiles,1,False,True,"A","Test")
        self.assertIn("入賞 1回",detail["honors"])
        self.assertEqual(len(detail["_assets"]),4)
        self.assertEqual(Image.open(io.BytesIO(await asyncio.to_thread(render,detail))).size,(1600,900))
        await self.store.prefs(1,participating=False)
        hidden = await card_data(self.profiles,1,False,True,"A","Test")
        self.assertNotIn("honors",hidden)
        self.assertNotIn("title",hidden)
        self.assertFalse(hidden["_assets"])

    async def test_notifications(self):
        await self.add(1)
        await self.store.prefs(1,start_notice=True,end_notice=True,reward_notice=True)
        await self.freeze()
        await self.store.distribute(CLOSE)
        self.assertEqual(await self.rows("SELECT kind FROM season_notifications ORDER BY kind"),
                         [("end",),("reward",),("start",)])

    async def test_migrate_no_backfill(self):
        old = self.path/"old"
        old.mkdir()
        for file in sorted(MIGRATIONS.glob("*.sql"))[:8]:
            shutil.copy(file,old)
        db = Database(self.path/"old.db")
        await db.initialize(12,old)
        s = Seasons(db,12)
        await s.tx(lambda c:c.execute("INSERT INTO xp_scores VALUES('12','1','2027-12','9999999')").rowcount)
        await db.initialize(12)
        await s.initialize(START)
        await s.tick(CLOSE)
        self.assertEqual([r.key for r in await s.seasons()],["2028-02","2028-01"])
        self.assertEqual(await s.distribute(CLOSE),0)
        self.assertEqual(await s.read(lambda c:c.execute("SELECT units FROM xp_scores").fetchone()[0]),"9999999")
