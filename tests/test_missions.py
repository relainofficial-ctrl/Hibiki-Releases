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

from bot.activity.model import JST, local
from bot.activity.store import Ledger
from bot.db import Database, MIGRATIONS
from bot.economy.store import Economy
from bot.growth.store import GrowthStore
from bot.missions.model import DEFAULT, GRACE, KINDS, bounds, defaults, generate
from bot.missions.panels import Admin, Edit, Confirm
from bot.missions.service import MissionCog
from bot.missions.simulate import catalogue, expected, simulate
from bot.missions.store import MissionStore, Paused, validate
from bot.moderation.rules import Activity

T = int(datetime(2026, 6, 1, tzinfo=JST).timestamp())
DAY = 86400


class Generation(unittest.TestCase):
    def test_periods(self):
        for kind, days in (("day", 1), ("week", 7), ("month", 30)):
            self.assertEqual(bounds(kind, T), (T, T+days*DAY))
            self.assertEqual(bounds(kind, T-1)[1], T)
        leap = int(datetime(2028, 2, 1, tzinfo=JST).timestamp())
        self.assertEqual(bounds("month", leap)[1], leap+29*DAY)

    def test_counts_difficulty_totals(self):
        rows = catalogue()
        for kind, common, count in (("day", 1, 3), ("week", 2, 5), ("month", 3, 8)):
            shared = None
            for difficulty in (1, 2, 3):
                shared = None
                for seed in range(30):
                    cfg = dict(defaults(kind), difficulty=difficulty)
                    goals = generate(kind, cfg, rows, str(seed), 30)
                    self.assertEqual(len(goals), count+1)
                    self.assertEqual(sum(g.common for g in goals[:-1]), common)
                    self.assertEqual(len({g.label() for g in goals}), len(goals))
                    self.assertEqual((sum(g.xp for g in goals), sum(g.coins for g in goals)), DEFAULT[kind])
                    if shared:
                        self.assertEqual(goals[:common], shared)
                    shared = goals[:common]
                    self.assertFalse(any(g.target <= 0 for g in goals))

    def test_personal_and_late(self):
        rows, cfg = catalogue(), defaults("month")
        variants = set()
        for seed in range(30):
            goals = generate("month", cfg, rows, str(seed), 1, daily=False)
            variants.add(tuple(g.code for g in goals))
            self.assertEqual(len(goals), 9)
            self.assertTrue(all(g.target <= 20 and g.metric != "claims" for g in goals))
            for goal in goals[:-1]:
                self.assertEqual(goal.measure(30, 0, 1, 0), goal.target)
                self.assertEqual(goal.measure(0, 90*60, 1, 0), goal.target)
        self.assertGreater(len(variants), 1)
        self.assertEqual(generate("month", cfg, rows, "1", 7, (100, 0)),
                         generate("month", cfg, rows, "1", 7, (10000, 0)))
        self.assertFalse(generate("month", cfg, rows, "1", 7, messages=False, voice=False))

    def test_invalid_settings(self):
        rows = catalogue()
        with self.assertRaises(ValueError):
            validate("month", dict(defaults("month"), templates={k: 0 for k, *_ in rows}), rows)
        with self.assertRaises(ValueError):
            validate("day", dict(defaults("day"), templates={"shop": 12}), rows)
        with self.assertRaises(ValueError):
            validate("week", dict(defaults("week"), xp=-1), rows)

    def test_simulations(self):
        rows = catalogue()
        self.assertEqual(expected(30, 120, 1), (61500, 22800))
        self.assertEqual(expected(30, 120, .5), (45582.81, 14841.41))
        baseline = simulate(30, 120, 100, rows)
        self.assertTrue(27 <= baseline[-1] <= 32)
        for rate in (50, 75, 100):
            self.assertEqual(simulate(70, 0, rate, rows), simulate(0, 210, rate, rows))
        self.assertLess(simulate(30, 120, 50, rows)[0], simulate(30, 120, 75, rows)[0])


class Missions(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)
        self.db = Database(self.path/"test.db")
        await self.db.initialize(12)
        self.s = MissionStore(self.db, 12)
        self.bank = Economy(self.db, 12)
        self.xp = GrowthStore(self.db, 12)
        self.member = NS(id=1, send=AsyncMock())
        self.bot = NS(db=self.db, target=NS(id=12), config=NS(guild_id=12, name="Test"),
                      get_guild=lambda _: NS(get_member=lambda user: self.member))
        self.cog = MissionCog(self.bot)
        self.bot.get_cog = lambda name: self.cog if name == "Missions" else None
        self.i = NS(client=self.bot, guild_id=12, user=self.member, response=AsyncMock(),
                    permissions=discord.Permissions.all(), edit_original_response=AsyncMock())
        self.i.guild=GuildStub(id=12,owner_id=self.i.user.id,get_member=lambda _:None)
        self.i.response.is_done = lambda: False

    def sql(self, sql, args=()):
        with closing(sqlite3.connect(self.db.path)) as c, c:
            return c.execute(sql, args).fetchall()

    def event(self, uid=1, stamp=T, amount=25, source="valid_message", key="a"):
        self.sql("INSERT OR IGNORE INTO activity_events VALUES(?,?,?,?,?,?,?)",
                 (key, "12", str(uid), source, stamp, amount, local(stamp).strftime("%Y-%m")))

    async def ready(self, now=T):
        await self.s.checkin(1, now)
        self.event(stamp=now)
        await self.s.process()
        return (await self.s.board(1, "day", now))[0]

    async def test_daily_concurrency_and_streak(self):
        results = await asyncio.gather(*(self.s.checkin(1, T) for _ in range(5)))
        self.assertEqual(sum(r.count for r, _ in results), 1)
        self.assertEqual(await self.bank.balance(1), 100)
        self.assertEqual((await self.xp.profile(1, T))[1], 6000)
        self.assertEqual((await self.s.checkin(1, T+DAY, "2026-06-01"))[0].count, 0)
        await self.s.checkin(1, T+DAY)
        self.assertEqual((await self.s.daily(1, T+DAY))[1:], ([1, 2], 2, 2, 2))
        await self.s.checkin(1, T+3*DAY)
        self.assertEqual((await self.s.daily(1, T+3*DAY))[1:], ([1, 2, 4], 1, 2, 3))
        self.assertEqual(await self.bank.balance(1), 300)

    async def test_midnight_streak(self):
        await self.s.checkin(1, T-1)
        await self.s.checkin(1, T)
        self.assertEqual((await self.s.daily(1, T))[1:], ([1], 2, 2, 2))
        self.assertEqual((await self.xp.profile(1, T))[2], 6000)

    async def test_assignment_stable(self):
        first = await self.s.board(1, "month", T)
        other = MissionStore(self.db, 12)
        self.assertEqual(first, await other.board(1, "month", T+25*DAY))
        self.assertNotEqual(first[0], (await self.s.board(1, "month", T+30*DAY))[0])

    async def test_daily_mission_caps_do_not_cap_activity_rewards(self):
        self.event(amount=50)
        self.event(amount=14400, source="valid_voice", key="v")
        await self.s.process()
        await self.xp.process()
        await self.bank.process()
        self.assertEqual(self.sql("SELECT messages,voice FROM mission_periods WHERE kind='month'"), [(20, 3600)])
        self.assertEqual((await self.xp.profile(1, T))[1], (50*15+240*5)*60)
        self.assertEqual(await self.bank.balance(1), 50*3+240)

    async def test_standard_month_matches_simulation(self):
        first = None
        for d in range(30):
            t = T+d*DAY+43200
            await self.s.checkin(1, t)
            self.event(amount=30, stamp=t, key=f"m{d}")
            self.event(amount=7200, stamp=t, source="valid_voice", key=f"v{d}")
            await self.s.process()
            await self.xp.process()
            await self.bank.process()
            for kind in KINDS:
                pid = (await self.s.board(1, kind, t))[0]
                await self.s.claim(1, pid, t)
            p, total, month, _ = await self.xp.profile(1, t)
            if first is None and p.level == 100:
                first = d+1
        xp, coins, _, _, first_day = simulate(30, 120, 100, catalogue())
        self.assertEqual((total, month), (xp*60, xp*60))
        self.assertIsNone(first)
        self.assertEqual(first_day,31)
        self.assertEqual(await self.bank.balance(1), coins)
        self.assertTrue(await self.bank.audit())

    async def test_progress_recovery_and_cleanup(self):
        self.event(amount=2)
        self.event(amount=2)
        self.event(amount=720, source="valid_voice", key="v")
        self.event(source="activity_day", key="activity")
        await Ledger(self.db, 12, Mock()).prune(T+100*DAY)
        await self.cog.cog_load()
        self.cog.cog_unload()
        self.assertEqual(self.sql("SELECT messages,voice,days FROM mission_periods WHERE kind='day'"),
                         [(2, 720, 1)])
        self.assertEqual((await self.s.process())[0], 0)
        rows = (await self.s.board(1, "day", T+DAY, 0))[3]
        self.assertEqual(rows[0][3], T)
        self.assertEqual((await self.s.claim(1, 1, T+100*DAY)).count, 0)

    async def test_batch_claim_and_race(self):
        pid = await self.ready()
        self.assertEqual((await self.s.claim(2, pid, T)).count, 0)
        results = await asyncio.gather(*(self.s.claim(1, pid, T+1) for _ in range(4)))
        self.assertEqual(sum(r.count for r in results), 4)
        self.assertEqual((await self.xp.profile(1, T))[1], 400*60)
        self.assertEqual(await self.bank.balance(1), 250)
        self.assertTrue(await self.bank.audit())
        self.assertEqual((await self.s.overview("day", T))[1], (4, 4, 4))

    async def test_partial_claim_then_batch(self):
        pid = await self.ready()
        self.assertEqual((await self.s.claim(1, pid, T, 0)).xp, 80)
        result = await self.s.claim(1, pid, T)
        self.assertEqual((result.count, result.xp, result.coins), (3, 220, 110))
        self.assertFalse((await self.s.claim(1, pid, T)).count)

    async def test_grace_and_attribution(self):
        pid = await self.ready(T-3600)
        self.assertEqual((await self.s.claim(1, pid, T+GRACE-1)).count, 4)
        self.assertEqual((await self.xp.profile(1, T))[2], 0)
        self.assertEqual((await self.xp.profile(1, T-1))[2], 400*60)
        self.assertEqual((await self.bank.report(1, T-1))["month"], 250)
        self.assertEqual((await self.bank.report(1, T))["month"], 0)

    async def test_expired(self):
        pid = await self.ready(T-3600)
        self.assertFalse((await self.s.claim(1, pid, T+GRACE)).count)
        self.assertEqual(await self.bank.balance(1), 100)

    async def test_atomic_failure_and_retry(self):
        pid = await self.ready()
        self.sql("""CREATE TRIGGER block_coin BEFORE INSERT ON coin_transactions
                    WHEN NEW.source='quest_day' AND NEW.amount='30'
                    BEGIN SELECT RAISE(ABORT,'simulated'); END""")
        with self.assertRaises(sqlite3.IntegrityError):
            await self.s.claim(1, pid, T)
        self.assertEqual((await self.xp.profile(1, T))[1], 6000)
        self.assertEqual(await self.bank.balance(1), 100)
        self.assertTrue((await self.s.overview("day", T))[2])
        self.sql("DROP TRIGGER block_coin")
        self.assertEqual((await MissionStore(self.db, 12).claim(1, pid, T)).count, 4)

    async def test_disabled_service(self):
        await self.xp.configure(0, 0, 15, 5)
        with self.assertRaises(Paused):
            await self.s.checkin(1, T)
        self.assertEqual((await self.s.daily(1, T))[-1], 0)
        self.assertEqual(await self.bank.balance(1), 0)

    async def test_auto_prestige(self):
        await self.xp.change(1, 0)
        self.event(amount=4315)
        await self.xp.process()
        result, _ = await self.s.checkin(1, T)
        self.assertEqual((result.after.prestige, result.after.progress), (1, 25*60))
        self.assertEqual((await self.xp.profile(1, T))[1], 64825*60)

    async def test_next_period_config(self):
        for kind, days in (("check", 1), ("day", 1), ("week", 7), ("month", 30)):
            cfg = dict(defaults(kind), enabled=False)
            self.assertTrue(await self.s.schedule(kind, cfg, 5, 0, T))
            self.assertFalse(await self.s.schedule(kind, cfg, 5, 0, T))
            self.assertTrue((await self.s.settings(kind, T))[0]["enabled"])
            self.assertFalse((await self.s.settings(kind, T+days*DAY))[0]["enabled"])
        self.assertEqual((await self.s.checkin(1, T+DAY))[0].count, 0)
        self.assertIsNone(await self.s.board(1, "month", T+30*DAY))

    async def test_admin_checks(self):
        _, cfg, rev, end, rows = await self.s.settings("day", T)
        admin = Admin(1, "day", cfg, rev, end, rows)
        self.i.guild.owner_id = 99999
        for view in (admin, Edit(admin), Edit(admin, "chat"), Confirm(admin, cfg)):
            self.assertFalse(await view.interaction_check(self.i))

    async def test_notifications(self):
        await self.cog.remind(T)
        self.member.send.assert_not_awaited()
        await self.cog.prefs(1, daily=True, available=True)
        await self.cog.remind(T)
        await self.cog.remind(T+1)
        self.member.send.assert_awaited_once()
        await self.cog.after(1, None, [("day","test")])
        self.assertEqual(self.member.send.await_count, 2)

    async def test_upgrade_from_005(self):
        old = self.path/"old"
        old.mkdir()
        for path in sorted(MIGRATIONS.glob("*.sql"))[:5]:
            copy(path, old)
        db = Database(self.path/"before.db")
        await db.initialize(12, old)
        ledger = Ledger(db, 12, Mock())
        await ledger.message(Activity(12, 1, 1, (), 5, T, text="before"))
        await GrowthStore(db, 12).process()
        await Economy(db, 12).process()
        await db.initialize(12)
        await db.initialize(12)
        s = MissionStore(db, 12)
        self.assertEqual((await s.process())[0], 0)
        self.assertEqual(await Economy(db, 12).balance(1), 3)
        self.assertEqual((await GrowthStore(db, 12).profile(1, T))[1], 900)
        await ledger.message(Activity(12, 1, 2, (), 5, T+70, text="after"))
        self.assertEqual((await s.process())[0], 1)
        self.assertEqual((await s.board(1, "day", T+70))[3][0][2], 1)
