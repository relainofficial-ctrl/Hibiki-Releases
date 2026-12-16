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



class Interface(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        # LIFO: close the bot, drain SQLite workers, then remove the database.
        # Cancelling a to_thread awaiter does not stop an active worker on Windows.
        self.addAsyncCleanup(asyncio.get_running_loop().shutdown_default_executor)
        path=Path(tmp.name)
        self.bot=await self.enterAsyncContext(Bot(Config("dummy",12,"Test",path,path)))
        await self.bot.load_modules()
        self.i=NS(client=self.bot,guild_id=12,user=NS(id=44,display_name="テスト"),
            permissions=discord.Permissions.all(),response=AsyncMock(),edit_original_response=AsyncMock())
        self.i.guild=GuildStub(id=12,owner_id=self.i.user.id,get_member=lambda _:None)
        self.i.response.is_done=lambda:False
        self.s=self.bot.get_cog("BotHealth").store

    async def invoke(self,name):
        cmd=self.bot.actions[name]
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

    async def test_menu_and_settings(self):
        self.i.guild.owner_id = 99999
        view=(await self.invoke("menu"))["view"]
        self.validate(view)
        select=view.children[0]
        self.assertFalse(any(x.value=="admin" for x in select.options))
        self.assertNotIn("settings",{o.value for o in select.options})
        await next(b for b in view.children if getattr(b,"label",None)=="個人設定").callback(self.i)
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
        diag=self.bot.get_cog("BotHealth").diagnostics
        with patch.object(self.s,"read_snapshot",wraps=self.s.read_snapshot) as read:
            await self.invoke("status")
            self.assertEqual(read.await_count,1)

