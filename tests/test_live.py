from types import SimpleNamespace as GuildStub
import io
import os
import sqlite3
import tempfile
import unittest
from contextlib import closing,redirect_stdout
from pathlib import Path
from types import SimpleNamespace as Obj
from unittest.mock import AsyncMock,patch
from urllib.parse import urlsplit,parse_qs

import discord

from bot.access import edit_image,Panel
from bot.config import Config,ConfigError
from bot.extensions.navigation import route
from bot.live import EXPECTED,MINIMUM,LiveBot,check_flags,directories,invite,prepare,session
from bot.operations import location


class LiveTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name).resolve()
        self.data,self.logs=directories(self.root)
        self.config=Config("offline",12,"検証",self.data,self.logs)

    def test_invite(self):
        q=parse_qs(urlsplit(invite(90,12)).query)
        self.assertEqual(q["guild_id"],["12"])
        self.assertEqual(q["disable_guild_select"],["true"])
        self.assertEqual(q["scope"],["bot applications.commands"])
        p=discord.Permissions(int(q["permissions"][0]))
        self.assertTrue(all(getattr(p,key) for key in MINIMUM))
        self.assertEqual(p.value,117760)
        self.assertFalse(p.administrator or p.ban_members or p.kick_members or p.manage_roles)

    def test_flags(self):
        check_flags(Obj(gateway_guild_members_limited=True,gateway_message_content=True))
        with self.assertRaises(ConfigError):
            check_flags(Obj(gateway_guild_members=True))

    async def test_sandbox(self):
        await prepare(self.data)
        with closing(sqlite3.connect(self.data/"bot.sqlite3")) as c:
            self.assertEqual(c.execute("select count(*) from guild_settings").fetchone(),(0,))
        await prepare(self.data,12)
        await prepare(self.data,12)
        with self.assertRaises(ConfigError):
            await prepare(self.data,13)
        self.assertFalse((self.root/"data/bot.sqlite3").exists())

    async def test_offline_no_secret(self):
        (self.root/".env.live").write_text("DISCORD_TOKEN=mock-secret\nGUILD_ID=12\nDISCORD_APPLICATION_ID=90")
        output=io.StringIO()
        with patch.dict(os.environ,BOT_OPERATIONS="test",LIVE_MODERATION_VERIFIED="1"),redirect_stdout(output),patch.object(
                discord.Client,"login",AsyncMock()) as login:
            await session(Obj(invite=True,connect=False),self.root)
            login.assert_not_awaited()
            self.assertIsNone(location())
            self.assertEqual(os.environ["LIVE_MODERATION_VERIFIED"],"0")
        self.assertNotIn("mock-secret",output.getvalue())
        self.assertIn("client_id=90",output.getvalue())

    async def test_missing(self):
        with patch.dict(os.environ,clear=True),redirect_stdout(io.StringIO()),patch.object(LiveBot,"start") as start:
            with self.assertRaises(ConfigError):
                await session(Obj(invite=False,connect=True),self.root)
            start.assert_not_called()

    async def test_fallback(self):
        for status in (400,403,413):
            exc=discord.HTTPException(Obj(status=status,reason="mock"),"error")
            i=Obj(edit_original_response=AsyncMock(side_effect=[exc,None]))
            embed=discord.Embed(title="集計").set_image(url="attachment://chart.png")
            await edit_image(i,embed=embed,attachments=[object()])
            fallback=i.edit_original_response.await_args.kwargs
            self.assertFalse(fallback["attachments"])
            self.assertFalse(fallback["embed"].image.url)
            self.assertEqual(fallback["embed"].title,"集計")
            self.assertEqual(i.edit_original_response.await_count,2)

    async def test_no_blind_save(self):
        exc=discord.HTTPException(Obj(status=413,reason="mock"),"size")
        i=Obj(edit_original_response=AsyncMock(side_effect=[exc,None]))
        await edit_image(i,embed=None,attachments=[object()],view=object())
        self.assertIsNone(i.edit_original_response.await_args.kwargs["view"])

    async def test_expiry_boundary(self):
        view=Panel(5)
        view.add_item(discord.ui.Button(label="確認"))
        custom=view.to_components()[0]["components"][0]["custom_id"]
        self.assertEqual(int(custom.split(".")[1]),view.deadline)
        with patch("bot.access.time.time",return_value=view.deadline):
            self.assertFalse(await view.interaction_check(Obj(data={"custom_id":custom})))

    async def test_scope_guard(self):
        async with LiveBot(self.config,90) as b:
            b._connection.user=Obj(bot=True,id=90)
            b._connection.application_id=90
            b._application=Obj(flags=Obj(gateway_message_content=True,gateway_guild_members=True),
                               interactions_endpoint_url=None)
            me=Obj(guild_permissions=discord.Permissions.all())
            guild=Obj(fetch_member=AsyncMock(return_value=me))
            with patch.object(b,"fetch_guild",AsyncMock(return_value=guild)),patch.object(b.tree,"sync",AsyncMock()) as sync:
                with self.assertRaises(ConfigError):
                    await b.setup_hook()
                me.guild_permissions.administrator=False
                with patch.object(b.tree,"fetch_commands",AsyncMock(return_value=[Obj(name="external")])):
                    with self.assertRaises(ConfigError):
                        await b.setup_hook()
                sync.assert_not_awaited()

    async def test_all_commands(self):
        async with LiveBot(self.config,90) as b:
            await b.load_modules()
            self.assertFalse(b.moderation_verified)
            commands=b.tree.get_commands(guild=b.target)
            self.assertEqual({c.name for c in commands},EXPECTED)
            self.assertEqual(len(b.actions),21)
            for cmd in b.actions.values():
                with self.subTest(name=cmd.name):
                    user=Obj(id=42,display_name="日本語テスト長い名前"*4,bot=False)
                    i=Obj(user=user,guild_id=12,client=b,response=AsyncMock(),permissions=discord.Permissions.all(),
                          edit_original_response=AsyncMock())
                    i.guild=GuildStub(id=12,owner_id=i.user.id,get_member=lambda _:None)
                    i.response.is_done=lambda:False
                    self.assertTrue(await b.tree.interaction_check(i))
                    self.assertTrue(await cmd._check_can_run(i))
                    await cmd.callback(cmd.binding,i)
                    if cmd.name=="ping":
                        self.assertTrue(i.response.send_message.await_args.kwargs["ephemeral"])
                        continue
                    i.response.defer.assert_awaited_once_with(ephemeral=True)
                    result=i.edit_original_response.await_args.kwargs
                    if result.get("embed"):
                        self.assertLessEqual(len(result["embed"]),6000)
                    if result.get("view"):
                        self.assertLessEqual(len(result["view"].to_components()),5)
            for key in ("activity","growth","missions"):
                i.response.reset_mock()
                await route(i,key)
                i.response.defer.assert_awaited_once()
                self.assertTrue(i.edit_original_response.await_args.kwargs["view"].admin)
