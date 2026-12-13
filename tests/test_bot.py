from types import SimpleNamespace as GuildStub
import asyncio
import logging
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import discord

from bot.__main__ import run
from bot.client import Bot
from bot.config import Config, ConfigError
from bot.logs import SafeFormatter


class Startup(unittest.TestCase):
    def test_offline_rotation(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            log = folder / "bot.log"
            log.write_bytes(b"x" * 2_000_000)
            env = dict(os.environ, DISCORD_TOKEN="dummy", GUILD_ID="12",
                       DATA_DIR=tmp, LOG_DIR=tmp, PYTHONUTF8="1", PYTHONPATH=str(Path.cwd()))
            result = subprocess.run([sys.executable, "-m", "bot", "--check"], cwd=tmp,
                                    env=env, capture_output=True, timeout=15)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual((folder / "bot.log.1").stat().st_size, 2_000_000)
            self.assertIn("初期化完了", log.read_text(encoding="utf8"))
            self.assertNotIn("dummy", log.read_text(encoding="utf8"))

    def test_missing_token(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = dict(os.environ, DISCORD_TOKEN="", PYTHONPATH=str(Path.cwd()), PYTHONUTF8="1")
            result = subprocess.run([sys.executable, "-m", "bot"], cwd=tmp,
                                    env=env, capture_output=True, encoding="utf8", timeout=15)
            self.assertEqual(result.returncode, 2, result.stderr)
            self.assertIn("未設定", result.stderr)
            self.assertFalse(list(Path(tmp).iterdir()))

    def test_bad_guild(self):
        with patch.dict(os.environ, DISCORD_TOKEN="dummy", GUILD_ID="0"):
            with self.assertRaises(ConfigError):
                Config.load()

    def test_redaction(self):
        record = logging.makeLogRecord(dict(msg="value %s", args=("dummy",)))
        self.assertNotIn("dummy", SafeFormatter("dummy").format(record))
        self.assertNotIn("dummy", repr(Config("dummy", 1, 'Test', Path(), Path())))


class Commands(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        # LIFO: close the bot, drain SQLite workers, then remove the database.
        # Cancelling a to_thread awaiter does not stop an active worker on Windows.
        self.addAsyncCleanup(asyncio.get_running_loop().shutdown_default_executor)
        path = Path(tmp.name)
        self.bot = await self.enterAsyncContext(Bot(Config("dummy", 12, "Test", path, path)))
        with patch.object(self.bot.tree, "sync", AsyncMock(return_value=[])) as sync:
            await self.bot.setup_hook()
            sync.assert_awaited_once_with(guild=self.bot.target)
        self.commands = {c.name: c for c in self.bot.tree.get_commands(guild=self.bot.target)}
        self.i = SimpleNamespace(client=self.bot, guild_id=12, user=SimpleNamespace(id=44),
                                 permissions=discord.Permissions.none(), response=AsyncMock(),
                                 edit_original_response=AsyncMock())
        self.i.guild=GuildStub(id=12,owner_id=99999,get_member=lambda _:None)
        self.i.response.is_done = lambda: False

    async def invoke(self, name):
        command = self.commands[name]
        self.assertTrue(await self.bot.tree.interaction_check(self.i))
        self.assertTrue(await command._check_can_run(self.i))
        await command.callback(command.binding, self.i)
        return self.i.edit_original_response.await_args.kwargs

    async def test_scope(self):
        self.assertEqual(set(self.commands), {"help", "admin", "ping", "settings", "status", "stats",
                                              "level", "prestige", "rank", "wallet", "daily", "mission",
                                              "shop", "inventory", "collection","profile","achievement","title","season","analytics","menu"})
        self.assertTrue(self.bot.intents.voice_states)
        self.assertEqual(self.bot.tree.get_commands(), [])
        for guild in (None, 13):
            self.i.guild_id = guild
            self.assertFalse(await self.bot.tree.interaction_check(self.i))
        self.assertTrue(self.bot.intents.message_content)
        self.assertTrue(self.bot.intents.members)
        self.assertTrue(self.bot.intents.moderation)

    async def test_admin_revocation(self):
        for name in ("admin", "status"):
            cmd = self.commands[name]
            self.assertIsNone(cmd.default_permissions)
            self.assertFalse(await cmd._check_can_run(self.i))
        self.i.guild.owner_id = self.i.user.id
        self.assertIn("v0.1.0-beta.10", str((await self.invoke("status"))["embed"].to_dict()))
        panel = (await self.invoke("admin"))["view"]
        self.assertTrue(await panel.interaction_check(self.i))
        await panel.children[0].callback(self.i)
        await panel.children[1].callback(self.i)
        options = self.i.response.edit_message.await_args.kwargs
        self.assertIn("テスト中", options["embed"].description)
        self.assertTrue(options["view"].admin)
        self.i.guild.owner_id = 99999
        self.assertFalse(await panel.interaction_check(self.i))

    async def test_preferences(self):
        help_text = (await self.invoke("help"))["embed"].description
        self.assertNotIn("/admin", help_text)
        self.assertIn("表示形式", help_text)
        panel = (await self.invoke("settings"))["view"]
        category = panel.children[0]
        with patch.object(type(category), "values", new=["display"]):
            await category.callback(self.i)
        select=self.i.edit_original_response.await_args.kwargs["view"].choose
        with patch.object(type(select), "values", new=["compact"]):
            await select.callback(self.i)
        self.assertNotIn("表示形式", (await self.invoke("help"))["embed"].description)
        self.i.user.id += 1
        self.assertFalse(await panel.interaction_check(self.i))

    async def test_ping(self):
        cmd = self.commands["ping"]
        await cmd.callback(cmd.binding, self.i)
        self.assertTrue(self.i.response.send_message.await_args.kwargs["ephemeral"])

    async def test_daily_and_mission_views(self):
        daily = (await self.invoke("daily"))["view"]
        await daily.receive.callback(self.i)
        self.assertTrue(daily.receive.disabled)
        self.assertEqual(await self.bot.get_cog("Currency").bank.balance(44), 100)
        self.assertEqual((await self.bot.get_cog("Growth").store.profile(44))[1], 6000)
        board = (await self.invoke("mission"))["view"]
        self.assertEqual(len(board.period.options), 3)
        with patch.object(type(board.period), "values", new=["month"]):
            await board.period.callback(self.i)
        self.assertEqual(board.kind, "month")
        await board.past.callback(self.i)
        self.assertEqual(board.page, 0)
        settings = (await self.invoke("settings"))["view"]
        await settings.missions.callback(self.i)
        notices = self.i.response.edit_message.await_args.kwargs["view"]
        with patch.object(type(notices.toggle), "values", new=["complete"]):
            await notices.toggle.callback(self.i)
        self.assertTrue((await self.bot.get_cog("Missions").prefs(44))["complete"])
        self.i.guild.owner_id = self.i.user.id
        admin = (await self.invoke("admin"))["view"]
        await admin.missions.callback(self.i)
        control = self.i.response.edit_message.await_args.kwargs["view"]
        await control.edit.callback(self.i)
        modal = self.i.response.send_modal.await_args.args[0]
        for field, value in zip(modal.children, ("1", "300", "150", "2")):
            field._value = value
        await modal.on_submit(self.i)
        confirm = self.i.response.edit_message.await_args.kwargs["view"]
        await confirm.apply.callback(self.i)
        self.assertTrue(self.i.response.edit_message.await_args.kwargs["view"].rev)

    async def test_season_commands(self):
        screen = await self.invoke("season")
        self.assertIn("開催中",screen["embed"].title)
        self.assertIn("5,000",screen["embed"].description)
        rank = (await self.invoke("rank"))["view"]
        self.assertEqual(len(rank.metric_select.options),16)
        await (await self.invoke("settings"))["view"].seasons.callback(self.i)
        view = self.i.edit_original_response.await_args.kwargs["view"]
        await view.children[0].callback(self.i)
        self.assertFalse((await self.bot.get_cog("SeasonSystem").store.prefs(44))["participating"])

    async def test_season_admin_revocation(self):
        self.i.guild.owner_id = self.i.user.id
        await (await self.invoke("admin"))["view"].seasons.callback(self.i)
        view = self.i.edit_original_response.await_args.kwargs["view"]
        await view.children[1].callback(self.i)
        modal = self.i.response.send_modal.await_args.args[0]
        await modal.on_submit(self.i)
        panel = self.i.edit_original_response.await_args.kwargs["view"]
        self.assertIsNot(view,panel)
        self.i.guild.owner_id = 99999
        for item in (view,modal,panel):
            self.assertFalse(await item.interaction_check(self.i))

    async def test_profile_commands(self):
        self.i.user.display_name = "やまびこ"
        for name in ("title","achievement"):
            screen = await self.invoke(name)
            self.assertIn("0/50",screen["embed"].title)
            self.assertTrue(await screen["view"].interaction_check(self.i))
        panel = await self.invoke("profile")
        self.assertEqual(panel["attachments"][0].filename,"profile.png")
        panel["attachments"][0].close()
        await panel["view"].children[0].callback(self.i)
        self.i.edit_original_response.await_args.kwargs["attachments"][0].close()
        await (await self.invoke("settings"))["view"].profiles.callback(self.i)
        settings = self.i.edit_original_response.await_args.kwargs
        self.assertIn("回収できません",settings["embed"].description)
        self.assertTrue(self.bot.get_cog("Profiles").renderer.cache)
        publish = next(b for b in settings["view"].children if getattr(b,"label","")=="公開する")
        await publish.callback(self.i)
        self.assertFalse(self.bot.get_cog("Profiles").renderer.cache)

    async def test_profile_admin_and_modal(self):
        self.i.guild.owner_id = self.i.user.id
        from bot.extensions.navigation import route
        await route(self.i,"achievements")
        view = self.i.edit_original_response.await_args.kwargs["view"]
        self.assertTrue(await view.interaction_check(self.i))
        menu = view.children[0]
        with patch.object(type(menu),"values",new=["messages_100"]):
            await menu.callback(self.i)
        modal = self.i.response.send_modal.await_args.args[0]
        await modal.on_submit(self.i)
        confirm = self.i.edit_original_response.await_args.kwargs["view"]
        self.assertIsNot(view,confirm)
        self.i.guild.owner_id = 99999
        for control in (view,modal,confirm):
            self.assertFalse(await control.interaction_check(self.i))

    async def test_profile_render_failure(self):
        self.i.user.display_name = "テスト"
        app = self.bot.get_cog("Profiles")
        with patch.object(app.renderer,"image",side_effect=ValueError):
            result = await self.invoke("profile")
        self.assertFalse(result["attachments"])
        self.assertIn("生成できません",result["content"])
        self.assertEqual(await app.store.read(lambda c:c.execute("SELECT errors FROM profile_config").fetchone()),(1,))

    async def test_profile_privacy_during_render(self):
        app = self.bot.get_cog("Profiles")
        target = SimpleNamespace(id=99,display_name="member")
        await app.store.update(99,await app.store.preferences(99),{"public":True})
        async def hide(*args):
            await app.store.update(99,await app.store.preferences(99),{"public":False})
            return b"old image"
        with patch.object(app.renderer,"image",side_effect=hide):
            command = self.commands["profile"]
            await command.callback(command.binding,self.i,target)
        self.assertFalse(self.i.edit_original_response.await_args.kwargs["attachments"])

    async def test_private_even_for_admin(self):
        self.i.guild.owner_id = self.i.user.id
        target = SimpleNamespace(id=99,display_name="private")
        command = self.commands["profile"]
        await command.callback(command.binding,self.i,target)
        response = self.i.edit_original_response.await_args.kwargs
        self.assertIn("非公開",response["content"])
        self.assertFalse(response["attachments"])

    async def test_shop_commands_and_boards(self):
        for name in ("shop","collection","inventory"):
            panel = (await self.invoke(name))["view"]
            self.assertEqual(panel.mode,name)
            self.assertTrue(await panel.interaction_check(self.i))
        rank = (await self.invoke("rank"))["view"]
        for key in ("messages","messages_month","vc","vc_month","collection"):
            with patch.object(type(rank.metric_select),"values",new=[key]):
                await rank.metric_select.callback(self.i)
            self.assertIn("対象外",self.i.edit_original_response.await_args.kwargs["embed"].description)
        self.i.guild.owner_id = self.i.user.id
        panel = (await self.invoke("admin"))["view"]
        await panel.shop.callback(self.i)
        shop = self.i.edit_original_response.await_args.kwargs["view"]
        self.i.guild.owner_id = 99999
        self.assertFalse(await shop.interaction_check(self.i))

    async def test_wallet_and_rank_views(self):
        bank = self.bot.get_cog("Currency").bank
        for n in range(7):
            await bank.grant(44, 3, "test", str(n))
        page = await self.invoke("wallet")
        self.assertIn("21 C", page["embed"].description)
        self.assertEqual(page["attachments"][0].filename, "wallet.png")
        wallet = page["view"]
        await wallet.history.callback(self.i)
        self.assertFalse(wallet.next.disabled)
        await wallet.next.callback(self.i)
        self.assertEqual(wallet.page, 1)
        self.assertTrue(wallet.next.disabled)
        settings = (await self.invoke("settings"))["view"]
        await settings.economy.callback(self.i)
        privacy = self.i.response.edit_message.await_args.kwargs["view"]
        await self.bot.db.compact(12, 44, True)
        await self.bot.get_cog("ActivityStats").ledger.visibility(44, True)
        with patch.object(type(privacy.scope), "values", new=["on"]):
            await privacy.scope.callback(self.i)
        rank = (await self.invoke("rank"))["view"]
        for key in ("balance", "earned", "season"):
            with patch.object(type(rank.metric_select), "values", new=[key]):
                await rank.metric_select.callback(self.i)
            self.assertIn("21 C", self.i.edit_original_response.await_args.kwargs["embed"].description)
        self.i.guild.owner_id = self.i.user.id
        admin = (await self.invoke("admin"))["view"]
        await admin.economy.callback(self.i)
        config = self.i.edit_original_response.await_args.kwargs["view"]
        self.assertTrue(config.admin)
        await config.check.callback(self.i)
        self.assertIn("一致しています", self.i.edit_original_response.await_args.kwargs["content"])

    async def test_growth_commands_and_settings(self):
        level = await self.invoke("level")
        self.assertEqual(level["attachments"][0].filename, "badge.png")
        self.assertIn("Lv.1", level["embed"].title)
        self.assertTrue((await self.invoke("prestige"))["view"].manual.disabled)
        rank = (await self.invoke("rank"))["view"]
        self.assertTrue(rank.next.disabled)
        await rank.toggle.callback(self.i)
        self.assertTrue(rank.monthly)
        settings = (await self.invoke("settings"))["view"]
        await settings.growth.callback(self.i)
        notices = self.i.response.edit_message.await_args.kwargs["view"]
        self.assertEqual(len(notices.children), 4)
        with patch.object(type(notices.mode), "values", new=["both"]):
            await notices.mode.callback(self.i)
        self.assertEqual(await self.bot.get_cog("Growth").store.settings(44), ("both", "dm"))
        self.i.guild.owner_id = self.i.user.id
        admin = (await self.invoke("admin"))["view"]
        await admin.growth.callback(self.i)
        config = self.i.response.edit_message.await_args.kwargs["view"]
        self.assertTrue(config.admin)
        await config.edit.callback(self.i)
        self.i.response.send_modal.assert_awaited_once()

    async def test_stats_ui_and_admin(self):
        self.i.user.display_name = "利用者"
        report = await self.invoke("stats")
        self.assertEqual(report["attachments"][0].filename, "activity.png")
        self.assertEqual(len(report["view"].period.options), 5)
        settings = (await self.invoke("settings"))["view"]
        with patch.object(type(settings.privacy), "values", new=["public"]):
            await settings.privacy.callback(self.i)
        self.assertTrue(await self.bot.get_cog("ActivityStats").ledger.can_view(55, 44))
        self.i.guild.owner_id = self.i.user.id
        view = (await self.invoke("admin"))["view"]
        await view.activity.callback(self.i)
        admin = self.i.response.edit_message.await_args.kwargs["view"]
        self.i.guild.owner_id = 99999
        self.assertFalse(await admin.interaction_check(self.i))

    async def test_dispatched_moderation_verdict(self):
        self.bot._connection.user = SimpleNamespace(id=999)
        member = SimpleNamespace(id=44, roles=[], bot=False)
        msg = SimpleNamespace(guild=SimpleNamespace(id=12, get_member=lambda uid: member),
                              channel=SimpleNamespace(id=21), author=member, webhook_id=None,
                              type=discord.MessageType.default, created_at=discord.utils.utcnow(),
                              id=99, content="discord.gg/unapproved")
        cog = self.bot.get_cog("ActivityStats")
        moderation = self.bot.get_cog("Moderation")
        moderation.store.config["test"] = True
        with patch.object(self.bot, "dispatch") as dispatch:
            await moderation.on_message(msg)
            name, activity = dispatch.call_args.args
            self.assertEqual(name, "activity_classified")
            await cog.on_activity_classified(activity)
        data = await cog.ledger.stats(44, "all", int(msg.created_at.timestamp()))
        self.assertEqual(data["totals"]["invalid"], 1)

    async def test_shutdown(self):
        entered = asyncio.Event()
        async def block(bot, token, reconnect):
            self.assertTrue(reconnect)
            entered.set()
            await asyncio.Event().wait()
        with patch.object(Bot, "start", block), patch.object(Bot, "close", AsyncMock()) as close:
            task = asyncio.create_task(run(self.bot.config))
            await asyncio.wait_for(entered.wait(), 3)
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
            close.assert_awaited_once()
