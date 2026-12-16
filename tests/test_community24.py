from types import SimpleNamespace as NS
from pathlib import Path
import asyncio, tempfile, unittest
from unittest.mock import AsyncMock
import discord
from bot.client import Bot
from bot.config import Config
from bot.permissions import grants
from bot.extensions.navigation import ADMIN,disable_notifications
from bot.maintenance import counts
from bot.panels import render
from bot.db import Database

class Community(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addAsyncCleanup(asyncio.get_running_loop().shutdown_default_executor)
        path=Path(tmp.name)
        self.bot=await self.enterAsyncContext(Bot(Config("dummy",12,"Test",path,path)))
        db=self.bot.db
        await db.initialize(12)
        def old(c):
            c.execute("INSERT INTO report_history VALUES('12','week',1,1,'7','pending',0,NULL,0,NULL)")
            c.execute("INSERT INTO mod_config VALUES('12',1,'{}')")
            c.execute("""INSERT INTO permanent_panels VALUES('p','12','5','42','admin','["analytics"]',
                       '{"title":"Hibiki"}',0,0,'xp_month',15,1,'ok','old',1,1,1)""")
            c.execute("""INSERT INTO hibiki_roles VALUES('12','mod','52','["moderation","analytics","shop"]',7)""")
        await asyncio.to_thread(db._transaction,old)
        await self.bot.load_modules()

    async def test_guild_permissions(self):
        self.assertEqual(self.bot.intents.value,discord.Intents(guilds=True,members=True,voice_states=True,guild_messages=True,message_content=True).value)
        self.assertFalse({"analytics","members","moderation","logs"} & ADMIN.keys())
        self.assertNotIn("analytics",self.bot.actions)
        for key in ["on_raw_message_edit","on_message_edit","on_member_join","on_member_remove","on_audit_log_entry_create"]:
            self.assertNotIn(key,self.bot.extra_events)

    async def test_legacy(self):
        def check(c):
            self.assertEqual(c.execute("SELECT state FROM report_history").fetchone()[0],"pending")
            self.assertEqual(c.execute("SELECT settings FROM mod_config").fetchone()[0],"{}")
            self.assertNotIn("report_history",counts(c))
            self.assertFalse(c.execute("SELECT 1 FROM sqlite_schema WHERE type='trigger' AND name LIKE 'analytics_%'").fetchone())
        await self.bot.db.read_snapshot(check)

    async def test_persistent(self):
        cog=self.bot.get_cog("Panels")
        p=(await cog.records.rows())["p"]
        self.assertEqual((p.message,p.features),(42,("admin",)))
        self.assertTrue(cog.views["p"].is_persistent())
        _,view,_=await render(self.bot,p)
        self.assertEqual([b.custom_id for b in view.children],["hub:1:p:admin"])

    async def test_access(self):
        role=NS(id=52,managed=False)
        member=NS(id=11,roles=[role],bot=False)
        i=NS(client=self.bot,guild_id=12,user=member,guild=NS(id=12,owner_id=1,get_member=lambda _:member,get_role=lambda _:role))
        self.assertEqual(await grants(i),{"shop"})
        member.roles=[]
        self.assertFalse(await grants(i))

    async def test_notifications(self):
        s=self.bot.get_cog("BotHealth").store
        await s.tx(lambda c:c.execute("INSERT INTO xp_notifications VALUES('12','1','both','dm')").rowcount)
        await disable_notifications(s,1)
        self.assertEqual(await s.read_snapshot(lambda c:c.execute("SELECT mode FROM xp_notifications").fetchone()),("off",))

    async def test_rewards_only(self):
        cog=self.bot.get_cog("ActivityStats")
        cog.ledger.message=AsyncMock()
        member=NS(id=33,bot=False,roles=[])
        self.bot._connection.user=NS(id=999)
        x=NS(id=40,guild=NS(id=12,get_member=lambda _:member),author=member,channel=NS(id=3),webhook_id=1,
             type=discord.MessageType.default,created_at=discord.utils.utcnow(),content="hello")
        await cog.on_message(x)
        x.webhook_id=None;member.bot=True
        await cog.on_message(x)
        member.bot=False;self.bot.db.paused=True
        await cog.on_message(x)
        self.bot.db.paused=False
        cog.ledger.message.assert_not_awaited()
        await cog.on_message(x)
        cog.ledger.message.assert_awaited_once()
