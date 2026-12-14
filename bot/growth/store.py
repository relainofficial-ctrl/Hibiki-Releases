import asyncio
import time
from dataclasses import replace

from bot.activity.model import local
from .model import Player, UNIT, advance


def season_at(stamp):
    return local(stamp).strftime("%Y-%m")


def load(c, guild, member):
    row = c.execute("""SELECT progress,prestige,level,automatic,curve,revision FROM xp_players
                       WHERE guild=? AND member=?""", (guild, member)).fetchone()
    return Player(int(row[0]), int(row[1]), row[2], bool(row[3]), row[4], row[5]) if row else Player()


def save(c, guild, member, old, new, source):
    c.execute("INSERT OR REPLACE INTO xp_players VALUES(?,?,?,?,?,?,?,?)",
              (guild, member, str(new.progress), str(new.prestige), new.level,
               int(new.automatic), new.curve, new.revision))
    if new.prestige > old.prestige:
        c.execute("""INSERT INTO xp_history(guild,member,stamp,first_cycle,last_cycle,
                     automatic,remaining,source) VALUES(?,?,?,?,?,?,?,?)""",
                  (guild, member, int(time.time()), str(old.prestige+1), str(new.prestige),
                   int(new.automatic), str(new.progress), source))


def score(c, guild, member, season):
    row = c.execute("SELECT units FROM xp_scores WHERE guild=? AND member=? AND season=?",
                    (guild, member, season)).fetchone()
    return int(row[0]) if row else 0


def apply_event(c, guild, row):
    eid, member, stamp, season, kind, amount, rate = row
    if season != season_at(stamp) or kind not in ("valid_voice", "valid_message"):
        raise ValueError("Invalid confirmation")
    units = amount * rate * (UNIT if kind == "valid_message" else 1)
    return credit(c, guild, member, eid, season, units)


def credit(c, guild, member, eid, season, units):
    """Apply a pre-registered ledger entry in the caller's transaction."""
    if units < 0:
        raise ValueError("Negative XP")
    if not c.execute("SELECT 1 FROM xp_ledger WHERE event=? AND guild=? AND member=? AND state IN ('pending','error')",
                     (eid, guild, member)).fetchone():
        raise ValueError("Missing or settled XP entry")
    old = load(c, guild, member)
    new = advance(old, units)
    save(c, guild, member, old, new, eid)
    for period in ("", season):
        updated = score(c, guild, member, period) + units
        c.execute("INSERT OR REPLACE INTO xp_scores VALUES(?,?,?,?)",
                  (guild, member, period, str(updated)))
    c.execute("""UPDATE xp_ledger SET state='done',units=?,processed=?,error=NULL,attempts=attempts+1
                 WHERE event=?""", (str(units), int(time.time()), eid))
    return old, new


class GrowthStore:
    def __init__(self, db, guild):
        self.db, self.guild = db, str(guild)

    async def tx(self, fn):
        return await asyncio.to_thread(self.db._transaction, fn)

    async def process(self, *, retry=False):
        # BEGIN IMMEDIATE serializes readers of the work queue and all writers.
        def batch(c):
            states = ("pending", "error" if retry else "pending")
            rows = c.execute("""SELECT event,member,stamp,season,kind,amount,rate FROM xp_ledger
                WHERE guild=? AND state IN (?,?) ORDER BY attempts,rowid LIMIT 100""",
                (self.guild, *states)).fetchall()
            changes = {}
            for row in rows:
                c.execute("SAVEPOINT payout")
                try:
                    before, after = apply_event(c, self.guild, row)
                except Exception as exc:
                    c.execute("ROLLBACK TO payout")
                    c.execute("""UPDATE xp_ledger SET state='error',error=?,attempts=attempts+1
                                 WHERE event=?""", (type(exc).__name__, row[0]))
                else:
                    user = int(row[1])
                    changes[user] = (changes.get(user, (before,))[0], after)
                finally:
                    c.execute("RELEASE payout")
            return len(rows), changes
        return await self.tx(batch)

    async def profile(self, user, now=None):
        season = season_at(time.time() if now is None else now)
        def read(c):
            args = (c, self.guild, str(user))
            return load(*args), score(*args, ""), score(*args, season), season
        return await self.db.read_snapshot(read)

    async def change(self, user, revision, *, manual=False):
        def write(c):
            args = (c, self.guild, str(user))
            old = load(*args)
            if old.revision != revision:
                return None
            if manual:
                if old.automatic or old.level < 100:
                    return None
                new = advance(old, manual=True)
            else:
                new = advance(replace(old, automatic=not old.automatic))
            save(*args, old, new, "manual" if manual else "toggle")
            return old, new
        return await self.tx(write)

    async def history(self, user, page=0):
        return await self.db.read_snapshot(lambda c: c.execute("""SELECT stamp,first_cycle,last_cycle,automatic,remaining
            FROM xp_history WHERE guild=? AND member=? ORDER BY id DESC LIMIT 6 OFFSET ?""",
            (self.guild, str(user), page*5)).fetchall())

    async def rank(self, user, season="", page=0, size=10):
        def read(c):
            # Canonical decimal strings sort numerically by length then lexically.
            rows = c.execute("""WITH ranks AS (
                SELECT s.member,s.units,
                    rank() OVER (ORDER BY length(s.units) DESC,s.units DESC) AS place,
                    row_number() OVER (ORDER BY length(s.units) DESC,s.units DESC,s.member) AS pos,
                    count(*) OVER () AS n
                FROM xp_scores s JOIN users u ON u.guild_id=s.guild AND u.user_id=s.member
                    WHERE s.guild=? AND s.season=? AND s.units!='0' AND u.stats_public=1
                    AND NOT EXISTS(SELECT 1 FROM season_preferences p WHERE p.guild=s.guild
                                   AND p.member=s.member AND p.participating=0))
                SELECT member,units,place,pos,n FROM ranks
                WHERE member=? OR pos BETWEEN ? AND ? OR pos=1 ORDER BY pos""",
                (self.guild, season, str(user), page*size+1, (page+1)*size)).fetchall()
            mine = next((r[2] for r in rows if r[0] == str(user)), None)
            entries = [(int(m), int(v), rank) for m, v, rank, pos, _ in rows
                       if page*size < pos <= (page+1)*size]
            return entries, mine, rows[0][4] if rows else 0
        return await self.db.read_snapshot(read)

    async def settings(self, user, *, mode=None, destination=None):
        if mode is not None and mode not in ("off", "level", "prestige", "both"):
            raise ValueError
        def write(c):
            args = self.guild, str(user)
            previous = c.execute("SELECT mode,destination FROM xp_notifications WHERE guild=? AND member=?",
                                 args).fetchone() or ("off", "dm")
            if mode is None and destination is None:
                return previous
            values = (mode or previous[0], destination or previous[1])
            c.execute("INSERT OR REPLACE INTO xp_notifications VALUES(?,?,?,?)", (*args, *values))
            return values
        if mode is None and destination is None:
            return await self.db.read_snapshot(write)
        return await self.tx(write)

    async def configure(self, revision, enabled, message, voice):
        def write(c):
            c.execute("INSERT OR IGNORE INTO xp_config(guild) VALUES(?)", (self.guild,))
            return bool(c.execute("""UPDATE xp_config SET revision=revision+1,enabled=?,
                message_rate=?,voice_rate=? WHERE guild=? AND revision=?""",
                (enabled, message, voice, self.guild, revision)).rowcount)
        return await self.tx(write)

    async def overview(self):
        def read(c):
            args = (self.guild,)
            config = c.execute("""SELECT revision,enabled,message_rate,voice_rate FROM xp_config
                                  WHERE guild=?""", args).fetchone() or (0, 1, 15, 5)
            counts = dict(c.execute("SELECT state,count(*) FROM xp_ledger WHERE guild=? GROUP BY state", args))
            cycles = sum(int(r[0]) for r in c.execute("SELECT prestige FROM xp_players WHERE guild=?", args))
            errors = c.execute("""SELECT error,attempts,stamp FROM xp_ledger WHERE guild=?
                                AND state='error' ORDER BY stamp DESC LIMIT 3""", args).fetchall()
            return config, counts, cycles, errors
        return await self.db.read_snapshot(read)
