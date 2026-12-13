from types import SimpleNamespace as GuildStub
import asyncio
import sqlite3
import tempfile
import time
import unittest
from contextlib import closing
from copy import deepcopy
from datetime import timedelta
from pathlib import Path
from shutil import copy
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, Mock

import discord

from bot.db import Database, MIGRATIONS
from bot.moderation.panel import Confirm, Dashboard, Editor, History, update
from bot.moderation.rules import Hit, RULES
from bot.moderation.service import Moderation, enforce
from bot.moderation.store import Store


class ModerationTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)
        self.db = Database(self.path / "db.sqlite")
        await self.db.initialize(12)
        self.bot = NS(db=self.db, target=NS(id=12), user=NS(id=100), dispatch=Mock(),
                      config=NS(guild_id=12, name="Test"))
        self.mod = Moderation(self.bot)
        self.bot.get_cog = lambda name: self.mod
        self.store = self.mod.store
        await self.store.load()
        self.member = NS(id=44, bot=False, roles=[NS(id=11)], top_role=3,
                         guild_permissions=discord.Permissions.none(),
                         send=AsyncMock(), kick=AsyncMock(), ban=AsyncMock(),
                         is_timed_out=lambda: False, timeout=AsyncMock())
        self.me = NS(id=100, top_role=4, guild_permissions=discord.Permissions.all())
        self.channel = NS(id=33, send=AsyncMock(), permissions_for=lambda m: m.guild_permissions)
        self.guild = NS(id=12, name="test", owner_id=1, me=self.me, get_member=lambda i: self.member,
                        get_channel=lambda i: self.channel if i == 33 else None)
        self.msg = NS(guild=self.guild, channel=self.channel, author=self.member, webhook_id=None,
                      content="secret-text discord.gg/notAllowed", id=123, created_at=discord.utils.utcnow(),
                      type=discord.MessageType.default, delete=AsyncMock())
        self.i = NS(client=self.bot, guild_id=12, user=NS(id=44), permissions=discord.Permissions.all(),
                    response=AsyncMock())
        self.i.guild=GuildStub(id=12,owner_id=self.i.user.id,get_member=lambda _:None)
        self.i.response.is_done = lambda: False

    async def live(self):
        cfg = deepcopy(self.store.config)
        cfg.update(test=False, channel=33)
        self.assertTrue(await self.store.save(self.store.revision, cfg, 9))

    async def test_migration_from_alpha1(self):
        old = self.path / "old"
        old.mkdir()
        copy(MIGRATIONS / "001_base.sql", old)
        db = Database(self.path / "old.db")
        await db.initialize(12, old)
        await db.compact(12, 99, True)
        await db.initialize(12)
        await db.initialize(12)
        self.assertTrue(await db.compact(12, 99))
        await Store(db, 12).load()

    async def test_test_mode_and_privacy(self):
        await self.mod.on_message(self.msg)
        self.member.send.assert_not_awaited()
        self.channel.send.assert_not_awaited()
        self.assertEqual((await self.store.history())[0][6], "テスト")
        with closing(sqlite3.connect(self.db.path)) as conn:
            self.assertNotIn("secret-text", str(conn.execute("SELECT * FROM mod_events").fetchall()))
        await self.live()
        self.msg.id += 1
        await self.mod.on_message(self.msg)
        self.member.send.assert_awaited_once()

    async def test_atomic_duplicate_and_restart(self):
        await self.live()
        self.msg.content += "\n" * 20
        await asyncio.gather(*(self.mod.on_message(self.msg) for _ in range(4)))
        restarted = Moderation(self.bot)
        await restarted.store.load()
        self.assertFalse(restarted.store.config["test"])
        await restarted.on_message(self.msg)
        self.member.send.assert_awaited_once()
        self.assertEqual(len(await restarted.store.history()), 1)
        self.assertFalse(self.bot.dispatch.call_args.args[1].valid)

    async def test_escalation_and_cooldown(self):
        await self.live()
        now = int(time.time())
        hit = Hit("invite", 1, 1, "1")
        for idx, delta, planned in [(1, 0, "warn"), (2, 16, "delete"), (3, 32, "timeout")]:
            claim = await self.store.claim(str(idx), 44, (hit,), 1, now + delta)
            self.assertEqual(claim[1], planned)
            await self.store.finish(str(idx), planned, "成功")
        self.assertEqual((await self.store.claim("4", 44, (hit,), 1, now + 33))[2], "連続検知・抑制")
        self.assertEqual((await self.store.claim("5", 44, (hit,), 1, now + 86500))[1], "warn")

    async def test_hierarchy_and_permissions(self):
        self.guild.owner_id = 44
        self.assertIn("保護", await enforce(self.msg, "ban", self.store.config))
        self.guild.owner_id = 1
        self.member.top_role = 4
        self.assertIn("階層", await enforce(self.msg, "kick", self.store.config))
        self.member.top_role = 1
        self.me.guild_permissions = discord.Permissions.none()
        for action in ("ban", "kick", "timeout", "delete"):
            self.assertEqual(await enforce(self.msg, action, self.store.config), "権限不足")
        self.member.ban.assert_not_awaited()
        self.member.kick.assert_not_awaited()

    async def test_discord_actions_and_failure(self):
        for action in ("ban", "kick", "timeout", "delete"):
            self.assertEqual(await enforce(self.msg, action, self.store.config), "成功")
        self.assertEqual(self.member.ban.await_args.kwargs["delete_message_seconds"], 0)
        self.member.send.side_effect = discord.Forbidden(NS(status=403, reason="blocked"), "no")
        self.assertIn("拒否", await enforce(self.msg, "warn", self.store.config))
        self.member.send.side_effect = discord.RateLimited(3)
        self.assertIn("再実行なし", await enforce(self.msg, "warn", self.store.config))

    async def test_exclusions(self):
        for key, value in (("roles", 11), ("channels", 33)):
            self.store.config[key] = [value]
            await self.mod.on_message(self.msg)
            self.store.config[key] = []
        self.msg.webhook_id = 42
        await self.mod.on_message(self.msg)
        self.msg.webhook_id = None
        self.member.bot = True
        await self.mod.on_message(self.msg)
        self.member.bot = False
        self.guild.id = 13
        await self.mod.on_message(self.msg)
        self.bot.dispatch.assert_not_called()
        self.assertEqual(await self.store.history(), [])

    async def test_late_audit_and_unknown(self):
        await self.live()
        self.store.config["severe"] = "ban"
        for actor in (44, None):
            for n in range(3):
                entry = NS(guild=self.guild, user_id=actor, user=None, action=discord.AuditLogAction.kick,
                           created_at=discord.utils.utcnow() - timedelta(minutes=3), id=n + (10 if actor is None else 0))
                await self.mod.on_audit_log_entry_create(entry)
        self.assertIn("監査遅延", (await self.store.history())[1][3])
        self.assertIn("実行者不明", (await self.store.history())[0][3])
        self.member.ban.assert_not_awaited()
        self.channel.send.assert_awaited_once()

    async def test_retention_and_revision(self):
        await self.live()
        self.assertFalse(await self.store.save(0, {}, 7))
        await self.mod.on_message(self.msg)
        with closing(sqlite3.connect(self.db.path)) as conn:
            conn.execute("UPDATE mod_events SET detected_at=0")
            conn.execute("UPDATE mod_changes SET changed_at=0")
            conn.commit()
        await self.store.prune()
        self.assertFalse(await self.store.history())
        self.assertFalse(await self.store.history(True))

    async def test_interactions(self):
        dashboard = Dashboard(44, self.mod)
        await dashboard.toggle.callback(self.i)
        view = self.i.response.edit_message.await_args.kwargs["view"]
        self.assertIsInstance(view, Confirm)
        self.assertTrue(self.store.config["test"])
        await view.apply.callback(self.i)
        self.assertFalse(self.store.config["test"])
        await History(44, self.mod, True).render(self.i)
        for key in [*RULES, "policy", "exclude", "lists", "logs"]:
            editor = Editor(44, self.mod, key)
            self.assertTrue(await editor.interaction_check(self.i))
            self.assertLessEqual(len(editor.to_dict()["components"]), 5)
        self.i.guild.owner_id = 99999
        for item in (dashboard, view, editor):
            self.assertFalse(await item.interaction_check(self.i))

    async def test_editor_validation(self):
        cfg = self.store.config
        new = update(cfg, "lists", ["abc,例", "https://discord.gg/AbC"], self.guild)
        self.assertEqual(new["allowed"], ["AbC"])
        with self.assertRaises(ValueError):
            update(cfg, "flood", ["1", "0", "3", "2"], self.guild)
        new = update(cfg, "policy", ["警告,タイムアウト,キック", "BAN", "10"], self.guild)
        self.assertEqual(new["steps"][-1], "kick")
        self.assertEqual(new["severe"], "ban")

    async def test_join_alert_only(self):
        await self.live()
        self.store.config["rules"]["join"][1] = 2
        self.member.guild = self.guild
        self.member.joined_at = discord.utils.utcnow()
        await self.mod.on_member_join(self.member)
        self.member.id += 1
        await self.mod.on_member_join(self.member)
        self.channel.send.assert_awaited_once()
        self.assertEqual((await self.store.history())[0][6], "通知のみ")
        self.member.timeout.assert_not_awaited()

    async def test_reconnect_and_activity(self):
        self.msg.created_at -= timedelta(minutes=1)
        await self.mod.on_message(self.msg)
        self.bot.dispatch.assert_not_called()
        self.msg.created_at = discord.utils.utcnow()
        self.msg.content = "こんにちは"
        await self.mod.on_message(self.msg)
        self.assertTrue(self.bot.dispatch.call_args.args[1].valid)
        self.assertFalse(await self.store.history())

    async def test_uncertain_restart_never_replays(self):
        await self.live()
        hit = Hit("words", 1, 1, "1")
        await self.store.claim("msg:123", 44, (hit,), 1, int(time.time()))
        restarted = Moderation(self.bot)
        await restarted.store.load()
        await restarted.on_message(self.msg)
        self.member.send.assert_not_awaited()
        self.assertEqual((await restarted.store.history())[0][6], "中断・結果不明")

    async def test_live_severe_requires_explicit_setting(self):
        await self.live()
        self.store.config["rules"]["invite"][3] = 3
        await self.mod.on_message(self.msg)
        self.member.timeout.assert_awaited_once()
        self.member.kick.assert_not_awaited()
        self.member.ban.assert_not_awaited()

    async def test_modal_requires_confirmation(self):
        editor = Editor(44, self.mod, "words")
        for item, value in zip(editor.children, ("1", "2", "3")):
            item._value = value
        self.i.guild = self.guild
        await editor.on_submit(self.i)
        view = self.i.response.edit_message.await_args.kwargs["view"]
        self.assertIsInstance(view, Confirm)
        self.assertEqual(self.store.revision, 0)
        await view.apply.callback(self.i)
        self.assertEqual(self.store.config["rules"]["words"], [True, 2, 0, 3])
