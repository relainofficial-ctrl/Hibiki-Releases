import asyncio
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, call, patch

import discord

from bot.client import Bot
from bot.config import Config, ConfigError
from bot.registry import ACTIONS, PANEL_ONLY, synchronize


def remote(names):
    return [SimpleNamespace(name=name, type=discord.AppCommandType.chat_input) for name in names]


class Registration(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addAsyncCleanup(asyncio.get_running_loop().shutdown_default_executor)
        root = Path(tmp.name)
        self.bot = await self.enterAsyncContext(Bot(Config("dummy", 12, "Test", root, root)))
        self.tree = self.bot.tree
        self.target = self.bot.target
        self.four = remote(["admin", "menu", "help", "ping"])
        self.fetch = AsyncMock()
        self.sync = AsyncMock(return_value=self.four)
        self.enterContext(patch.object(self.tree, "fetch_commands", self.fetch))
        self.enterContext(patch.object(self.tree, "sync", self.sync))

    async def test_beta10_to_four_and_resync(self):
        self.fetch.side_effect = [remote(ACTIONS), [], self.four, self.four, [], self.four]
        await self.bot.setup_hook()
        self.sync.assert_awaited_once_with(guild=self.target)
        self.assertEqual(self.fetch.await_args_list, [call(guild=self.target), call(), call(guild=self.target)])
        self.assertEqual({c.name for c in self.tree.get_commands(guild=self.target)},
                         {"admin", "menu", "help", "ping"})
        self.assertEqual(len(PANEL_ONLY), 16)
        for name in PANEL_ONLY:
            self.assertIsNone(self.tree.get_command(name, guild=self.target))
            self.assertIsNotNone(self.bot.actions[name].binding)
        await synchronize(self.bot)
        self.assertEqual(self.sync.await_args_list, [call(guild=self.target)] * 2)

    async def test_scope_collisions_abort_before_write(self):
        await self.bot.load_modules()
        context = SimpleNamespace(name="menu", type=discord.AppCommandType.user)
        for local, global_ in [(remote(["external"]), []), ([context], []), ([], remote(["wallet"]))]:
            self.fetch.side_effect = [local, global_]
            with self.assertRaises(ConfigError):
                await synchronize(self.bot)
        self.sync.assert_not_awaited()

    async def test_partial_or_stale_remote_is_not_success(self):
        await self.bot.load_modules()
        for result in [self.four[:-1], remote(ACTIONS), self.four[:3] + self.four[:1]]:
            self.fetch.side_effect = [[], [], result]
            with self.assertRaises(ConfigError):
                await synchronize(self.bot)

    async def test_incomplete_local_tree_refuses_sync(self):
        await self.bot.load_modules()
        self.tree.remove_command("admin", guild=self.target)
        with self.assertRaises(ConfigError):
            await synchronize(self.bot)
        self.fetch.assert_not_awaited()
        self.sync.assert_not_awaited()

    def test_no_retired_command_prompts(self):
        import re
        pattern = re.compile(r"/(?:" + "|".join(PANEL_ONLY) + r")(?![a-zA-Z0-9_./-])")
        for module in (Path(__file__).resolve().parents[1] / "bot").rglob("*.py"):
            for line in module.read_text(encoding="utf8").splitlines():
                if re.search(r"[ぁ-龯]", line):
                    self.assertIsNone(pattern.search(line), module.name)
