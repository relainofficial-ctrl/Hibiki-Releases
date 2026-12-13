from types import SimpleNamespace as GuildStub
import asyncio
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock,patch,Mock

import discord
from bot.client import Bot
from bot.config import Config
from bot.extensions.navigation import ADMIN,route
from bot.analytics.views import settings


class Interface(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        # LIFO: close the bot, drain SQLite workers, then remove the database.
        # Cancelling a to_thread awaiter does not stop an active worker on Windows.
        self.addAsyncCleanup(asyncio.get_running_loop().shutdown_default_executor)
        path=Path(tmp.name)
        self.bot=await self.enterAsyncContext(Bot(Config("dummy",12,"Test",path,path)))
        with patch.object(self.bot.tree,"sync",AsyncMock(return_value=[])):
            await self.bot.setup_hook()
        self.i=NS(client=self.bot,guild_id=12,user=NS(id=44,display_name="テスト"),
            permissions=discord.Permissions.all(),response=AsyncMock(),edit_original_response=AsyncMock())
        self.i.guild=GuildStub(id=12,owner_id=self.i.user.id,get_member=lambda _:None)
        self.i.response.is_done=lambda:False
        self.s=self.bot.get_cog("AnalyticsSystem").store

    async def invoke(self,name):
        cmd=self.bot.tree.get_command(name,guild=self.bot.target)
        await cmd.callback(cmd.binding,self.i)
        return self.i.edit_original_response.await_args.kwargs

    def validate(self,view):
        rows=view.to_components()
        self.assertLessEqual(len(rows),5)
        for row in rows:
            self.assertLessEqual(sum(1 if item["type"]==2 else 5 for item in row["components"]),5)
            for item in row["components"]:
                self.assertLessEqual(len(item.get("options",[])),25)
                self.assertLessEqual(len(item.get("custom_id","")),100)
        return [x for x in view.children if getattr(x,"label",None)=="ホーム"]

    async def test_all_routes(self):
        for key in ADMIN:
            with self.subTest(key=key):
                self.i.edit_original_response.reset_mock()
                self.i.response.edit_message.reset_mock()
                await route(self.i,key)
                kwargs=(self.i.edit_original_response.await_args or self.i.response.edit_message.await_args).kwargs
                self.assertLessEqual(len(kwargs["embed"]),6000)
                view=kwargs["view"]
                self.assertTrue(view.admin)
                home=self.validate(view)
                self.assertTrue(home)
                await home[0].callback(self.i)
                self.assertEqual(self.i.edit_original_response.await_args.kwargs["embed"].title,"管理パネル")

    async def test_analytics_permission(self):
        panel=await self.invoke("analytics")
        self.assertEqual(panel["attachments"][0].filename,"chart.png")
        view=panel["view"]
        self.validate(view)
        self.i.guild.owner_id = 99999
        self.assertFalse(await view.interaction_check(self.i))
        cmd=self.bot.tree.get_command("analytics",guild=self.bot.target)
        self.assertFalse(await cmd._check_can_run(self.i))
        self.i.guild.owner_id = self.i.user.id
        self.i.user.id=84
        self.assertFalse(await view.interaction_check(self.i))

    async def test_analytics_select(self):
        view=(await self.invoke("analytics"))["view"]
        for pos,value in ((0,"messages"),(1,"90"),(2,"economy")):
            menu=view.children[pos]
            menu._values=[value]
            await menu.callback(self.i)
            view=self.i.edit_original_response.await_args.kwargs["view"]
            self.validate(view)
        await settings(self.i)
        view=self.i.edit_original_response.await_args.kwargs["view"]
        self.validate(view)

    async def test_menu_and_settings(self):
        self.i.guild.owner_id = 99999
        view=(await self.invoke("menu"))["view"]
        self.validate(view)
        select=view.children[0]
        self.assertFalse(any(x.value=="admin" for x in select.options))
        select._values=["settings"]
        await select.callback(self.i)
        screen=self.i.edit_original_response.await_args.kwargs
        self.assertEqual(screen["embed"].title,"個人設定")
        self.validate(screen["view"])
        await screen["view"].preview.callback(self.i)
        self.assertIn("非公開",self.i.edit_original_response.await_args.kwargs["content"])

    async def test_disabled(self):
        await self.s.tx(lambda c:c.execute("INSERT OR REPLACE INTO coin_config(guild,enabled) VALUES('12',0)").rowcount)
        view=(await self.invoke("menu"))["view"]
        self.assertNotIn("wallet",[x.value for x in view.children[0].options])

    async def test_expired(self):
        view=(await self.invoke("admin"))["view"]
        view.deadline=0
        self.assertFalse(await view.interaction_check(self.i))

    async def test_diagnostics(self):
        summary=(await self.invoke("status"))["embed"]
        data=str(summary.to_dict())
        for field in ["メモリ","CPU","Gateway","quick_check","キュー","モジュール","最終正常処理"]:
            self.assertIn(field,data)
        self.assertNotIn("dummy",data)
        diag=self.bot.get_cog("AnalyticsSystem").diagnostics
        with patch.object(self.s,"read_snapshot",wraps=self.s.read_snapshot) as read:
            await self.invoke("status")
            self.assertEqual(read.await_count,1)

    async def test_edited_message(self):
        mod=self.bot.get_cog("Moderation")
        member=NS(id=66,roles=[],bot=False)
        now=discord.utils.utcnow()
        guild=NS(id=12,get_member=lambda _:member)
        channel=NS(id=15,guild=guild)
        msg=NS(id=78,content="普通の投稿",type=discord.MessageType.default,channel=channel,
               guild=guild,author=member,created_at=now,edited_at=now,webhook_id=None)
        channel.fetch_message=AsyncMock(return_value=msg)
        payload=NS(guild_id=12,channel_id=15,message_id=78,data={"content":"x","edited_timestamp":now.isoformat()})
        with patch.object(mod,"bot",NS(user=NS(id=55),target=self.bot.target,dispatch=Mock(),get_channel=lambda _:channel)):
            await mod.on_message(msg)
            msg.content="discord.gg/abc"
            await mod.on_raw_message_edit(payload)
            await mod.inspect_edit(msg)
            mod.bot.dispatch.assert_called_once()
            rows=await mod.store.investigate("edit",0)
            self.assertEqual(len(rows),1)
            self.assertEqual(rows[0][-2:],("15",1))
            self.assertNotIn("abc",str(rows))
            self.assertEqual(len(await mod.store.investigate("invite",0)),1)
            self.assertFalse(await mod.store.investigate("words",0))
            msg.id=79
            await mod.on_message(msg)
            await mod.inspect_edit(msg)
            self.assertEqual(len(await mod.store.history()),2)
            self.assertEqual(len(await mod.store.investigate("edit",0)),1)
