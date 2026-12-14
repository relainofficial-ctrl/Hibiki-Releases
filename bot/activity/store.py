import asyncio
import json
from collections import Counter

from .model import Confirmed, Recent, defaults, local, period_start, snapshot


def record(conn, guild, user, channel, event, stamp, reason, events, *,
           seconds=0, active=0, joins=0, entries=0, peak=0, longest=0, channel_longest=0):
    message = int(event.startswith("m:"))
    eligible = int(message and not reason)
    amount = eligible + active
    row = conn.execute("INSERT OR IGNORE INTO activity_detail VALUES(?,?,?,?,?,?,?,?,?)",
                       (guild, event, str(user), str(channel), stamp, reason, seconds, amount, peak))
    if not row.rowcount:
        return
    hour = stamp // 3600 * 3600
    # Only one session per member can cross into this hour. Keep its endpoint
    # separate from later sessions and posts so range boundaries clip exactly.
    end = stamp + seconds
    def spans(length):
        return (end, 0) if end - length < hour else (0, length)
    conn.execute("""INSERT INTO activity_hours VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        ON CONFLICT(guild,member,hour_utc,channel) DO UPDATE SET
        first_at=min(first_at,excluded.first_at),last_at=max(last_at,excluded.last_at),
        messages=messages+excluded.messages,eligible=eligible+excluded.eligible,
        seconds=seconds+excluded.seconds,active=active+excluded.active,
        joins=joins+excluded.joins,entries=entries+excluded.entries,peak=max(peak,excluded.peak),
        longest=max(longest,excluded.longest),channel_longest=max(channel_longest,excluded.channel_longest),
        first_post=coalesce(min(first_post,excluded.first_post),first_post,excluded.first_post),
        last_post=coalesce(max(last_post,excluded.last_post),last_post,excluded.last_post),
        carry_end=max(carry_end,excluded.carry_end),new_longest=max(new_longest,excluded.new_longest),
        channel_carry_end=max(channel_carry_end,excluded.channel_carry_end),
        channel_new_longest=max(channel_new_longest,excluded.channel_new_longest)""",
        (guild, str(user), str(channel), hour, stamp, stamp + max(0, seconds-1), message,
         eligible, seconds, active, joins, entries, peak, longest, channel_longest,
         stamp if message else None, stamp if message else None,
         *spans(longest), *spans(channel_longest)))
    if not amount:
        return
    day = local(stamp).date().isoformat()
    season = day[:7]
    kind = "valid_message" if message else "valid_voice"
    for name, key, value in ((kind, event, amount), ("activity_day", day, 1),
                             ("season_activity", season, 1)):
        eid = f"{guild}:{user}:{name}:{key}"
        confirmed = Confirmed(eid, int(guild), user, name, stamp, value, season)
        if conn.execute("INSERT OR IGNORE INTO activity_events VALUES(?,?,?,?,?,?,?)",
                        (eid, guild, str(user), name, stamp, value, season)).rowcount:
            events.append(confirmed)


def summarize(conn, guild, user, period, now, channel=None):
    start = period_start(period, now)
    args = [guild, start, now]
    filters = ["guild=?", "hour_utc>=?", "hour_utc<=?"]
    for col, val in (("member", user), ("channel", channel)):
        if val is not None:
            filters.append(col + "=?")
            args.append(str(val))
    sql = """SELECT hour_utc,first_at,last_at,messages,eligible,seconds,active,
                    joins,entries,peak,longest,channel_longest,first_post,last_post,
                    carry_end,new_longest,channel_carry_end,channel_new_longest FROM activity_hours WHERE """
    totals = Counter()
    series, hourly = {}, [[0, 0] for _ in range(24)]
    first = last = None
    first_post = last_post = None
    days, msg_days = set(), set()
    for row in conn.execute(sql + " AND ".join(filters), args):
        (hour, begin, end, msg, ok, sec, valid, joins, entries, peak, longest, stay, p1, p2,
         carry, fresh, room_carry, room_fresh) = row
        time = local(hour)
        day = time.date().isoformat()
        if msg or sec:
            days.add(day)
        if msg:
            msg_days.add(day)
            first_post = min(first_post, p1) if first_post is not None else p1
            last_post = max(last_post, p2) if last_post is not None else p2
        first = min(first, begin) if first is not None else begin
        last = max(last, end) if last is not None else end
        totals.update(messages=msg, eligible=ok, invalid=msg-ok, seconds=sec, active=valid,
                      inactive=sec-valid, joins=joins if channel is None else entries)
        totals["peak"] = max(totals["peak"], peak)
        if channel is not None:
            longest, carry, fresh = stay, room_carry, room_fresh
        totals["longest"] = max(totals["longest"], fresh, min(longest, carry-start))
        key = day[:7] if period == "all" else day
        for point in (series.setdefault(key, [0, 0]), hourly[time.hour]):
            point[0] += msg
            point[1] += sec
    totals.update(days=len(days), message_days=len(msg_days))
    return dict(totals=totals, series=series, hourly=hourly, first=first, last=last,
                first_post=first_post, last_post=last_post, start=start, now=now)


class Ledger:
    def __init__(self, db, guild, dispatch):
        self.db = db
        self.guild = str(guild)
        self.dispatch = dispatch
        self.cfg = defaults()
        self.revision = 0
        self.lock = asyncio.Lock()
        self.recent = Recent()
        self.sessions = {}
        self.cursor = None

    async def tx(self, fn):
        return await asyncio.to_thread(self.db._transaction, fn)

    async def load(self):
        row = await self.tx(lambda c: c.execute(
            "SELECT revision,config FROM activity_settings WHERE guild=?", (self.guild,)).fetchone())
        if row:
            self.revision, self.cfg = row[0], json.loads(row[1])

    async def save(self, revision, cfg):
        async with self.lock:
            if self.revision != revision:
                return False
            await self.tx(lambda c: c.execute(
                "INSERT OR REPLACE INTO activity_settings VALUES(?,?,?)",
                (self.guild, revision + 1, json.dumps(cfg))).rowcount)
            if any(cfg[k] != self.cfg[k] for k in ("voice", "channels", "roles", "minimum", "warmup")):
                self.sessions, self.cursor = {}, None
            self.revision, self.cfg = revision + 1, cfg
            return True

    async def prune(self, now):
        async with self.lock:
            self.recent.expire(now)
            args = (self.guild, now - self.cfg["days"] * 86400)
            def delete(conn):
                conn.execute("""INSERT INTO activity_cutoff VALUES(?,?) ON CONFLICT(guild)
                                DO UPDATE SET stamp=max(stamp,excluded.stamp)""", args)
                conn.execute("DELETE FROM activity_detail WHERE guild=? AND stamp<?", args)
                conn.execute("DELETE FROM activity_events WHERE guild=? AND stamp<?", args)
            await self.tx(delete)

    def emit(self, events):
        for event in events:
            self.dispatch(event.kind, event)

    async def message(self, post):
        async with self.lock:
            cfg = self.cfg
            if (not cfg["messages"] or str(post.guild_id) != self.guild or not post.channel_id
                    or post.channel_id in cfg["channels"] or post.parent_id in cfg["channels"]
                    or set(post.roles).intersection(cfg["roles"])):
                return
            reason = self.recent.check(post, cfg)
            def write(conn):
                events = []
                if conn.execute("SELECT 1 FROM activity_cutoff WHERE guild=? AND stamp>?",
                                (self.guild, post.stamp)).fetchone():
                    return events
                last = conn.execute("""SELECT max(stamp) FROM activity_detail WHERE guild=?
                    AND member=? AND valid=1 AND event LIKE 'm:%'""",
                    (self.guild, str(post.user_id))).fetchone()[0]
                wait = last is not None and post.stamp - last < cfg["cooldown"]
                record(conn, self.guild, post.user_id, post.channel_id, f"m:{post.message_id}",
                       post.stamp, reason or ("cooldown" if wait else ""), events)
                return events
            self.emit(await self.tx(write))

    async def voice(self, seats, now, *, reset=False):
        async with self.lock:
            if not self.cfg["voice"]:
                self.sessions, self.cursor = {}, None
                return
            start = self.cursor
            if start is not None and now < start:
                if not reset:
                    return
                # A reconnect during a clock correction must not replay credited time.
                now = start
            # Never bridge offline periods or a missed heartbeat.
            recover = reset or start is None or now - start > 75
            old = {} if recover else self.sessions
            current = snapshot(seats, old, self.cfg, now)

            def write(conn):
                events = []
                for user, state in old.items():
                    t = start
                    while t < now:
                        stop = min(now, (t // 3600 + 1) * 3600)
                        threshold = state.since + self.cfg["warmup"]
                        valid = max(0, stop - max(t, threshold)) if state.eligible else 0
                        record(conn, self.guild, user, state.seat.channel, f"v:{user}:{t}:{stop}",
                               t, "vc", events, seconds=stop-t, active=valid, peak=state.people,
                               longest=stop-state.since, channel_longest=stop-state.entered)
                        t = stop
                if not recover:
                    for user, state in current.items():
                        if user not in old or old[user].seat.channel != state.seat.channel:
                            record(conn, self.guild, user, state.seat.channel,
                                   f"j:{user}:{state.seat.channel}:{now}", now, "join", events,
                                   joins=int(user not in old), entries=1, peak=state.people)
                return events
            events = await self.tx(write) if old or current else []
            self.sessions, self.cursor = current, now
            self.emit(events)

    async def visibility(self, user, public=None):
        def read(conn):
            args = self.guild, str(user)
            if public is not None:
                conn.execute("""INSERT INTO users(guild_id,user_id,stats_public) VALUES(?,?,?)
                              ON CONFLICT(guild_id,user_id) DO UPDATE SET stats_public=excluded.stats_public""",
                             (*args, int(public)))
            row = conn.execute("SELECT stats_public FROM users WHERE guild_id=? AND user_id=?", args).fetchone()
            return bool(row and row[0])
        if public is None:
            return await self.db.read_snapshot(read)
        return await self.tx(read)

    async def can_view(self, viewer, target):
        return viewer == target or await self.visibility(target)

    async def stats(self, user, period, now, channel=None):
        return await self.db.read_snapshot(lambda c: summarize(c, self.guild, user, period, now, channel))
