import asyncio
import json
import math
import time
from dataclasses import astuple, dataclass
from datetime import timedelta

from bot.activity.model import defaults as activity_defaults, local
from bot.economy.model import SCALE
from bot.economy.store import config as economy_config, post
from bot.growth.model import UNIT
from bot.growth.store import credit, season_at

from .model import COUNTS, DAY_POINTS, GRACE, KINDS, NAMES, Goal, bounds, defaults, generate


class Paused(Exception):
    pass


@dataclass
class Award:
    xp: int = 0
    coins: int = 0
    count: int = 0
    before: object = None
    after: object = None


def config(c, guild, kind, start):
    row = c.execute("""SELECT settings FROM mission_settings WHERE guild=? AND kind=? AND effective<=?
                       ORDER BY effective DESC,id DESC LIMIT 1""", (guild, kind, start)).fetchone()
    return json.loads(row[0]) if row else defaults(kind)


def templates(c):
    return c.execute("SELECT code,title,metric,base FROM mission_templates ORDER BY rowid").fetchall()


def tasks(c, pid):
    rows = c.execute("""SELECT a.slot,a.template,a.title,a.common,a.metric,a.goal,a.xp,a.coins,
        a.progress,d.stamp,r.stamp FROM mission_assignments a
        LEFT JOIN mission_completions d USING(period,slot)
        LEFT JOIN mission_rewards r USING(period,slot)
        WHERE a.period=? ORDER BY a.slot""", (pid,))
    return [(r[0], Goal(*r[1:8]), *r[8:]) for r in rows]


def assign(c, g, m, kind, stamp):
    start, end = bounds(kind, stamp)
    key = g, m, kind, start
    existing = c.execute("SELECT id FROM mission_periods WHERE guild=? AND member=? AND kind=? AND start=?",
                         key).fetchone()
    if existing:
        return existing[0]
    cfg = config(c, g, kind, start)
    if not cfg["enabled"]:
        return None
    row = c.execute("SELECT config FROM activity_settings WHERE guild=?", (g,)).fetchone()
    activity = activity_defaults()
    if row:
        activity.update(json.loads(row[0]))
    previous = c.execute("""SELECT messages,voice FROM mission_periods WHERE guild=? AND member=?
                         AND kind=? AND start<? ORDER BY start DESC LIMIT 1""", key).fetchone()
    remaining = (local(end).date()-local(stamp).date()).days
    daily = config(c, g, "check", stamp)["enabled"]
    seconds = end-stamp
    capacities = []
    if activity["messages"]:
        capacities.append(1+(seconds-1)//max(1, activity["cooldown"]))
    if activity["voice"]:
        capacities.append(max(0, seconds-activity["warmup"])//180)
    goals = generate(kind, cfg, templates(c), ":".join(map(str, key)), remaining,
                     previous or (0, 0), daily, activity["messages"], activity["voice"],
                     max(capacities, default=0))
    if not goals:
        return None
    pid = c.execute("INSERT INTO mission_periods(guild,member,kind,start,end) VALUES(?,?,?,?,?)",
                    (*key, end)).lastrowid
    c.executemany("""INSERT INTO mission_assignments(period,slot,template,title,common,metric,goal,xp,coins)
                     VALUES(?,?,?,?,?,?,?,?,?)""", [(pid, n, *astuple(goal)) for n, goal in enumerate(goals)])
    return pid


def increment(c, g, m, stamp, source, value):
    completed = []
    for kind in KINDS:
        pid = assign(c, g, m, kind, stamp)
        if not pid:
            continue
        new_day = msg = seconds = 0
        if source != "check":
            key = (pid, local(stamp).date().isoformat())
            new_day = c.execute("INSERT OR IGNORE INTO mission_days(period,day) VALUES(?,?)", key).rowcount
            prev_msg, prev_vc = c.execute("SELECT messages,voice FROM mission_days WHERE period=? AND day=?",
                                         key).fetchone()
            if source == "valid_message":
                msg = min(value, DAY_POINTS-prev_msg)
            elif source == "valid_voice":
                seconds = min(value, DAY_POINTS*180-prev_vc)
            c.execute("UPDATE mission_days SET messages=messages+?,voice=voice+? WHERE period=? AND day=?",
                      (msg, seconds, *key))
        # A later admin pause of the daily button must not strand assigned tasks.
        replacement = new_day and not config(c, g, "check", stamp)["enabled"]
        totals = c.execute("""UPDATE mission_periods SET messages=messages+?,voice=voice+?,
            days=days+?,claims=claims+? WHERE id=? RETURNING messages,voice,days,claims""",
            (msg, seconds, new_day, int(source == "check" or replacement), pid)).fetchone()
        done = 0
        for slot, goal, old, finished, claimed in tasks(c, pid):
            if finished is not None:
                done += 1
                continue
            progress = done if goal.metric == "bonus" else goal.measure(*totals)
            if progress != old:
                c.execute("UPDATE mission_assignments SET progress=? WHERE period=? AND slot=?",
                          (progress, pid, slot))
            if progress >= goal.target:
                c.execute("INSERT INTO mission_completions VALUES(?,?,?)", (pid, slot, stamp))
                completed.append((kind, goal.title))
                done += 1
    return completed


def pay(c, g, m, kind, rid, now, earned, xp, coins, award, pid=None, slot=None):
    xp_cfg = c.execute("SELECT enabled FROM xp_config WHERE guild=?", (g,)).fetchone()
    if (xp_cfg and not xp_cfg[0]) or not economy_config(c, g).enabled:
        raise Paused()
    stamp = earned if season_at(earned) != season_at(now) else now
    season = season_at(stamp)
    c.execute("INSERT INTO mission_rewards VALUES(?,?,?,?,?,?,?,?,?,?,?)",
              (rid, g, m, kind, pid, slot, now, stamp, season, xp, coins))
    source = "check" if kind == "check" else "quest_"+kind
    c.execute("""INSERT INTO xp_ledger(event,guild,member,stamp,season,kind,amount,rate,state)
                 VALUES(?,?,?,?,?,?,1,?,'pending')""", (rid, g, m, stamp, season, source, xp))
    before, after = credit(c, g, m, rid, season, xp*UNIT)
    result = post(c, g, m, rid, "credit", source, coins*SCALE, stamp)
    if result.duplicate:
        raise ValueError("Inconsistent reward")
    award.xp += xp
    award.coins += coins
    award.count += 1
    award.before = award.before or before
    award.after = after


def insert_daily(c, g, m, stamp, rid):
    """Insert one JST receipt, then repair only the contiguous later streak."""
    day = local(stamp).date()
    prior = c.execute("SELECT streak FROM daily_receipts WHERE guild=? AND member=? AND day=?",
                      (g, m, (day-timedelta(days=1)).isoformat())).fetchone()
    length = (prior[0] if prior else 0) + 1
    if not c.execute("INSERT OR IGNORE INTO daily_receipts VALUES(?,?,?,?,?,?)",
                     (g, m, day.isoformat(), stamp, length, rid)).rowcount:
        return False
    while True:
        day += timedelta(days=1)
        length += 1
        if not c.execute("UPDATE daily_receipts SET streak=? WHERE guild=? AND member=? AND day=?",
                         (length, g, m, day.isoformat())).rowcount:
            return True


def streak(c, g, m, today):
    row = c.execute("""SELECT day,streak FROM daily_receipts WHERE guild=? AND member=?
                       ORDER BY day DESC LIMIT 1""", (g, m)).fetchone()
    return row[1] if row and row[0] >= (today-timedelta(days=1)).isoformat() else 0


class MissionStore:
    def __init__(self, db, guild):
        self.db, self.guild = db, str(guild)

    async def tx(self, action):
        return await asyncio.to_thread(self.db._transaction, action)

    async def error(self, operation, exc):
        await self.tx(lambda c: c.execute("""INSERT INTO mission_errors(guild,stamp,operation,error)
            VALUES(?,?,?,?)""", (self.guild, int(time.time()), operation, type(exc).__name__)).rowcount)

    async def attempt(self, operation, fn):
        try:
            return await self.tx(fn)
        except Paused:
            raise
        except Exception as exc:
            await self.error(operation, exc)
            raise

    async def requested(self,operation,member,requests,write):
        # Preserve only eligible, explicitly requested slots if the entire payout rolls back.
        def guarded(c):
            c.execute("SAVEPOINT claim_request")
            try:
                result = write(c)
            except Exception as exc:
                c.execute("ROLLBACK TO claim_request")
                for pid,slot,requested,earned in requests:
                    if pid == 0:
                        start,end = bounds("check",requested)
                        if c.execute("""SELECT 1 FROM deferred_missions WHERE guild=? AND member=?
                            AND period=0 AND slot=? AND earned>=? AND earned<? LIMIT 1""",
                            (self.guild,member,slot,start,end)).fetchone():
                            continue
                    c.execute("INSERT OR IGNORE INTO deferred_missions VALUES(?,?,?,?,?,?,?)",
                              (self.guild,member,pid,slot,requested,earned,type(exc).__name__))
                return None,exc
            finally:
                c.execute("RELEASE claim_request")
            for pid,slot,_,earned in requests:
                start,end = bounds("check",earned) if pid == 0 else (earned,earned+1)
                c.execute("""DELETE FROM deferred_missions WHERE guild=? AND member=? AND period=?
                             AND slot=? AND earned>=? AND earned<?""",(self.guild,member,pid,slot,start,end))
            return result,None
        result,exc = await self.tx(guarded)
        if exc:
            if not isinstance(exc,Paused):
                await self.error(operation,exc)
            raise exc
        return result

    async def process(self):
        g = self.guild
        def write(c):
            rows = c.execute("""SELECT event,member,stamp,kind,amount FROM mission_inputs
                WHERE guild=? AND processed=0 ORDER BY stamp,rowid LIMIT 100""", (g,)).fetchall()
            changes = {}
            for event, member, stamp, kind, amount in rows:
                hits = increment(c, g, member, stamp, kind, amount)
                if hits:
                    changes.setdefault(member, []).extend(hits)
                c.execute("UPDATE mission_inputs SET processed=1 WHERE event=?", (event,))
            return len(rows), changes
        return await self.attempt("活動反映", write)

    async def daily(self, user, now):
        g, m = self.guild, str(user)
        today = local(now).date()
        def read(c):
            days = [int(row[0][-2:]) for row in c.execute(
                "SELECT day FROM daily_receipts WHERE guild=? AND member=? AND day LIKE ?",
                (g, m, today.strftime("%Y-%m-")+"%"))]
            count, best = c.execute("SELECT count(*),max(streak) FROM daily_receipts WHERE guild=? AND member=?",
                                    (g, m)).fetchone()
            return config(c, g, "check", now), days, streak(c, g, m, today), best or 0, count
        return await self.db.read_snapshot(read)

    async def checkin(self, user, now, expected=None):
        g, m = self.guild, str(user)
        requests = []
        def write(c):
            stamp = int(time.time()) if now is None else now
            today = local(stamp).date()
            day = today.isoformat()
            cfg = config(c, g, "check", stamp)
            result = Award()
            if not cfg["enabled"] or expected and expected != day:
                return result, []
            rid = f"missions:{g}:{m}:check:{day}"
            if not insert_daily(c, g, m, stamp, rid):
                return result, []
            requests.append((0,-1,stamp,stamp))
            pay(c, g, m, "check", rid, stamp, stamp, cfg["xp"], cfg["coins"], result)
            return result, increment(c, g, m, stamp, "check", 1)
        return await self.requested("デイリー受取",m,requests,write)

    async def board(self, user, kind, now, history=None):
        g, m = self.guild, str(user)
        def read(c):
            if history is None:
                pid = assign(c, g, m, kind, now)
                if not pid:
                    return None
                start, end = bounds(kind, now)
                return pid, start, end, tasks(c, pid), False
            rows = c.execute("""SELECT id,start,end FROM mission_periods WHERE guild=? AND member=?
                AND kind=? AND end<=? ORDER BY start DESC LIMIT 2 OFFSET ?""",
                (g, m, kind, now, history)).fetchall()
            if rows:
                pid, start, end = rows[0]
                return pid, start, end, tasks(c, pid), len(rows)>1
        return await self.tx(read)

    async def claim(self, user, pid, now=None, slot=None):
        g, m = self.guild, str(user)
        requests = []
        def write(c):
            stamp = int(time.time()) if now is None else now
            result = Award()
            row = c.execute("SELECT kind,end FROM mission_periods WHERE id=? AND guild=? AND member=?",
                            (pid, g, m)).fetchone()
            if not row or stamp >= row[1]+GRACE:
                return result
            eligible = [(index,goal,done) for index,goal,_,done,taken in tasks(c,pid)
                        if taken is None and done is not None and done<=stamp and slot in (None,index)]
            requests.extend((pid,index,stamp,done) for index,_,done in eligible)
            for index,goal,done in eligible:
                rid = f"missions:{g}:{m}:{pid}:{index}"
                pay(c, g, m, row[0], rid, stamp, done, goal.xp, goal.coins, result, pid, index)
            return result
        return await self.requested("ミッション受取",m,requests,write)

    async def settings(self, kind, now):
        def read(c):
            end = bounds(kind, now)[1]
            rev = c.execute("SELECT coalesce(max(id),0) FROM mission_settings WHERE guild=? AND kind=?",
                            (self.guild, kind)).fetchone()[0]
            return (config(c, self.guild, kind, now), config(c, self.guild, kind, end),
                    rev, end, templates(c))
        return await self.db.read_snapshot(read)

    async def schedule(self, kind, cfg, admin, revision, now, expected_end=None):
        end = bounds(kind, now)[1]
        if expected_end is not None and end != expected_end:
            return False
        def write(c):
            rev = c.execute("SELECT coalesce(max(id),0) FROM mission_settings WHERE guild=? AND kind=?",
                            (self.guild, kind)).fetchone()[0]
            if revision != rev:
                return False
            validate(kind, cfg, templates(c))
            c.execute("""INSERT INTO mission_settings(guild,kind,effective,settings,admin,changed_at)
                         VALUES(?,?,?,?,?,?)""", (self.guild, kind, end, json.dumps(cfg), str(admin), now))
            return True
        return await self.tx(write)

    async def overview(self, kind, now):
        g = self.guild
        start, end = bounds(kind, now)
        def read(c):
            issued = c.execute("""SELECT count(*),coalesce(sum(xp),0),coalesce(sum(coins),0)
                FROM mission_rewards WHERE guild=? AND kind=? AND stamp>=? AND stamp<?""",
                (g, kind, start, end)).fetchone()
            status = c.execute("""SELECT count(*),count(d.stamp),count(r.stamp)
                FROM mission_periods p JOIN mission_assignments a ON a.period=p.id
                LEFT JOIN mission_completions d ON d.period=a.period AND d.slot=a.slot
                LEFT JOIN mission_rewards r ON r.period=a.period AND r.slot=a.slot
                WHERE p.guild=? AND p.kind=? AND p.start=?""", (g, kind, start)).fetchone()
            errors = c.execute("""SELECT stamp,operation,error FROM mission_errors WHERE guild=?
                                 ORDER BY id DESC LIMIT 3""", (g,)).fetchall()
            return issued, status, errors
        return await self.db.read_snapshot(read)


def validate(kind, cfg, rows):
    minimum = 1 if kind == "check" else 2*sum(COUNTS[kind])
    if (kind not in NAMES or cfg["difficulty"] not in (1, 2, 3) or cfg["enabled"] not in (0, 1)
            or any(not minimum <= cfg[k] <= 100000 for k in ("xp", "coins"))):
        raise ValueError("Invalid settings")
    known = {r[0]: r[3] for r in rows}
    for code, value in cfg["templates"].items():
        if code not in known or value and not max(1, known[code]*3//4) <= value <= math.ceil(known[code]*1.25):
            raise ValueError("Invalid difficulty")
    if kind != "check":
        available = [k for k in known if k != "daily" and not (k == "days" and kind == "day")
                     and cfg["templates"].get(k, 1)]
        if len(available) < sum(COUNTS[kind]):
            raise ValueError("Not enough templates")
