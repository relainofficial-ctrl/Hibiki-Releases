import asyncio
import json
import time

from .rules import defaults, decide, RULES


def encode(data):
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"))


class Store:
    def __init__(self, db, guild):
        self.db = db
        self.guild = str(guild)
        self.config = defaults()
        self.revision = 0
        self.lock = asyncio.Lock()

    async def transaction(self, fn):
        return await asyncio.to_thread(self.db._transaction, fn)

    async def load(self):
        def read(conn):
            # Single-instance service. An interrupted request may have reached Discord.
            conn.execute("""UPDATE mod_events SET result='中断・結果不明',strike=0
                            WHERE guild=? AND result='処理中'""", (self.guild,))
            return conn.execute("SELECT revision,settings FROM mod_config WHERE guild=?",
                                (self.guild,)).fetchone()
        row = await self.transaction(read)
        if row:
            self.revision, self.config = row[0], json.loads(row[1])
        await self.prune()

    def _prune(self, conn, days):
        params = (self.guild, int(time.time()) - days * 86400)
        conn.execute("DELETE FROM mod_events WHERE guild=? AND detected_at<?", params)
        conn.execute("DELETE FROM mod_changes WHERE guild=? AND changed_at<?", params)

    async def prune(self):
        await self.transaction(lambda c: self._prune(c, self.config["days"]))

    async def save(self, revision, config, admin):
        async with self.lock:
            if revision != self.revision:
                return False

            def write(conn):
                new = encode(config)
                conn.execute("INSERT INTO mod_changes VALUES(?,?,?,?,?,?)",
                             (self.guild, revision + 1, str(admin), int(time.time()),
                              encode(self.config), new))
                conn.execute("INSERT OR REPLACE INTO mod_config VALUES(?,?,?)",
                             (self.guild, revision + 1, new))
                self._prune(conn, config["days"])
            await self.transaction(write)
            self.config, self.revision = config, revision + 1
            return True

    async def claim(self, event, actor, hits, revision, now, channel=None, edited=False):
        # Persist the decision before contacting Discord. Never replay pending actions.
        async with self.lock:
            if revision != self.revision:
                return None
            cfg = self.config
            hit = max(hits, key=lambda h: (h.certain, h.level))
            reason = "・".join(f"{RULES[h.key][0]} {h.reason}" for h in hits)
            applied = {k: cfg[k] for k in ("test", "minutes", "steps", "severe", "days")}
            applied["rules"] = {h.key: cfg["rules"][h.key] for h in hits}

            def insert(conn):
                count, last = conn.execute(
                    """SELECT count(*),max(detected_at) FROM mod_events
                       WHERE guild=? AND actor=? AND strike=1 AND detected_at>?""",
                    (self.guild, str(actor), now - 86400)).fetchone()
                action = decide(cfg, hit, count)
                result = "処理中"
                if cfg["test"]:
                    result = "テスト"
                elif action == "log":
                    result = "通知のみ"
                elif last is not None and now - last < 15:
                    result = "連続検知・抑制"
                cursor = conn.execute(
                    """INSERT OR IGNORE INTO mod_events
                       (guild,event,actor,detected_at,kind,reason,severity,revision,
                        applied,planned,result,strike) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (self.guild, event, str(actor), now, hit.key, reason, hit.level, revision,
                     encode(applied), action, result, int(result == "処理中")))
                if cursor.rowcount:
                    if channel is not None:
                        conn.execute("INSERT INTO moderation_context VALUES(?,?,?,?)",
                                     (self.guild,event,str(channel),int(edited)))
                    return hit, action, result, reason
            return await self.transaction(insert)

    async def finish(self, event, action, result):
        await self.transaction(lambda c: c.execute(
            """UPDATE mod_events SET executed=?,result=?,strike=?
               WHERE guild=? AND event=?""",
            (action, result, int(result == "成功"), self.guild, event)).rowcount)

    async def investigate(self,kind,offset):
        def read(c):
            return c.execute("""SELECT detected_at,actor,severity,reason,planned,executed,result,revision,
                event,channel,edited FROM mod_events LEFT JOIN moderation_context USING(guild,event)
                WHERE guild=? AND (?='all' OR kind=? OR (?='edit' AND edited=1) OR (?='test' AND result='テスト'))
                ORDER BY detected_at DESC, event DESC LIMIT 6 OFFSET ?""",
                (self.guild,kind,kind,kind,kind,offset)).fetchall()
        return await self.transaction(read)

    async def history(self, changes=False, offset=0):
        def read(conn):
            if changes:
                sql = """SELECT changed_at,admin,revision,before_json,after_json FROM mod_changes
                         WHERE guild=? ORDER BY revision DESC LIMIT 6 OFFSET ?"""
            else:
                sql = """SELECT detected_at,actor,severity,reason,planned,executed,result,revision
                         FROM mod_events WHERE guild=? ORDER BY detected_at DESC,rowid DESC LIMIT 6 OFFSET ?"""
            return conn.execute(sql, (self.guild, offset)).fetchall()
        return await self.transaction(read)
