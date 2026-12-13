import asyncio
import io
import shutil
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock

import discord
from PIL import Image

from bot.activity.model import local,period_start
from bot.analytics.charts import draw,image
from bot.analytics.metrics import CHARTS,fmt
from bot.analytics.periods import DAY,window,comparison
from bot.analytics.reports import Reports,secure
from bot.analytics.store import Analytics
from bot.db import Database,MIGRATIONS
from bot.extensions.navigation import disable_notifications
from bot.shop.model import ShopError


class AnalyticsTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path=Path(tmp.name)
        self.db=Database(self.path/"test.sqlite3")
        await self.db.initialize(1)
        self.s=Analytics(self.db,1)
        await self.s.initialize()
        self.now=int(time.time())
        self.w=window("today",self.now)
        self.t=self.w.start

    async def populate(self,n=10):
        t=self.t
        def insert(c):
            q=c.execute
            q("INSERT INTO item_master VALUES('1','s123_shop1','春','説明','◇','','theme',2,0,0,NULL,'',0,1)")
            q("INSERT INTO shop_products VALUES('1','s123_shop1','limited',300,0,0,0,0,0,1,1)")
            q("INSERT INTO achievement_master VALUES('1','a','test',1,'{}')")
            q("INSERT INTO title_master VALUES('1','t','T','T','',1,'','found','1')")
            q("INSERT INTO season_versions VALUES('1',1,0,'{}','1',0)")
            q("INSERT INTO seasons VALUES('1','S',1,'春','#ffffff',?,?,?,1,1,'open','')",(t,t+DAY,t+2*DAY))
            q("INSERT INTO season_rewards VALUES('1','S','a0',5000,NULL,NULL,'春')")
            for m in map(str,range(1,n+1)):
                day=local(t).date().isoformat()
                for h,count in ((t-DAY,5),(t,10)):
                    q("INSERT INTO activity_hours VALUES('1',?,'99',?,?,?, ?,?,3600,1800,1,1,1,1,1,0,0,0,0,0,0)",
                      (m,h,h,h,count,min(count,6)))
                q("INSERT INTO xp_players VALUES('1',?,'1','1',15,0,1,1)",(m,))
                q("INSERT INTO xp_scores VALUES('1',?,'S','300000')",(m,))
                for stamp in (t-DAY,t):
                    q("INSERT INTO xp_ledger VALUES(?,'1',?,?,'S','message',1,15,'done','900',NULL,1,?)",
                      (m+str(stamp),m,stamp,stamp))
                q("INSERT INTO xp_history VALUES(NULL,'1',?,?,'1','1',1,'0','a')",(m,t))
                for direction,amount in (("credit",100),("debit",30)):
                    q("INSERT INTO coin_transactions VALUES(NULL,'1',?,?,?,'message',?,?,?,?,'0',0)",
                      (m,direction+m,direction,t,day,str(amount*60),str(amount)))
                q("INSERT INTO daily_receipts VALUES('1',?,?,?,1,?)",(m,day,t,m))
                q("INSERT INTO mission_periods VALUES(?,'1',?,'day',?,?,0,0,0,0)",(m,m,t,t+DAY))
                q("INSERT INTO mission_assignments VALUES(?,1,'a','a',1,'msg',1,1,1,1)",(m,))
                q("INSERT INTO mission_completions VALUES(?,1,?)",(m,t))
                q("INSERT INTO mission_rewards VALUES(?,'1',?,'day',?,1,?,?,'S',1,1)",(m,m,m,t,t))
                q("INSERT INTO inventory VALUES('1',?,'s123_shop1',2,0,?)",(m,t))
                q("INSERT INTO discoveries VALUES('1',?,'s123_shop1',?,'shop')",(m,t))
                q("INSERT INTO owned_titles VALUES('1',?,'t',?)",(m,t))
                q("INSERT INTO equipped_title VALUES('1',?,'t')",(m,))
                q("INSERT INTO achievement_history VALUES('1',?,'a',?,'1')",(m,t))
                q("INSERT INTO shop_orders VALUES('1',?,?,'s123_shop1','limited',30,?)",(m,m,t))
                q("""INSERT INTO salvage_history VALUES('1',?,?,'[["x",2,1,1]]',2,?)""",(m,m,t))
                q("INSERT INTO drop_history VALUES('1',?,?,?,1,'s123_shop1',2,?)",(m,day,m,t))
                q("INSERT INTO mod_events VALUES('1',?,?,?,'words','x',1,1,'{}','warn','none','テスト',0)",(m,m,t))
                q("INSERT INTO membership_events VALUES('1',?,?,1)",(m,t))
                q("INSERT INTO membership_events VALUES('1',?,?,0)",(str(100+int(m)),t))
        await self.s.tx(insert)
        await self.s.sample(t,{m:t for m in range(1,n+1)},n)
        return await self.s.analyze(self.w)

    async def test_community(self):
        r=await self.populate()
        for k,v in zip(("総メンバー","新規参加","退出","有効活動者","アクティブ率","継続活動率","新規定着率"),(10,10,10,10,100,100,100)):
            self.assertEqual(r.sections["community"][k][0],v,k)

    async def test_voice_text(self):
        r=await self.populate()
        for k,v in {"総投稿":100,"有効投稿":60,"無効投稿":40,"投稿者":10,"00時":100,"チャンネル <#99>":100}.items():
            self.assertEqual(r.sections["messages"][k][0],v)
        for k,v in {"総VC":10,"有効VC":5,"参加者平均":60,"VC参加者":10,"観測最大同時参加":10}.items():
            self.assertEqual(r.sections["vc"][k][0],v)
        self.assertEqual(r.changes["overview","総投稿"],"+100.0%")

    async def test_growth(self):
        r=await self.populate()
        for k,v in {"平均レベル（現在）":15,"発行XP":150,"初転生までの平均":1,"S 参加率":100,"S 5,000XP":100}.items():
            self.assertEqual(r.sections["growth"][k][0],v,k)
        self.assertEqual(r.charts["cycles"]["人数"]["1"],10)

    async def test_economy(self):
        r=await self.populate()
        for k,v in {"総流通量":700,"平均残高":70,"中央値残高":70,"純増加":700,"発行量":1000,
                    "消費量":300,"消費率":30,"購入率":100,"月替わり購入率":100,"分解数":20,
                    "ドロップ数":10,"新規 平均購入余力":70,"春 獲得目安":3,"販売 春":10}.items():
            self.assertEqual(r.sections["economy"][k][0],v,k)
        self.assertIn("保留",r.tips[0])

    async def test_missions_collect(self):
        r=await self.populate()
        for v,_ in r.sections["missions"].values():
            self.assertEqual(v,100)
        for k in ("実績達成率","平均収集率","称号装備率","プロフィール変更率"):
            self.assertEqual(r.sections["collection"][k][0],100)
        self.assertEqual(r.sections["collection"]["取得 RARE"][0],20)
        self.assertEqual(r.sections["moderation"]["検知"][0],10)

    async def test_small(self):
        r=await self.populate(4)
        self.assertTrue(all(v is None for v,_ in r.sections["overview"].values()))
        self.assertTrue(all(v is None for series in r.charts.values() for row in series.values() for v in row.values()))

    async def test_hidden_minority(self):
        await self.populate()
        await self.s.tx(lambda c:c.executemany("INSERT INTO users(guild_id,user_id,stats_public) VALUES('1',?,1)",
                                             [(str(n),) for n in range(1,10)]).rowcount)
        r=await self.s.analyze(self.w)
        self.assertIsNone(r.sections["messages"]["総投稿"][0])
        self.assertFalse(r.changes["overview","総投稿"])

    async def test_missing(self):
        r=await self.s.analyze(window("7",self.now))
        self.assertEqual(fmt(*r.sections["community"]["新規定着率"]),"データ不足")
        self.assertFalse(comparison(2,0))
        self.assertFalse(comparison(None,1))
        self.assertFalse(comparison(1,None))
        self.assertEqual(comparison(0,10),"-100.0%")

    async def test_periods(self):
        self.assertEqual(window("custom",self.now,("2024-02-28","2024-03-01")).days,3)
        for key in ("today","7","30","90","season","past"):
            w=window(key,self.now)
            self.assertEqual(w.previous.end,w.start)
            self.assertEqual(local(w.start).hour,0)
        with self.assertRaises(ShopError):
            window("custom",self.now,("2020-01-01","2024-01-01"))

    async def test_graphs(self):
        r=await self.populate()
        for key in CHARTS:
            raw=await asyncio.to_thread(draw,r,key)
            self.assertEqual(Image.open(io.BytesIO(raw)).size,(1440,840))
        for user in (1,1,2):
            await image(self.s,("admin",user),r,"activity")
        self.assertEqual(len(self.s.cache),2)

    async def test_config_conflict(self):
        await self.s.configure(1,"privacy",1,[7],self.now)
        with self.assertRaises(ShopError):
            await self.s.configure(2,"privacy",1,[5],self.now)
        with self.assertRaises(ShopError):
            await self.s.configure(1,"privacy",2,[1],self.now)
        self.assertEqual((await self.s.config())[1],7)

    async def test_upgrade(self):
        folder=self.path/"old"
        folder.mkdir()
        for f in sorted(MIGRATIONS.glob("*.sql"))[:9]:
            shutil.copy(f,folder)
        db=Database(self.path/"old.db")
        await db.initialize(1,folder)
        await db.compact(1,23,True)
        await db.initialize(1)
        self.assertTrue(await db.compact(1,23))
        self.assertTrue(await db.healthy())

    async def test_notification_off(self):
        await self.s.tx(lambda c:c.execute("INSERT INTO xp_notifications VALUES('1','1','both','dm')").rowcount)
        await disable_notifications(self.s,1)
        self.assertEqual(await self.s.read_snapshot(lambda c:c.execute("SELECT mode FROM xp_notifications").fetchone()),("off",))

    def channel(self):
        guild=NS(id=1,me=NS(id=5),default_role=NS(id=1),members=[],chunked=True)
        channel=NS(id=2,guild=guild,type=discord.ChannelType.text,overwrites={},send=AsyncMock(return_value=NS(id=22)))
        channel.permissions_for=lambda m:discord.Permissions.all() if m==guild.me else discord.Permissions.none()
        guild.get_channel=lambda n:channel
        async def history(**kw):
            for m in getattr(channel,"posted",[]):
                yield m
        channel.history=history
        return guild,channel

    async def test_report_permissions(self):
        g,ch=self.channel()
        self.assertTrue(secure(ch,g))
        ch.permissions_for=lambda m:discord.Permissions.all()
        self.assertFalse(secure(ch,g))
        g.chunked=False
        self.assertFalse(secure(ch,g))

    async def test_weekly_once(self):
        g,ch=self.channel()
        t=period_start("week",self.now)
        self.assertIsNone(await Reports(self.s).tick(g,t))
        await self.s.configure(1,"week",1,[1,"2",60],t-60)
        self.assertIsNone(await Reports(self.s).tick(g,t+3599))
        await asyncio.gather(*(Reports(self.s).tick(g,t+3600) for _ in range(3)))
        await Reports(self.s).tick(g,t+4000)
        ch.send.assert_awaited_once()

    async def test_retry(self):
        g,ch=self.channel()
        t=period_start("month",self.now)
        await self.s.configure(1,"month",1,[1,"2",0],t-1)
        ch.send.side_effect=[OSError("secret"),NS(id=123)]
        self.assertEqual(await Reports(self.s).tick(g,t),"retry")
        self.assertEqual(await Reports(self.s).tick(g,t+65),"sent")
        self.assertEqual(ch.send.await_count,2)

    async def test_crash_after_post(self):
        g,ch=self.channel()
        t=period_start("week",self.now)
        await self.s.configure(1,"week",1,[1,"2",0],t-1)
        job=await Reports(self.s).reserve(t)
        ch.posted=[NS(author=g.me,id=4,embeds=[discord.Embed().set_footer(text=f"report • week • {job[1]}")])]
        self.assertEqual(await Reports(self.s).tick(g,t+601),"sent")
        ch.send.assert_not_awaited()
