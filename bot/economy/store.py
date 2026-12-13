import asyncio
import inspect
import sqlite3
import time
from collections import Counter
from contextlib import closing
from dataclasses import astuple

from bot.activity.model import local
from .model import (Config, DuplicateConflict, EconomyDisabled, Receipt,
                    SCALE, SOURCES, Wallet)


def config(c, guild):
    row = c.execute("""SELECT revision,enabled,name,unit,icon,message_rate,voice_rate
                       FROM coin_config WHERE guild=?""", (guild,)).fetchone()
    return Config(*row) if row else Config()


def wallet(c, guild, member):
    row = c.execute("SELECT balance,earned,spent,fraction FROM wallets WHERE guild=? AND member=?",
                    (guild, member)).fetchone()
    return Wallet(*map(int, row)) if row else Wallet()


def post(c, guild, member, reference, direction, source, units, stamp, hook=None):
    previous = c.execute("""SELECT member,direction,source,units,amount,balance_after
                           FROM coin_transactions WHERE guild=? AND reference=?""",
                         (guild, reference)).fetchone()
    if previous:
        if previous[:4] != (member, direction, source, str(units)):
            raise DuplicateConflict("Reference reused for another operation")
        return Receipt(reference, int(previous[4]), int(previous[5]), True)
    after, amount = wallet(c, guild, member).apply(direction, units)
    day = local(stamp).date().isoformat()
    c.execute("""INSERT INTO coin_transactions(guild,member,reference,direction,source,stamp,day,
                 units,amount,balance_after,fraction_after) VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
              (guild, member, reference, direction, source, stamp, day, str(units),
               str(amount), str(after.balance), after.fraction))
    c.execute("INSERT OR REPLACE INTO wallets VALUES(?,?,?,?,?,?)",
              (guild, member, str(after.balance), str(after.earned), str(after.spent), after.fraction))
    if amount:
        args = guild, member, day, direction, source
        row = c.execute("""SELECT amount FROM coin_daily WHERE guild=? AND member=? AND day=?
                           AND direction=? AND source=?""", args).fetchone()
        c.execute("INSERT OR REPLACE INTO coin_daily VALUES(?,?,?,?,?,?)",
                  (*args, str(int(row[0] if row else 0) + amount)))
        if direction == "credit":
            key = guild, member, day[:7]
            row = c.execute("SELECT earned FROM coin_seasons WHERE guild=? AND member=? AND season=?",
                            key).fetchone()
            c.execute("INSERT OR REPLACE INTO coin_seasons VALUES(?,?,?,?)",
                      (*key, str(int(row[0] if row else 0) + amount)))
    if hook is not None:
        # The caller writes item ownership etc. on this same connection.
        # No commit, external side effects or asynchronous code inside this callback.
        result = hook(c)
        if inspect.isawaitable(result):
            if inspect.iscoroutine(result):
                result.close()
            raise TypeError("Use a synchronous database callback")
        if result is False:
            raise ValueError("Purchase rejected")
    return Receipt(reference, amount, after.balance)


def summary(c, guild, member, stamp):
    day = local(stamp).date().isoformat()
    daily, monthly, credits, debits = Counter(), Counter(), Counter(), Counter()
    sql = "SELECT day,direction,source,amount FROM coin_daily WHERE guild=?"
    args = (guild,)
    if member is not None:
        sql += " AND member=?"
        args += (member,)
    for date, direction, source, value in c.execute(sql, args):
        value = int(value)
        if direction == "credit":
            daily[date] += value
            monthly[date[:7]] += value
            credits[source] += value
        else:
            debits[source] += value
    if member is not None:
        w = wallet(c, guild, member)
    else:
        circulating = sum(int(row[0]) for row in c.execute(
            "SELECT balance FROM wallets WHERE guild=?", (guild,)))
        w = Wallet(circulating, credits.total(), debits.total())
    return dict(config=config(c, guild), wallet=w, daily=daily, monthly=monthly,
                today=daily[day], month=monthly[day[:7]], credits=credits, debits=debits, day=day)


class Economy:
    def __init__(self, db, guild):
        self.db, self.guild = db, str(guild)

    async def tx(self, fn):
        return await asyncio.to_thread(self.db._transaction, fn)

    async def read_snapshot(self, fn):
        # A full audit can take time. Do not reserve SQLite's writer slot.
        def read():
            with closing(sqlite3.connect(self.db.path, timeout=5)) as c:
                c.execute("PRAGMA query_only=ON")
                c.execute("BEGIN")
                return fn(c)
        return await asyncio.to_thread(read)

    async def configure(self, cfg):
        cfg.validate()
        def write(c):
            c.execute("INSERT OR IGNORE INTO coin_config(guild) VALUES(?)", (self.guild,))
            return bool(c.execute("""UPDATE coin_config SET revision=revision+1,enabled=?,name=?,
                       unit=?,icon=?,message_rate=?,voice_rate=? WHERE guild=? AND revision=?""",
                       (*astuple(cfg)[1:], self.guild, cfg.revision)).rowcount)
        return await self.tx(write)

    async def config(self):
        return await self.read_snapshot(lambda c: config(c, self.guild))

    async def balance(self, user):
        return await self.read_snapshot(lambda c: wallet(c, self.guild, str(user)).balance)

    async def can_spend(self, user, amount):
        return type(amount) is int and amount > 0 and await self.balance(user) >= amount

    async def grant(self, user, amount, source, reference, *, hook=None):
        return await self._internal(user, amount, source, reference, "credit", hook)

    async def spend(self, user, amount, destination, reference, *, hook=None):
        return await self._internal(user, amount, destination, reference, "debit", hook)

    async def _internal(self, user, amount, source, ref, direction, hook):
        if type(amount) is not int or amount <= 0 or type(user) is not int or user <= 0:
            raise ValueError("Use a positive integer")
        if not isinstance(ref, str) or not ref.strip() or len(ref) > 180:
            raise ValueError("Invalid reference")
        if not isinstance(source, str) or not source.strip() or len(source) > 40 or source in SOURCES:
            raise ValueError("Invalid source")
        def write(c):
            if not config(c, self.guild).enabled:
                raise EconomyDisabled()
            return post(c, self.guild, str(user), "internal:"+ref, direction, source,
                        amount*SCALE, int(time.time()), hook)
        return await self.tx(write)

    async def process(self, retry=False):
        def batch(c):
            if retry:
                c.execute("UPDATE coin_queue SET state='pending' WHERE guild=? AND state='error'",
                          (self.guild,))
            rows = c.execute("""SELECT id,event,member,stamp,season,kind,amount,rate FROM coin_queue q
                WHERE guild=? AND state='pending' AND NOT EXISTS (
                    SELECT 1 FROM coin_queue p WHERE p.guild=q.guild AND p.member=q.member
                    AND p.state='error' AND p.id<q.id)
                ORDER BY id LIMIT 100""", (self.guild,)).fetchall()
            changes = Counter()
            blocked = set()
            for key, event, member, stamp, season, kind, amount, rate in rows:
                if member in blocked:
                    continue
                c.execute("SAVEPOINT reward")
                try:
                    if kind not in SOURCES or season != local(stamp).strftime("%Y-%m"):
                        raise ValueError("Confirmation mismatch")
                    units = amount*rate*(SCALE if kind == "valid_message" else 1)
                    receipt = post(c, self.guild, member, "activity:"+event, "credit", kind, units, stamp)
                    c.execute("""UPDATE coin_queue SET state='done',attempts=attempts+1,error=NULL
                                 WHERE id=?""", (key,))
                    if receipt.amount and not receipt.duplicate:
                        changes[int(member)] += receipt.amount
                except Exception as exc:
                    c.execute("ROLLBACK TO reward")
                    c.execute("""UPDATE coin_queue SET state='error',attempts=attempts+1,error=?
                                 WHERE id=?""", (type(exc).__name__, key))
                    blocked.add(member)
                finally:
                    c.execute("RELEASE reward")
            return len(rows), changes
        return await self.tx(batch)

    async def history(self, user, page=0, size=5):
        return await self.read_snapshot(lambda c: c.execute("""SELECT stamp,direction,source,amount,balance_after,
            fraction_after FROM coin_transactions WHERE guild=? AND member=?
            ORDER BY id DESC LIMIT ? OFFSET ?""",
            (self.guild, str(user), size+1, page*size)).fetchall())

    async def report(self, user, now=None):
        return await self.read_snapshot(lambda c: summary(c, self.guild, str(user), int(time.time()) if now is None else now))

    async def overview(self, now=None):
        def read(c):
            data = summary(c, self.guild, None, int(time.time()) if now is None else now)
            data["counts"] = dict(c.execute("SELECT state,count(*) FROM coin_queue WHERE guild=? GROUP BY state",
                                           (self.guild,)))
            data["errors"] = c.execute("""SELECT stamp,error,attempts FROM coin_queue
                                       WHERE guild=? AND state='error' ORDER BY id DESC LIMIT 3""",
                                       (self.guild,)).fetchall()
            return data
        return await self.read_snapshot(read)

    async def preferences(self, user, *, public=None, notify=None):
        def read(c):
            args = self.guild, str(user)
            row = c.execute("SELECT public,notify FROM coin_preferences WHERE guild=? AND member=?",
                            args).fetchone() or (0, 0)
            base = c.execute("SELECT stats_public FROM users WHERE guild_id=? AND user_id=?", args).fetchone()
            allowed = bool(base and base[0])
            visible = bool(row[0]) if public is None else (public and allowed)
            notices = bool(row[1]) if notify is None else bool(notify)
            if public is not None or notify is not None:
                c.execute("INSERT OR REPLACE INTO coin_preferences VALUES(?,?,?,?)", (*args, visible, notices))
            return allowed and visible, notices
        return await self.tx(read)

    async def rank(self, user, metric, page=0, size=10, now=None):
        month = local(time.time() if now is None else now).strftime("%Y-%m")
        table, column = {"balance": ("wallets", "balance"), "earned": ("wallets", "earned"),
                         "season": ("coin_seasons", "earned")}[metric]
        period = "AND w.season=?" if metric == "season" else ""
        args = (self.guild, month) if period else (self.guild,)
        def read(c):
            # Only fixed identifiers above are interpolated. Privacy precedes ranking.
            rows = c.execute(f"""WITH ranked AS (
                SELECT w.member,w.{column},
                    rank() OVER(ORDER BY length(w.{column}) DESC,w.{column} DESC) AS place,
                    row_number() OVER(ORDER BY length(w.{column}) DESC,w.{column} DESC,w.member) AS pos,
                    count(*) OVER() AS n
                FROM {table} w JOIN users u ON w.guild=u.guild_id AND w.member=u.user_id
                JOIN coin_preferences p ON w.guild=p.guild AND w.member=p.member
                WHERE w.guild=? {period} AND u.stats_public=1 AND p.public=1 AND w.{column}!='0'
                AND NOT EXISTS(SELECT 1 FROM season_preferences sp WHERE sp.guild=w.guild
                               AND sp.member=w.member AND sp.participating=0))
                SELECT * FROM ranked WHERE member=? OR pos BETWEEN ? AND ? OR pos=1 ORDER BY pos""",
                (*args, str(user), page*size+1, (page+1)*size)).fetchall()
            mine = next((r[2] for r in rows if r[0] == str(user)), None)
            entries = [(int(m), int(v), rank) for m, v, rank, pos, _ in rows if page*size < pos <= (page+1)*size]
            return entries, mine, rows[0][4] if rows else 0
        return await self.read_snapshot(read)

    async def audit(self):
        def check(c):
            missing = c.execute("""SELECT 1 FROM coin_queue q LEFT JOIN coin_transactions t
                ON t.guild=q.guild AND t.reference='activity:'||q.event
                WHERE q.guild=? AND q.state='done' AND
                (t.id IS NULL OR t.member!=q.member OR t.source!=q.kind OR t.stamp!=q.stamp)
                LIMIT 1""", (self.guild,)).fetchone()
            if missing:
                return False
            wallets, days, months = {}, Counter(), Counter()
            for uid, direction, source, units, value, balance, rem, day in c.execute(
                """SELECT member,direction,source,units,amount,balance_after,fraction_after,day
                   FROM coin_transactions WHERE guild=? ORDER BY id""", (self.guild,)):
                current, amount = wallets.get(uid, Wallet()).apply(direction, int(units))
                if (amount, current.balance, current.fraction) != (int(value), int(balance), rem):
                    return False
                wallets[uid] = current
                days[uid, day, direction, source] += amount
                if direction == "credit":
                    months[uid, day[:7]] += amount
            actual = {r[0]: Wallet(*map(int, r[1:])) for r in c.execute(
                "SELECT member,balance,earned,spent,fraction FROM wallets WHERE guild=?", (self.guild,))}
            sums = Counter({tuple(r[:4]): int(r[4]) for r in c.execute(
                "SELECT member,day,direction,source,amount FROM coin_daily WHERE guild=?", (self.guild,))})
            seasons = Counter({tuple(r[:2]): int(r[2]) for r in c.execute(
                "SELECT member,season,earned FROM coin_seasons WHERE guild=?", (self.guild,))})
            return wallets == actual and days == sums and months == seasons
        try:
            return await self.read_snapshot(check)
        except (ValueError, TypeError):
            return False
