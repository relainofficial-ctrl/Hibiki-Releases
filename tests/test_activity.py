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
from PIL import Image

from bot.activity.charts import chart
from bot.activity.model import JST, PERIODS, Seat, period_start
from bot.activity.panel import Dashboard, Edit
from bot.activity.service import ActivityStats, Report, participants
from bot.activity.store import Ledger
from bot.db import Database, MIGRATIONS
from bot.activity.model import Activity

T = int(datetime(2026, 12, 1, 0, 0, tzinfo=JST).timestamp())
PAIR = {1: Seat(5), 2: Seat(5)}


def post(mid, offset=0, text="こんにちは", channel=5, roles=()):
    return Activity(12, 1, mid, channel, T+offset, roles, None, text)


class Statistics(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.db = Database(self.folder / "test.db")
        await self.db.initialize(12)
        self.dispatch = Mock()
        self.l = Ledger(self.db, 12, self.dispatch)
        self.bot = NS(target=NS(id=12), config=NS(guild_id=12, name="Test"),
                      db=self.db, dispatch=self.dispatch, get_cog=lambda _: NS(ledger=self.l))
        self.i = NS(user=NS(id=1, display_name="Test"), client=self.bot, guild_id=12,
                    response=AsyncMock(), edit_original_response=AsyncMock(),
                    permissions=discord.Permissions.all())
        self.i.guild=GuildStub(id=12,owner_id=self.i.user.id,get_member=lambda _:None)
        self.i.response.is_done = lambda: False

    async def totals(self, period="all", channel=None, uid=1):
        return (await self.l.stats(uid, period, T+600, channel))["totals"]

    def query(self, sql):
        with closing(sqlite3.connect(self.db.path)) as conn:
            return conn.execute(sql).fetchall()

    async def test_message_totals_and_cooldown(self):
        await self.l.message(post(1))
        await self.l.message(post(2, 59, "了解", 6))
        await self.l.message(post(3, 60, "はい", 6))
        result = await self.l.stats(1, "today", T+70)
        self.assertEqual((result["first"], result["last"]), (T, T+60))
        self.assertEqual((result["first_post"], result["last_post"]), (T, T+60))
        self.assertEqual(result["hourly"][0], [3, 0])
        self.assertEqual(result["totals"]["eligible"], 2)
        self.assertEqual((await self.totals(channel=6))["invalid"], 1)
        self.assertEqual((await self.totals(channel=6, uid=None))["messages"], 2)

    async def test_repeats_and_nonretention(self):
        await self.l.message(post(1, 0, "同じ内容を繰り返しますよ"))
        await self.l.message(post(2, 60, "同じ内容を繰り返しますね"))
        await self.l.message(post(3, 61, "同じ内容を繰り返しますよ"))
        await self.l.message(post(4, 130, "機密の本文"))
        self.assertEqual((await self.totals())["eligible"], 2)
        self.assertNotIn("機密の本文", str(self.query("SELECT * FROM activity_detail")))
        self.assertEqual(self.query("SELECT reason FROM activity_detail ORDER BY stamp"),
                         [("",), ("repeat",), ("repeat",), ("",)])

    async def test_short_conversation(self):
        self.l.cfg["cooldown"] = 0
        for n, text in enumerate(["え", "うん", "何", "OK", "!", "?", "...", "~~~"]):
            await self.l.message(post(n, n, text))
        self.assertEqual((await self.totals())["eligible"], 7)
        self.assertEqual(self.query("SELECT count(*) FROM activity_detail WHERE reason='noise'"), [(1,)])

    async def test_exclusions_and_off(self):
        self.l.cfg.update(channels=[6], roles=[7])
        await self.l.message(post(1, channel=6))
        await self.l.message(post(2, roles=(7,)))
        self.l.cfg["messages"] = False
        await self.l.message(post(3))
        self.assertFalse((await self.totals())["messages"])
        await self.l.voice({1: Seat(6), 2: Seat(4, roles=(7,))}, T)
        self.assertFalse(self.l.sessions)
        self.l.cfg["voice"] = False
        await self.l.voice(PAIR, T+1)
        self.assertFalse(self.l.sessions)

    async def test_duplicate_and_events(self):
        await asyncio.gather(*(self.l.message(post(9)) for _ in range(5)))
        restarted = Ledger(self.db, 12, self.dispatch)
        await restarted.message(post(9))
        await restarted.message(post(10, 10, "違う内容"))
        self.assertEqual((await self.totals())["messages"], 2)
        self.assertEqual((await self.totals())["eligible"], 1)
        self.assertEqual([c.args[0] for c in self.dispatch.call_args_list],
                         ["valid_message", "activity_day", "season_activity"])
        self.assertEqual(len({c.args[1].id for c in self.dispatch.call_args_list}), 3)

    async def test_voice_move_exit(self):
        await self.l.voice({}, T)
        await self.l.voice(PAIR, T+1)
        await self.l.voice({1: Seat(6), 2: Seat(6)}, T+41)
        await self.l.voice({}, T+71)
        total = await self.totals()
        self.assertEqual((total["seconds"], total["active"], total["joins"]), (70, 40, 1))
        self.assertEqual(total["longest"], 70)
        self.assertEqual((await self.totals(channel=5))["seconds"], 40)
        self.assertEqual((await self.totals(channel=6))["longest"], 30)
        self.assertEqual((await self.totals(channel=6))["joins"], 1)

    async def test_voice_people_mute_deaf_afk_bot(self):
        self.l.cfg["warmup"] = 0
        for i, seats in enumerate([{1: Seat(5), 3: Seat(5, bot=True)}, PAIR,
                {1: Seat(5, mute=True), 2: Seat(5)}, {1: Seat(5, deaf=True), 2: Seat(5)},
                {1: Seat(5, afk=True), 2: Seat(5)}, {1: Seat(5)}, {}]):
            await self.l.voice(seats, T+i*10)
        total = await self.totals()
        self.assertEqual((total["seconds"], total["active"], total["inactive"]), (60, 20, 40))
        self.assertEqual(total["peak"], 2)
        self.assertEqual((await self.totals(uid=3))["seconds"], 0)

    async def test_rejoin_and_duplicate_seconds(self):
        await self.l.voice({}, T)
        for i in range(3):
            await self.l.voice(PAIR, T+1+20*i)
            await self.l.voice({}, T+11+20*i)
        await self.l.voice({}, T+51)
        total = await self.totals()
        self.assertEqual((total["joins"], total["seconds"], total["active"]), (3, 30, 0))

    async def test_restart_and_lost_heartbeat(self):
        await self.l.voice(PAIR, T)
        await self.l.voice(PAIR, T+40)
        self.l = Ledger(self.db, 12, self.dispatch)
        await self.l.voice(PAIR, T+200, reset=True)
        await self.l.voice(PAIR, T+250)
        await self.l.voice(PAIR, T+400)
        await self.l.voice({}, T+410)
        total = await self.totals()
        self.assertEqual((total["seconds"], total["active"], total["joins"]), (100, 30, 0))

    async def test_midnight_season_and_hour_split(self):
        self.l.cfg["warmup"] = 0
        await self.l.voice(PAIR, T-20)
        await self.l.voice({}, T+10)
        await self.l.message(post(1, -1))
        await self.l.message(post(2, 61, "新しい月"))
        self.assertEqual((await self.totals("today"))["seconds"], 10)
        self.assertEqual((await self.totals("today"))["longest"], 10)
        self.assertEqual((await self.totals("season"))["messages"], 1)
        self.assertEqual((await self.totals("month"))["active"], 10)
        self.assertEqual((await self.totals("week"))["messages"], 2)
        self.assertEqual((await self.totals("7"))["days"], 2)
        self.assertEqual((await self.totals("30"))["message_days"], 2)
        self.assertEqual(self.query("SELECT DISTINCT season FROM activity_events ORDER BY season"),
                         [("2026-11",), ("2026-12",)])
        self.assertEqual(self.query("SELECT count(*) FROM activity_events WHERE kind='activity_day'"), [(4,)])
        self.assertEqual(self.query("SELECT sum(amount) FROM activity_events WHERE kind='valid_voice'"), [(60,)])
        self.assertEqual(period_start("week", T), T-86400)

    async def test_expiry(self):
        await self.l.message(post(1))
        await self.l.prune(T+100*86400)
        await self.l.message(post(1))
        self.assertEqual(self.query("SELECT count(*) FROM activity_detail"), [(0,)])
        self.assertEqual(self.query("SELECT count(*) FROM activity_events"), [(0,)])
        self.assertEqual((await self.totals())["messages"], 1)

    async def test_rejoin_after_midnight(self):
        await self.l.voice(PAIR, T-40)
        await self.l.voice({}, T+5)
        await self.l.voice(PAIR, T+10)
        await self.l.voice({}, T+30)
        self.assertEqual((await self.totals("all"))["longest"], 45)
        self.assertEqual((await self.totals("today"))["longest"], 20)
        self.assertEqual((await self.totals("today", 5))["longest"], 20)

    async def test_privacy_and_recheck(self):
        self.assertTrue(await self.l.can_view(1, 1))
        self.assertFalse(await self.l.can_view(2, 1))
        await self.l.visibility(1, True)
        report = Report(2, self.i.user)
        self.i.user = NS(id=2)
        await report.render(self.i, "7")
        self.assertTrue(self.i.edit_original_response.await_args.kwargs["attachments"])
        await self.l.visibility(1, False)
        await report.render(self.i, "30")
        self.assertEqual(self.i.edit_original_response.await_args.kwargs["attachments"], [])

    async def test_chart_each_period(self):
        await self.l.message(post(1))
        for period in PERIODS:
            data = await self.l.stats(1, period, T+60)
            png = await asyncio.to_thread(chart, data, period)
            with Image.open(png) as img:
                self.assertEqual((img.format, img.size), ("PNG", (1080, 556)))
                img.verify()

    async def test_settings_and_guard(self):
        cfg = dict(self.l.cfg, minimum=4)
        self.assertTrue(await self.l.save(0, cfg))
        self.assertFalse(await self.l.save(0, cfg))
        another = Ledger(self.db, 12, self.dispatch)
        await another.load()
        self.assertEqual(another.cfg["minimum"], 4)
        self.i.guild.owner_id = 99999
        for view in (Dashboard(1), Edit(1, self.l, "limits")):
            self.assertFalse(await view.interaction_check(self.i))

    async def test_migration_from_002(self):
        old = self.folder / "old"
        old.mkdir()
        for name in ("001_base.sql", "002_moderation.sql"):
            copy(MIGRATIONS / name, old)
        db = Database(self.folder / "old.db")
        await db.initialize(12, old)
        await db.compact(12, 1, True)
        await asyncio.to_thread(db._transaction,lambda c:c.execute("INSERT INTO mod_config VALUES('12',1,'{}')").rowcount)
        await db.initialize(12)
        await db.initialize(12)
        self.assertTrue(await db.compact(12, 1))
        self.assertEqual(await db.read_snapshot(lambda c:c.execute("SELECT count(*) FROM mod_config").fetchone()[0]), 1)
        self.assertFalse(await Ledger(db, 12, self.dispatch).visibility(1))

    async def test_gateway_recovery(self):
        state = NS(deaf=False, self_deaf=False, mute=True, self_mute=False, afk=False)
        channel = NS(id=5, voice_states={1: state, 2: state})
        guild = NS(id=12, unavailable=False, voice_channels=[channel], stage_channels=[],
                   afk_channel=None, get_member=lambda uid: NS(bot=False, roles=[]))
        self.bot.get_guild = lambda _: guild
        cog = ActivityStats(self.bot)
        self.assertTrue(participants(guild)[1].mute)
        with patch("bot.activity.service.time") as clock:
            clock.time.side_effect = [T, T+10, T+50, T+60]
            await cog.on_ready()
            await cog.sample()
            await cog.on_disconnect()
            await cog.sample()
            await cog.on_resumed()
            await cog.sample()
        self.assertEqual((await self.totals())["seconds"], 20)

    async def test_config_modal_confirmation(self):
        cog = ActivityStats(self.bot)
        self.bot.get_cog = lambda name: cog
        editor = Edit(1, cog.ledger, "limits")
        for field, value in zip(editor.children, ("90", "150", "5", "3", "60")):
            field._value = value
        await editor.on_submit(self.i)
        confirm = self.i.response.edit_message.await_args.kwargs["view"]
        self.assertEqual(cog.ledger.cfg["cooldown"], 60)
        await confirm.apply.callback(self.i)
        self.assertEqual(cog.ledger.cfg["cooldown"], 90)
        self.assertEqual(cog.ledger.cfg["minimum"], 3)

    async def test_transaction_failure(self):
        with closing(sqlite3.connect(self.db.path)) as conn:
            conn.execute("""CREATE TRIGGER rollback_event BEFORE INSERT ON activity_events
                            BEGIN SELECT RAISE(ABORT,'test'); END""")
        with self.assertRaises(sqlite3.IntegrityError):
            await self.l.message(post(1))
        self.assertEqual(self.query("SELECT count(*) FROM activity_detail"), [(0,)])
        self.assertEqual((await self.totals())["messages"], 0)
        self.dispatch.assert_not_called()
