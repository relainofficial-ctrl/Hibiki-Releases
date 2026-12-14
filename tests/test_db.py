import asyncio
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from shutil import copytree

from bot.db import Database, MIGRATIONS


class Storage(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Database(Path(tmp.name) / "test.db")
        await self.db.initialize(12)

    def query(self, sql):
        with closing(sqlite3.connect(self.db.path)) as conn:
            return conn.execute(sql).fetchall()

    async def test_wal_reopen(self):
        await self.db.initialize(12)
        self.assertEqual(self.query("PRAGMA journal_mode"), [("wal",)])
        self.assertEqual(self.query("SELECT version FROM schema_migrations ORDER BY version"), [(1,), (2,), (3,), (4,), (5,), (6,), (7,), (8,), (9,), (10,), (11,), (12,), (13,)])
        self.assertEqual(self.query("SELECT guild_id FROM guild_settings"), [("12",)])
        self.assertTrue(await self.db.healthy())

    async def test_rollback_and_digest(self):
        folder = copytree(MIGRATIONS, self.db.path.parent / "sql")
        bad = folder / "014_bad.sql"
        bad.write_text("CREATE TABLE unwanted(x);\nINVALID SQL;")
        with self.assertRaises(sqlite3.Error):
            await self.db.initialize(12, folder)
        self.assertFalse(self.query("SELECT name FROM sqlite_master WHERE name='unwanted'"))
        (folder / "001_base.sql").write_text("SELECT 1;")
        with self.assertRaisesRegex(RuntimeError, "Modified"):
            await self.db.initialize(12, folder)

    async def test_bound_values(self):
        user = "1'); DROP TABLE users; --"
        self.assertTrue(await self.db.compact(12, user, True))
        self.assertFalse(await self.db.compact(12, 1))
        with self.assertRaises(sqlite3.IntegrityError):
            await self.db.compact(45, 1)

    async def test_concurrent_preferences(self):
        await asyncio.gather(*(self.db.compact(12, i, True) for i in range(6)))
        self.assertEqual(self.query("SELECT COUNT(*) FROM users"), [(6,)])
