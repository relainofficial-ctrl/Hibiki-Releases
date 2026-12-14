from types import SimpleNamespace as GuildStub
import asyncio
import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import datetime
from pathlib import Path
from shutil import copy
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, Mock, patch

import discord

from bot.activity.model import JST, Seat
from bot.activity.store import Ledger
from bot.db import Database, MIGRATIONS
from bot.growth.badge import badge, style
from bot.growth.model import CURVES, UNIT, Player, advance, thresholds
from bot.growth.service import Growth
from bot.growth.settings import Admin, Apply, Rates
from bot.growth.simulate import MODELS, simulate
from bot.growth.store import GrowthStore, season_at
from bot.growth.views import Prestige, Ranking, level_card
from bot.moderation.rules import Activity

T = int(datetime(2026, 12, 1, tzinfo=JST).timestamp())
COST = 64800 * UNIT


class Balance(unittest.TestCase):
    def test_curve(self):
        curve = CURVES[2]
        self.assertEqual(len(curve), 100)
        self.assertEqual((curve[0], curve[-1]), (0, COST))
        steps = [b-a for a, b in zip(curve, curve[1:])]
        self.assertTrue(all(0 < a < b for a, b in zip(steps, steps[1:])))
        for i, value in enumerate(curve, 1):
            self.assertEqual(advance(Player(), value).level, i)

    def test_projection(self):
        self.assertEqual([simulate(m, v, False) for _, m, v in MODELS],
                         [(9000, 34, 216), (31500, 68, 62), (63000, 98, 31)])
        self.assertEqual([simulate(m, v, True) for _, m, v in MODELS],
                         [(39000, 76, 56), (61500, 97, 33), (93000, 100, 24)])

    def test_curve_upgrade(self):
        old = advance(Player(curve=1), 40000*UNIT)
        with patch.dict(CURVES, {2: thresholds(90000, 200)}), patch("bot.growth.model.CURRENT", 2):
            self.assertEqual(advance(old).level, old.level)
            next_cycle = advance(advance(old, 20000*UNIT), manual=True)
            self.assertEqual((next_cycle.level, next_cycle.curve), (1, 2))

    def test_badge_and_large_numbers(self):
        self.assertEqual(len({style(n)[1] for n in range(7)}), 7)
        for n in (0, 5, 6, 10**60):
            self.assertEqual(badge(n).size, (160, 160))
            self.assertLess(len(style(n)[0]), 50)
        p = advance(Player(automatic=True), 10**60*COST + 22)
        self.assertEqual((p.prestige, p.progress), (10**60, 22))


class Rewards(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.db = Database(self.folder / "test.db")
        await self.db.initialize(12)
        self.store = GrowthStore(self.db, 12)
        self.ledger = Ledger(self.db, 12, Mock())
        self.member = NS(id=1, send=AsyncMock())
        self.guild = NS(get_member=lambda uid: self.member)
        self.bot = NS(db=self.db, config=NS(guild_id=12, name="Test"), target=NS(id=12),
                      get_guild=lambda uid: self.guild)
        self.cog = Growth(self.bot)
        self.bot.get_cog = lambda name: self.cog if name == "Growth" else NS(ledger=self.ledger)
        self.i = NS(client=self.bot, guild_id=12, user=self.member, permissions=discord.Permissions.all(),
                    response=AsyncMock(), edit_original_response=AsyncMock())
        self.i.guild=GuildStub(id=12,owner_id=self.i.user.id,get_member=lambda _:None)
        self.i.response.is_done = lambda: False

    def sql(self, statement, params=()):
        with closing(sqlite3.connect(self.db.path)) as c, c:
            return c.execute(statement, params).fetchall()

    def add(self, key="a", amount=1, uid=1, stamp=T, kind="valid_message"):
        self.sql("INSERT OR IGNORE INTO activity_events VALUES(?,?,?,?,?,?,?)",
                 (key, "12", str(uid), kind, stamp, amount, season_at(stamp)))

    async def profile(self, user=1, now=T):
        return await self.store.profile(user, now)

    async def test_real_confirmation_bridge(self):
        await self.ledger.message(Activity(12, 1, 22, (), 5, T, text="こんにちは"))
        await self.ledger.message(Activity(12, 1, 23, (), 5, T+1, text="了解"))
        self.ledger.cfg["warmup"] = 0
        await self.ledger.voice({1: Seat(4), 2: Seat(4)}, T)
        await self.ledger.voice({}, T+60)
        self.assertEqual((await self.store.process())[0], 3)
        p, total, month, _ = await self.profile()
        self.assertEqual((p.level, total, month), (1, 20*UNIT, 20*UNIT))
        self.assertEqual(self.sql("SELECT count(*) FROM xp_ledger"), [(3,)])

    async def test_missions_never_paid(self):
        for name in ("activity_day", "season_activity", "daily", "weekly", "mission"):
            self.add(name, kind=name)
        self.assertEqual((await self.store.process())[0], 0)
        self.assertEqual((await self.profile())[1], 0)

    async def test_fraction_season_and_restart(self):
        self.add("a", 7, stamp=T-1, kind="valid_voice")
        await self.store.process()
        self.add("b", 53, kind="valid_voice")
        await GrowthStore(self.db, 12).process()
        self.assertEqual((await self.profile())[1:3], (300, 265))
        self.assertEqual((await self.profile(now=T-1))[2], 35)

    async def test_manual_single_use_no_loss(self):
        self.add(amount=4330)
        await self.store.process()
        p, total, month, _ = await self.profile()
        self.assertEqual((p.level, p.prestige, p.progress), (100, 0, COST+150*UNIT))
        result = await asyncio.gather(*(self.store.change(1, p.revision, manual=True) for _ in range(4)))
        self.assertEqual(sum(bool(v) for v in result), 1)
        new, total2, month2, _ = await self.profile()
        self.assertEqual((new.level, new.progress, new.prestige), (2, 150*UNIT, 1))
        self.assertEqual((total, month), (total2, month2))
        self.assertIsNone(await self.store.change(1, new.revision, manual=True))
        self.add("b")
        await self.store.process()
        self.assertEqual((await self.profile())[0].progress, 165*UNIT)

    async def test_auto_multi_and_no_multiplier(self):
        await self.store.change(1, 0)
        self.add(amount=12960)
        await self.store.process()
        p = (await self.profile())[0]
        self.assertEqual((p.prestige, p.progress, p.level), (3, 0, 1))
        self.assertEqual((await self.store.history(1))[0][1:3], ("1", "3"))
        self.add("b")
        await self.store.process()
        self.assertEqual((await self.profile())[0].progress, 15*UNIT)

    async def test_toggle_with_excess(self):
        self.add(amount=9641)
        await self.store.process()
        p = (await self.profile())[0]
        self.assertEqual(p.level, 100)
        _, next_p = await self.store.change(1, p.revision)
        self.assertEqual((next_p.prestige, next_p.progress), (2, 15015*UNIT))
        self.assertFalse((await self.store.change(1, next_p.revision))[1].automatic)

    async def test_snapshot_and_disabled(self):
        self.add()
        self.assertTrue(await self.store.configure(0, 0, 33, 9))
        self.add("b")
        self.assertTrue(await self.store.configure(1, 1, 33, 9))
        self.add("c")
        self.assertFalse(await self.store.configure(0, 1, 55, 5))
        await self.store.process()
        self.assertEqual((await self.profile())[1], 48*UNIT)
        self.assertEqual((await self.store.overview())[1], {"done": 2, "disabled": 1})

    async def test_duplicate_after_prune_and_recovery(self):
        self.add()
        await self.ledger.prune(T+100*86400)
        await self.cog.drain(silent=True)
        self.add()
        await self.store.process()
        self.assertEqual((await self.profile())[1], 15*UNIT)
        self.assertEqual(self.sql("SELECT count(*) FROM xp_ledger"), [(1,)])

    async def test_concurrent_rewards(self):
        for i in range(12):
            self.add(str(i))
        await asyncio.gather(*(self.store.process() for _ in range(6)))
        self.assertEqual((await self.profile())[1], 180*UNIT)
        self.assertEqual(self.sql("SELECT sum(attempts) FROM xp_ledger"), [(12,)])

    async def test_error_rollback_and_retry(self):
        self.add()
        self.sql("""CREATE TRIGGER reject_score BEFORE INSERT ON xp_scores
                    BEGIN SELECT RAISE(ABORT,'blocked'); END""")
        await self.store.process()
        self.assertEqual((await self.profile())[0], Player())
        self.assertEqual((await self.store.overview())[3][0][0], "IntegrityError")
        self.sql("DROP TRIGGER reject_score")
        await GrowthStore(self.db, 12).process(retry=True)
        self.assertEqual((await self.profile())[1], 15*UNIT)
        self.assertFalse((await self.store.overview())[3])

    async def test_large_storage(self):
        await self.store.change(1, 0)
        self.add(amount=10**18)
        await self.store.process()
        p, units, _, _ = await self.profile()
        self.assertEqual(units, 10**18*15*UNIT)
        self.assertEqual(p.prestige, units//COST)
        self.assertEqual(p.progress, units%COST)

    async def test_rank_pages_privacy_and_ties(self):
        for uid, amount in enumerate((10, 10, 1, 100), 1):
            self.add(str(uid), amount, uid)
            if uid != 4:
                await self.ledger.visibility(uid, True)
        await self.store.process()
        entries, mine, count = await self.store.rank(3, size=2)
        self.assertEqual(([r[2] for r in entries], mine, count), ([1, 1], 3, 3))
        self.assertEqual((await self.store.rank(4, "2026-12", 1, 2))[0], [(3, 900, 3)])
        self.assertIsNone((await self.store.rank(4))[1])
        await self.ledger.visibility(1, False)
        self.assertEqual((await self.store.rank(3))[1], 2)
        self.assertEqual((await self.store.rank(3, "2026-11"))[2], 0)
        await Ranking(1).render(self.i)
        self.assertNotIn("<@4>", self.i.edit_original_response.await_args.kwargs["embed"].description)

    async def test_notify_failure_isolated_and_coalesced(self):
        await self.store.settings(1, mode="both")
        self.member.send.side_effect = OSError()
        self.add("a", 100)
        self.add("b", 100)
        with self.assertLogs(level="WARNING"):
            await self.cog.drain()
        self.member.send.assert_awaited_once()
        p, total, _, _ = await self.profile()
        self.assertGreater(p.level, 2)
        self.assertEqual(total, 3000*UNIT)
        self.assertIn("Lv.1 →", self.member.send.await_args.kwargs["embed"].description)
        await self.store.settings(1, mode="off")
        await self.cog.notify(1, Player(), p)
        self.member.send.assert_awaited_once()

    async def test_admin_checks(self):
        self.i.guild.owner_id = 99999
        cfg = (0, 1, 15, 5)
        for view in (Admin(1, cfg), Rates(1, cfg), Apply(1, 0, cfg[1:])):
            self.assertFalse(await view.interaction_check(self.i))
        self.i.guild.owner_id = self.i.user.id
        modal = Rates(1, cfg)
        self.assertTrue(await modal.interaction_check(self.i))
        for child, value in zip(modal.children, ["1", "25", "10"]):
            child._value = value
        await modal.on_submit(self.i)
        self.assertIsInstance(self.i.response.edit_message.await_args.kwargs["view"], Apply)
        self.assertEqual((await self.store.overview())[0], cfg)

    async def test_channel_notification_respects_privacy(self):
        sender = NS(send=AsyncMock(), permissions_for=lambda user: discord.Permissions.all())
        self.guild.get_channel = lambda uid: sender
        await self.store.settings(1, mode="level", destination="123")
        before = Player()
        after = advance(before, 1000*UNIT)
        await self.cog.notify(1, before, after)
        sender.send.assert_not_awaited()
        await self.ledger.visibility(1, True)
        await self.cog.notify(1, before, after)
        sender.send.assert_awaited_once()

    async def test_recovery_spans_batches(self):
        with closing(sqlite3.connect(self.db.path)) as conn, conn:
            conn.executemany("INSERT INTO activity_events VALUES(?,?,?,?,?,?,?)",
                             [(f"v{i}", "12", "1", "valid_voice", T+i, 1, "2026-12")
                              for i in range(127)])
        await self.cog.cog_load()
        await self.cog.cog_unload()
        self.assertEqual((await self.profile())[1], 127*5)
        self.assertEqual((await self.store.overview())[1], {"done": 127})

    async def test_preview_requires_confirmation(self):
        self.add(amount=4320)
        await self.store.process()
        profile = await self.profile()
        self.assertIn("Lv.100", level_card(self.bot, profile).title)
        view = Prestige(1, profile[0])
        await view.manual.callback(self.i)
        confirm = self.i.response.edit_message.await_args.kwargs["view"]
        self.assertEqual((await self.profile())[0].prestige, 0)
        await confirm.apply.callback(self.i)
        new = (await self.profile())[0]
        self.assertEqual((new.level, new.prestige), (1, 1))

    async def test_upgrade_from_003(self):
        old = self.folder / "before"
        old.mkdir()
        for path in sorted(MIGRATIONS.glob("*.sql"))[:3]:
            copy(path, old)
        db = Database(self.folder / "legacy.db")
        await db.initialize(12, old)
        ledger = Ledger(db, 12, Mock())
        await ledger.visibility(1, True)
        await ledger.message(Activity(12, 1, 4, (), 5, T, text="before"))
        await db.initialize(12)
        await db.initialize(12)
        store = GrowthStore(db, 12)
        self.assertTrue(await ledger.visibility(1))
        self.assertEqual((await store.process())[0], 0)
        await ledger.message(Activity(12, 1, 5, (), 5, T+61, text="after"))
        await store.process()
        self.assertEqual((await store.profile(1, T))[1], 15*UNIT)
        self.assertEqual((await ledger.stats(1, "all", T+100))["totals"]["messages"], 2)
