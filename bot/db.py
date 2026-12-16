import asyncio
import sqlite3
from contextvars import ContextVar

# Only the explicit drain coroutine can write past the intake barrier.
settling = ContextVar("settling", default=None)

class Paused(RuntimeError):
    pass

from contextlib import closing
from hashlib import sha256
from pathlib import Path

MIGRATIONS = Path(__file__).with_name("migrations")


class Database:
    def __init__(self, path: Path):
        self.path = path
        self.paused = False

    def _transaction(self, action, *args):
        with closing(sqlite3.connect(self.path, timeout=5)) as conn:
            conn.execute("PRAGMA foreign_keys=ON")
            with conn:
                conn.execute("BEGIN IMMEDIATE")
                if self.paused and settling.get() is not self:
                    raise Paused("メンテナンス中")
                return action(conn, *args)

    async def read_snapshot(self, action, *args):
        # Read a consistent WAL snapshot without competing for the writer slot.
        def read():
            with closing(sqlite3.connect(self.path, timeout=5)) as conn:
                conn.execute("PRAGMA query_only=ON")
                conn.execute("BEGIN")
                return action(conn, *args)
        return await asyncio.to_thread(read)

    async def initialize(self, guild_id, directory=MIGRATIONS):
        await asyncio.to_thread(self._initialize, guild_id, directory)

    def _initialize(self, guild_id, directory):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path)) as conn:
            if conn.execute("PRAGMA journal_mode=WAL").fetchone()[0] != "wal":
                raise RuntimeError("WAL unavailable")
        self._transaction(self._migrate, guild_id, directory)

    @staticmethod
    def _migrate(conn, guild_id, directory):
        conn.execute("""CREATE TABLE IF NOT EXISTS schema_migrations (
            version INTEGER PRIMARY KEY, digest TEXT NOT NULL,
            applied_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)""")
        applied = dict(conn.execute("SELECT version, digest FROM schema_migrations"))
        scripts = sorted(directory.glob("*.sql"))
        if not scripts or set(applied) != set(range(1, len(applied) + 1)) or len(applied) > len(scripts):
            raise RuntimeError("Invalid migration history")
        for version, path in enumerate(scripts, 1):
            sql = path.read_text(encoding="utf-8")
            digest = sha256(sql.encode()).hexdigest()
            if not path.name.startswith(f"{version:03}_"):
                raise RuntimeError("Invalid migration order")
            if version in applied:
                if applied[version] != digest:
                    raise RuntimeError("Modified migration")
                continue
            # executescript implicitly commits. Keep DDL and history in one transaction.
            statement = ""
            for line in sql.splitlines(keepends=True):
                statement += line
                if sqlite3.complete_statement(statement):
                    conn.execute(statement)
                    statement = ""
            if statement.strip():
                raise RuntimeError("Incomplete migration")
            conn.execute("INSERT INTO schema_migrations(version, digest) VALUES (?, ?)",
                         (version, digest))
        if guild_id is not None:
            conn.execute("INSERT OR IGNORE INTO guild_settings(guild_id) VALUES (?)",
                         (str(guild_id),))

    async def compact(self, guild_id, user_id, value=None):
        return await asyncio.to_thread(self._transaction, self._compact,
                                       str(guild_id), str(user_id), value)

    @staticmethod
    def _compact(conn, guild, user, value):
        conn.execute("INSERT OR IGNORE INTO users(guild_id, user_id) VALUES (?, ?)",
                     (guild, user))
        if value is not None:
            conn.execute("UPDATE users SET compact=? WHERE guild_id=? AND user_id=?",
                         (int(value), guild, user))
        return bool(conn.execute("SELECT compact FROM users WHERE guild_id=? AND user_id=?",
                                 (guild, user)).fetchone()[0])

    async def healthy(self):
        def check():
            with closing(sqlite3.connect(self.path)) as conn:
                return conn.execute("SELECT count(*) FROM schema_migrations").fetchone()[0] > 0
        return await asyncio.to_thread(check)
