from types import SimpleNamespace as GuildStub
import asyncio
import sqlite3
import tempfile
import unittest
from contextlib import closing
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from shutil import copy
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, Mock

import discord
from PIL import Image

from bot.activity.model import JST, Seat, local
from bot.activity.store import Ledger
from bot.db import Database, MIGRATIONS
from bot.economy.admin import Admin, Confirm, Editor
from bot.economy.chart import graph
from bot.economy.model import Config, DuplicateConflict, EconomyDisabled, InsufficientFunds
from bot.economy.service import Currency
from bot.economy.simulate import MODELS, prices, simulate
from bot.economy.store import Economy
from bot.growth.store import GrowthStore
from bot.moderation.rules import Activity, Hit

T = int(datetime(2026, 12, 1, tzinfo=JST).timestamp())


class CurrencyTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.db = Database(self.folder / "db.sqlite3")
        await self.db.initialize(12)
        self.bank = Economy(self.db, 12)
        self.xp = GrowthStore(self.db, 12)
        self.ledger = Ledger(self.db, 12, Mock())
        self.member = NS(id=1, send=AsyncMock())
        self.bot = NS(target=NS(id=12), db=self.db, config=NS(guild_id=12, name="Test"),
                      get_guild=lambda _: NS(get_member=lambda uid: self.member))
        self.cog = Currency(self.bot)
        self.bot.get_cog = lambda name: self.cog if name == "Currency" else NS(sample=AsyncMock())
        self.i = NS(client=self.bot, guild_id=12, user=self.member, permissions=discord.Permissions.all(),
                    response=AsyncMock(), edit_original_response=AsyncMock())
        self.i.guild=GuildStub(id=12,owner_id=self.i.user.id,get_member=lambda _:None)
        self.i.response.is_done = lambda: False

    def sql(self, statement, params=()):
        with closing(sqlite3.connect(self.db.path)) as c, c:
            return c.execute(statement, params).fetchall()

    def event(self, key="a", amount=1, kind="valid_message", stamp=T, user=1):
        self.sql("INSERT OR IGNORE INTO activity_events VALUES(?,?,?,?,?,?,?)",
                 (key, "12", str(user), kind, stamp, amount, local(stamp).strftime("%Y-%m")))

    async def test_real_activity_events(self):
        self.assertEqual(await self.bank.balance(1), 0)
        await self.ledger.message(Activity(12, 1, 1, (), 5, T, text="hello"))
        await self.ledger.message(Activity(12, 1, 2, (Hit("words", 1, 1, ""),), 5, T+80, text="NG"))
        self.ledger.cfg["warmup"] = 0
        await self.ledger.voice({1: Seat(5), 2: Seat(5)}, T)
        await self.ledger.voice({}, T+60)
        await self.cog.drain()
        data = await self.bank.report(1, T+80)
        self.assertEqual(data["credits"], {"valid_message": 3, "valid_voice": 1})
        self.assertEqual(data["today"], 4)
        self.assertEqual((await self.bank.overview(T+80))["wallet"].balance, 5)
        self.assertTrue(await self.bank.audit())

    async def test_activity_only(self):
        for kind in ("activity_day", "season_activity", "daily", "mission", "achievement"):
            self.event(kind, kind=kind)
        self.assertEqual((await self.bank.process())[0], 0)

    async def test_voice_partial_and_month(self):
        self.event("v1", 59, "valid_voice", T-60)
        self.event("m1", stamp=T-1)
        await self.bank.process()
        before = await self.bank.report(1, T-1)
        self.assertEqual((before["wallet"].fraction, before["today"]), (59, 3))
        self.event("v2", 2, "valid_voice", T)
        await Economy(self.db, 12).process()
        after = await self.bank.report(1, T+60)
        self.assertEqual((after["wallet"].fraction, after["wallet"].balance), (1, 4))
        self.assertEqual(after["month"], 1)
        self.assertEqual(after["monthly"], {"2026-11": 3, "2026-12": 1})
        self.assertTrue(await self.bank.audit())

    async def test_snapshot_and_switches(self):
        self.event()
        self.assertTrue(await self.bank.configure(Config(message_rate=9, voice_rate=2)))
        self.event("b")
        self.event("c", 30, "valid_voice")
        self.assertFalse(await self.bank.configure(Config()))
        self.assertTrue(await self.bank.configure(replace(await self.bank.config(), enabled=False)))
        self.event("d")
        await self.bank.process()
        self.assertEqual(await self.bank.balance(1), 13)
        self.assertEqual((await self.bank.overview())["counts"], {"done": 3, "disabled": 1})
        with self.assertRaises(EconomyDisabled):
            await self.bank.grant(1, 1, "test", "a")
        await self.xp.process()
        self.assertEqual((await self.xp.profile(1, T))[1], 45*60+150)

    async def test_no_replay_after_expiry(self):
        self.event()
        await self.bank.process()
        await self.ledger.prune(T+100*86400)
        self.assertFalse(self.sql("SELECT id FROM activity_events"))
        self.event()
        await self.bank.process()
        self.assertEqual(await self.bank.balance(1), 3)
        self.assertEqual(len(await self.bank.history(1)), 1)

    async def test_duplicate_reference(self):
        r = await self.bank.grant(1, 12, "mission", "x")
        self.assertFalse(r.duplicate)
        self.assertTrue((await self.bank.grant(1, 12, "mission", "x")).duplicate)
        with self.assertRaises(DuplicateConflict):
            await self.bank.grant(1, 13, "mission", "x")
        with self.assertRaises(DuplicateConflict):
            await self.bank.grant(2, 12, "mission", "x")
        self.assertEqual(await self.bank.balance(1), 12)

    async def test_invalid_and_insufficient(self):
        for value in (-1, 0, True, 1.5):
            with self.assertRaises(ValueError):
                await self.bank.grant(1, value, "x", "ref")
            with self.assertRaises(ValueError):
                await self.bank.spend(1, value, "x", "ref")
        self.assertFalse(await self.bank.can_spend(1, 1))
        with self.assertRaises(InsufficientFunds):
            await self.bank.spend(1, 1, "shop", "ref")
        self.assertFalse(await self.bank.history(1))

    async def test_concurrent_spending(self):
        await self.bank.grant(1, 100, "test", "seed")
        self.assertTrue(await self.bank.can_spend(1, 100))
        results = await asyncio.gather(*(self.bank.spend(1, 60, "shop", str(i)) for i in range(6)),
                                       return_exceptions=True)
        self.assertEqual(sum(isinstance(r, InsufficientFunds) for r in results), 5)
        self.assertEqual(await self.bank.balance(1), 40)
        self.assertTrue(await self.bank.audit())

    async def test_atomic_purchase(self):
        self.sql("CREATE TABLE ownership (item TEXT PRIMARY KEY)")
        await self.bank.grant(1, 100, "test", "seed")
        def fail(conn):
            conn.execute("INSERT INTO ownership VALUES('item')")
            raise RuntimeError("delivery failed")
        with self.assertRaises(RuntimeError):
            await self.bank.spend(1, 70, "shop", "order", hook=fail)
        self.assertFalse(self.sql("SELECT * FROM ownership"))
        self.assertEqual(await self.bank.balance(1), 100)
        def deliver(conn):
            conn.execute("INSERT INTO ownership VALUES('item')")
        await self.bank.spend(1, 70, "shop", "order", hook=deliver)
        result = await self.bank.spend(1, 70, "shop", "order", hook=deliver)
        self.assertTrue(result.duplicate)
        self.assertEqual(self.sql("SELECT * FROM ownership"), [("item",)])
        self.assertEqual(await self.bank.balance(1), 30)
        self.assertEqual((await self.bank.overview())["debits"], {"shop": 70})
        self.assertTrue(await self.bank.audit())

    async def test_backlog_after_restart(self):
        with closing(sqlite3.connect(self.db.path)) as c, c:
            c.executemany("INSERT INTO activity_events VALUES(?,?,?,?,?,?,?)",
                          [(str(n), "12", "1", "valid_voice", T+n, 1, "2026-12") for n in range(127)])
        await self.ledger.prune(T+100*86400)
        await self.cog.cog_load()
        await self.cog.cog_unload()
        w = (await self.bank.report(1))["wallet"]
        self.assertEqual((w.balance, w.fraction), (2, 7))
        self.assertTrue(await self.bank.audit())

    async def test_xp_independent_and_failure_recovery(self):
        self.event()
        self.event("b", stamp=T+30)
        self.sql("""CREATE TRIGGER reject_wallet BEFORE INSERT ON wallets
                    BEGIN SELECT RAISE(ABORT,'blocked'); END""")
        await self.xp.process()
        await self.bank.process()
        self.assertEqual((await self.xp.profile(1, T))[1], 30*60)
        self.assertEqual((await self.bank.overview())["counts"], {"error": 1, "pending": 1})
        self.assertFalse(await self.bank.history(1))
        self.sql("DROP TRIGGER reject_wallet")
        await self.bank.process(retry=True)
        await self.xp.process()
        self.assertEqual(await self.bank.balance(1), 6)
        self.assertEqual((await self.xp.profile(1, T))[1], 30*60)
        self.assertTrue(await self.bank.audit())

    async def test_xp_failure_no_coin_loss(self):
        self.event()
        self.sql("""CREATE TRIGGER reject_xp BEFORE INSERT ON xp_scores
                    BEGIN SELECT RAISE(ABORT,'blocked'); END""")
        await self.xp.process()
        await self.bank.process()
        self.assertEqual(await self.bank.balance(1), 3)
        self.assertEqual((await self.xp.overview())[1]["error"], 1)

    async def test_overflow_and_inspection(self):
        large = 10**70
        await self.bank.grant(1, large, "test", "1")
        await self.bank.spend(1, 1, "shop", "2")
        self.assertEqual(await self.bank.balance(1), large-1)
        self.assertTrue(await self.bank.audit())
        self.sql("UPDATE wallets SET balance='5'")
        self.assertFalse(await self.bank.audit())

    async def test_missing_transaction_detected(self):
        self.event()
        await self.bank.process()
        self.sql("DELETE FROM coin_transactions")
        self.assertFalse(await self.bank.audit())

    async def test_guild_isolation(self):
        await self.db.initialize(13)
        second = Economy(self.db, 13)
        await self.bank.grant(1, 99, "test", "seed")
        self.assertEqual(await second.balance(1), 0)
        await second.grant(1, 2, "test", "seed")
        self.assertEqual(await second.balance(1), 2)
        self.assertEqual(await self.bank.balance(1), 99)

    async def test_prestige_keeps_balance(self):
        self.event(amount=4000)
        await self.bank.process()
        await self.xp.process()
        await self.xp.change(1, 1, manual=True)
        self.assertEqual((await self.xp.profile(1, T))[0].prestige, 1)
        self.assertEqual(await self.bank.balance(1), 12000)

    async def test_rank_privacy_and_ties(self):
        for uid, count in enumerate((3, 3, 1, 200, 300), 1):
            self.event(str(uid), count, user=uid)
            if uid != 4:
                await self.ledger.visibility(uid, True)
            if uid != 5:
                await self.bank.preferences(uid, public=True)
        await self.bank.process()
        for metric in ("balance", "earned", "season"):
            rows, mine, count = await self.bank.rank(3, metric, size=2, now=T)
            self.assertEqual(([r[2] for r in rows], mine, count), ([1, 1], 3, 3))
            self.assertEqual((await self.bank.rank(4, metric, 1, 2, T))[0], [(3, 3, 3)])
        await self.bank.spend(1, 4, "shop", "order")
        self.assertEqual((await self.bank.rank(1, "balance"))[1], 2)
        self.assertEqual((await self.bank.rank(1, "earned"))[1], 1)
        await self.ledger.visibility(1, False)
        self.assertIsNone((await self.bank.rank(1, "balance"))[1])
        await self.ledger.visibility(1, True)
        self.assertFalse((await self.bank.preferences(1))[0])

    async def test_history_and_graph(self):
        for n in range(8):
            await self.bank.grant(1, 1, "test", str(n))
        self.assertEqual(len(await self.bank.history(1, 1)), 3)
        data = await self.bank.report(1)
        with Image.open(graph(data)) as image:
            self.assertEqual(image.format, "PNG")
            image.verify()

    async def test_notify_off_and_dm_failure(self):
        self.event()
        await self.cog.drain()
        self.member.send.assert_not_awaited()
        await self.bank.preferences(1, notify=True)
        self.member.send.side_effect = OSError()
        self.event("b")
        with self.assertLogs(level="WARNING"):
            await self.cog.drain()
        self.member.send.assert_awaited_once()
        self.assertEqual(await self.bank.balance(1), 6)

    async def test_admin_access_and_confirmation(self):
        self.i.guild.owner_id = 99999
        for view in (Admin(1, Config()), Editor(1, Config(), False), Confirm(1, Config())):
            self.assertFalse(await view.interaction_check(self.i))
        self.i.guild.owner_id = self.i.user.id
        editor = Editor(1, Config(), True)
        for field, value in zip(editor.children, ("星", "S", "⭐")):
            field._value = value
        await editor.on_submit(self.i)
        self.assertEqual((await self.bank.config()).name, "コイン")
        confirm = self.i.response.edit_message.await_args.kwargs["view"]
        await confirm.apply.callback(self.i)
        self.assertEqual((await self.bank.config()).name, "星")
        self.assertEqual(await self.bank.balance(1), 0)

    async def test_migration_004(self):
        old = self.folder / "old"
        old.mkdir()
        for path in sorted(MIGRATIONS.glob("*.sql"))[:4]:
            copy(path, old)
        db = Database(self.folder / "before.db")
        await db.initialize(12, old)
        ledger = Ledger(db, 12, Mock())
        xp = GrowthStore(db, 12)
        await ledger.message(Activity(12, 1, 42, (), 5, T, text="before"))
        await xp.process()
        await db.initialize(12)
        await db.initialize(12)
        bank = Economy(db, 12)
        self.assertEqual((await bank.process())[0], 0)
        self.assertEqual((await xp.profile(1, T))[1], 15*60)
        await ledger.message(Activity(12, 1, 43, (), 5, T+61, text="after"))
        await bank.process()
        self.assertEqual(await bank.balance(1), 3)
        self.assertEqual((await ledger.stats(1, "all", T+90))["totals"]["messages"], 2)

    def test_simulation(self):
        self.assertEqual([simulate(m, v) for _, m, v in MODELS],
                         [(1800, 18300), (6300, 22800), (12600, 29100)])
        self.assertEqual([p for _, p, _ in prices()], [600, 3200, 6300, 1000, 12600])
