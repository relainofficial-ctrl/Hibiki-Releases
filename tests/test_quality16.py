import asyncio
import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import patch

from bot.activity.model import JST, Seat
from bot.activity.store import Ledger
from bot.db import Database
from bot.economy.store import Economy
from bot.growth.model import CURVES, Player, advance
from bot.missions.store import MissionStore, Paused
from bot.permissions import grants
from bot.seasons.store import recover

T = int(datetime(2028, 2, 29, 23, 59, tzinfo=JST).timestamp())
DAY = 86400


class Quality(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addAsyncCleanup(asyncio.get_running_loop().shutdown_default_executor)
        self.db = Database(Path(tmp.name).resolve() / 'audit.db')
        await self.db.initialize(12)
        self.ledger = Ledger(self.db, 12, lambda *_: None)
        self.m = MissionStore(self.db, 12)
        self.bank = Economy(self.db, 12)

    async def pause(self, enabled):
        await self.m.tx(lambda c: c.execute(
            "INSERT INTO coin_config(guild,enabled) VALUES('12',?) "
            "ON CONFLICT(guild) DO UPDATE SET enabled=excluded.enabled", (enabled,)).rowcount)

    async def test_delayed_leap_day_and_next_month(self):
        await self.m.checkin(1, T-DAY)
        await self.pause(False)
        with self.assertRaises(Paused):
            await self.m.checkin(1, T)
        await self.pause(True)
        for day in (1, 2, 4):
            await self.m.checkin(1, T+day*DAY)
        for _ in range(2):
            await self.m.tx(lambda c: recover(c, '12', T+4*DAY+1))
        self.assertEqual(await self.bank.balance(1), 500)
        self.assertEqual(await self.bank.read_snapshot(lambda c: dict(c.execute(
            "SELECT season,earned FROM coin_seasons"))), {'2028-02':'200', '2028-03':'300'})
        self.assertEqual((await self.m.daily(1, T+4*DAY))[2:], (1, 4, 5))

    async def test_paused_daily_retry_queue(self):
        await self.pause(False)
        for n in range(8):
            with self.assertRaises(Paused):
                await self.m.checkin(1, T+n)
        pending = await self.bank.read_snapshot(lambda c: c.execute(
            "SELECT count(*),min(requested) FROM deferred_missions").fetchone())
        self.assertEqual(pending, (1,T))
        await self.pause(True)
        await self.m.checkin(1, T+10)
        self.assertEqual(await self.bank.read_snapshot(lambda c: c.execute(
            "SELECT count(*) FROM deferred_missions").fetchone()[0]), 0)
        self.assertEqual(await self.bank.balance(1), 100)

    async def test_role_replaced_during_policy_read(self):
        role = NS(id=99, managed=False)
        old = NS(id=22, roles=[role])
        cache = {22:old}
        guild = NS(id=12, owner_id=1, get_role=lambda _: role, get_member=cache.get)
        i = NS(guild=guild, guild_id=12, user=old, client=NS(config=NS(guild_id=12)))
        async def revoked(_):
            cache[22] = NS(id=22, roles=[])
            return {'admin':(99, {'system'}, 1)}
        with patch('bot.permissions.policy', revoked):
            self.assertEqual(await grants(i), set())

    async def test_reconnect_after_clock_reversal(self):
        seats = {1:Seat(3), 2:Seat(3)}
        for offset,reset in [(0,True),(60,False),(40,True),(90,False)]:
            await self.ledger.voice(seats,T+offset,reset=reset)
        totals = (await self.ledger.stats(1,'all',T+90))['totals']
        self.assertEqual((totals['seconds'], totals['active']), (90,30))

    async def test_wal_read_during_pending_write(self):
        with closing(sqlite3.connect(self.db.path)) as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                await asyncio.wait_for(self.ledger.stats(1,'all',T), 1)
                self.assertFalse(await asyncio.wait_for(self.ledger.visibility(1), 1))
            finally:
                conn.rollback()

    async def test_concurrent_checkin_restart(self):
        results = await asyncio.gather(*(MissionStore(self.db,12).checkin(42,T) for _ in range(20)))
        self.assertEqual(sum(r[0].count for r in results), 1)
        self.assertEqual(await self.bank.balance(42), 100)
        self.assertEqual(await self.bank.read_snapshot(lambda c: c.execute(
            "SELECT count(*) FROM xp_ledger WHERE state='done'").fetchone()[0]), 1)

    def test_all_xp_boundaries(self):
        curve = CURVES[1]
        for n, threshold in enumerate(curve[1:], 1):
            self.assertEqual(advance(Player(), threshold-1).level,n)
            self.assertEqual(advance(Player(), threshold).level,n+1)
        p = advance(Player(automatic=True), curve[-1]*10**20+59)
        self.assertEqual((p.prestige,p.progress,p.level), (10**20,59,1))

    async def test_paused_bulk_request_includes_completed_slots(self):
        from unittest.mock import AsyncMock
        from bot.missions.views import Missions
        import bot.missions.store as store
        pid = (await self.m.board(1, 'day', T-3600))[0]
        await self.m.tx(lambda c: c.execute(
            "INSERT INTO mission_completions VALUES(?,?,?)", (pid,0,T-1)).rowcount)
        await self.pause(False)
        view = Missions(1)
        view.today,view.pid = '2028-02-29',pid
        i = NS(response=AsyncMock(),client=NS(get_cog=lambda _: NS(store=self.m,after=AsyncMock())))
        with patch.object(store,'time',NS(time=lambda:T)), patch('bot.missions.views.private',AsyncMock()):
            await view.collect(i)
        pending = await self.bank.read_snapshot(lambda c: set(c.execute(
            "SELECT period,slot FROM deferred_missions")))
        self.assertEqual(pending,{(0,-1),(pid,0)})
        await self.pause(True)
        await self.m.tx(lambda c: recover(c,'12',T+9*DAY))
        self.assertEqual(await self.bank.read_snapshot(lambda c: c.execute(
            "SELECT count(*) FROM mission_rewards WHERE season='2028-02'").fetchone()[0]),2)

    async def test_leap_midnight_voice_replay_and_partial_minute(self):
        from bot.growth.store import GrowthStore
        seats = {1:Seat(3), 2:Seat(3)}
        for offset in (0, 45, 90, 90):
            await self.ledger.voice(seats,T+offset)
        for _ in range(2):
            await GrowthStore(self.db,12).process()
            await Economy(self.db,12).process()
        _,total,season,_ = await GrowthStore(self.db,12).profile(1,T+90)
        self.assertEqual((total,season),(300,150))
        self.assertEqual(await self.bank.balance(1),1)
        self.assertEqual(await self.bank.read_snapshot(lambda c: list(c.execute(
            "SELECT season,earned FROM coin_seasons WHERE member='1'"))), [('2028-03','1')])

    async def test_two_paused_days_and_retries_do_not_merge(self):
        await self.pause(False)
        for stamp in (T+59, T+60, T+61, T+59):
            with self.assertRaises(Paused):
                await self.m.checkin(1,stamp)
        await self.pause(True)
        await self.m.checkin(1,T+61)
        await self.m.tx(lambda c: recover(c,'12',T+62))
        self.assertEqual((await self.m.daily(1,T+62))[2:],(2,2,2))
        self.assertEqual(await self.bank.balance(1),200)

    async def test_snapshot_rejects_write(self):
        with self.assertRaises(sqlite3.OperationalError):
            await self.db.read_snapshot(lambda c: c.execute(
                "UPDATE guild_settings SET guild_id='22'"))
        self.assertEqual(await self.bank.read_snapshot(lambda c: c.execute(
            "SELECT guild_id FROM guild_settings").fetchone()),('12',))

    async def test_lost_response_retry_after_restart(self):
        from ops.backup import clone, integrity
        await self.bank.grant(1, 500, "test", "initial")
        await self.bank.spend(1, 100, "shop", "unique-order")
        copy = self.db.path.with_name('restored.db')
        clone(self.db.path,copy)
        self.assertEqual(integrity(copy),'12')
        restored = Economy(Database(copy),12)
        results = await asyncio.gather(*(restored.spend(1,100,"shop","unique-order") for _ in range(12)))
        self.assertTrue(all(row.duplicate for row in results))
        self.assertEqual(await restored.balance(1),400)
