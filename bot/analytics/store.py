import asyncio
import json
import time

from bot.activity.model import period_start
from bot.economy.store import Economy
from bot.shop.model import require
from .periods import DAY


class Analytics(Economy):
    def __init__(self,db,guild):
        super().__init__(db,guild)
        self.lock = asyncio.Semaphore(2)
        self.cache = {}

    async def initialize(self):
        def write(c):
            c.execute("INSERT OR IGNORE INTO analytics_config(guild,started,updated) VALUES(?,0,0)",(self.guild,))
            for kind in ("week","month"):
                c.execute("INSERT OR IGNORE INTO report_config(guild,kind,effective) VALUES(?,?,0)",(self.guild,kind))
        await self.tx(write)

    async def config(self):
        def read(c):
            rev,k = c.execute("SELECT revision,minimum FROM analytics_config WHERE guild=?",(self.guild,)).fetchone()
            return rev,k,{kind:(on,ch,minute,version) for kind,on,ch,minute,version in c.execute(
                "SELECT kind,enabled,channel,minute,revision FROM report_config WHERE guild=?",(self.guild,))}
        return await self.read_snapshot(read)

    async def configure(self,actor,kind,version,values,now):
        g = self.guild
        def write(c):
            if kind=="privacy":
                require(5<=values[0]<=100,"最低人数は5〜100人です。")
                old = c.execute("SELECT minimum FROM analytics_config WHERE guild=?",(g,)).fetchone()
                changed = c.execute("""UPDATE analytics_config SET minimum=?,revision=revision+1
                    WHERE guild=? AND revision=?""",(values[0],g,version)).rowcount
            else:
                on,ch,minute = values
                require(kind in ("week","month") and on in (0,1) and 0<=minute<1440 and
                        (not on or (str(ch).isdecimal() and int(ch)>0)),"設定値が無効です。")
                old = c.execute("SELECT enabled,channel,minute FROM report_config WHERE guild=? AND kind=?",
                                (g,kind)).fetchone()
                changed = c.execute("""UPDATE report_config SET enabled=?,channel=?,minute=?,revision=revision+1,
                    effective=? WHERE guild=? AND kind=? AND revision=?""",(on,ch,minute,now,g,kind,version)).rowcount
                if changed:
                    c.execute("""UPDATE report_history SET state='cancelled' WHERE guild=? AND kind=?
                        AND state IN ('pending','retry','sending')""",(g,kind))
            require(changed,"別の管理者が変更しました。再読み込みしてください。")
            c.execute("INSERT INTO analytics_changes VALUES(?,?,?,?,?,?)",
                      (g,now,str(actor),kind,json.dumps(old),json.dumps(values)))
        await self.tx(write)
        self.cache.clear()

    async def member(self,uid,joined,now):
        await self.tx(lambda c:c.execute("INSERT OR IGNORE INTO membership_events VALUES(?,?,?,?)",
            (self.guild,str(uid),now,int(joined))).rowcount)

    async def sample(self,now,members,peak):
        g,day = self.guild,period_start("today",now)
        def write(c):
            c.execute("UPDATE analytics_config SET started=CASE WHEN started=0 THEN ? ELSE started END,updated=? WHERE guild=?",
                      (now,now,g))
            c.execute("INSERT OR REPLACE INTO member_samples VALUES(?,?,?)",(g,now,len(members)))
            c.execute("DELETE FROM analytics_presence WHERE guild=? AND day=?",(g,day))
            c.executemany("INSERT INTO analytics_presence VALUES(?,?,?,?)",[(g,day,str(m),t) for m,t in members.items()])
            joins,exits = c.execute("""SELECT coalesce(sum(joined),0),coalesce(sum(1-joined),0) FROM membership_events
                WHERE guild=? AND stamp>=? AND stamp<?""",(g,day,day+DAY)).fetchone()
            active,msg,vc = c.execute("""SELECT count(DISTINCT CASE WHEN eligible+active>0 THEN member END),
                coalesce(sum(messages),0),coalesce(sum(seconds),0) FROM activity_hours WHERE guild=? AND hour_utc>=?
                AND hour_utc<?""",(g,day,day+DAY)).fetchone()
            c.execute("""INSERT INTO analytics_days VALUES(?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(guild,day) DO UPDATE SET sampled=excluded.sampled,humans=excluded.humans,
                joins=excluded.joins,exits=excluded.exits,active=excluded.active,messages=excluded.messages,
                seconds=excluded.seconds,peak=max(peak,excluded.peak)""",(g,day,now,len(members),joins,exits,active,msg,vc,peak))
        await self.tx(write)

    async def log(self,kind,detail):
        now = int(time.time())
        def write(c):
            c.execute("INSERT INTO diagnostic_history VALUES(?,?,?,?)",(self.guild,now,kind,detail[:100]))
            c.execute("DELETE FROM diagnostic_history WHERE guild=? AND stamp<?",(self.guild,now-30*DAY))
        await self.tx(write)

    async def analyze(self,period,unit="day"):
        from .metrics import compare
        async with self.lock:
            return await self.read_snapshot(lambda c:compare(c,self.guild,period,unit))
