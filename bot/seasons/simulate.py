"""Run a full calendar through the SQLite migration, freeze and delivery services."""
import asyncio
import csv
import tempfile
from datetime import datetime
from pathlib import Path

from bot.activity.model import JST,local
from bot.db import Database
from bot.profile.store import Profiles
from .store import Seasons


def populate(c,g,s,member,xp,days,public=True):
    m = str(member)
    c.execute("""INSERT INTO users(guild_id,user_id,stats_public) VALUES(?,?,?)
        ON CONFLICT(guild_id,user_id) DO UPDATE SET stats_public=excluded.stats_public""",(g,m,public))
    for key in ("",s.key):
        before = c.execute("SELECT units FROM xp_scores WHERE guild=? AND member=? AND season=?",(g,m,key)).fetchone()
        c.execute("INSERT OR REPLACE INTO xp_scores VALUES(?,?,?,?)",(g,m,key,str((int(before[0]) if before else 0)+xp*60)))
    for n in range(days):
        t = s.start+n*86400
        c.execute("INSERT INTO activity_hours VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                  (g,m,"1",t,t,t+600,10,10,600,600,1,1,2,600,600,t,t,0,600,0,600))


async def simulate():
    with tempfile.TemporaryDirectory() as folder:
        db = Database(Path(folder)/"simulation.db")
        await db.initialize(12)
        profiles = Profiles(db,12)
        await profiles.initialize(int(datetime(2028,1,1,tzinfo=JST).timestamp()))
        service = Seasons(db,12)
        current = int(datetime(2028,1,1,tzinfo=JST).timestamp())
        await service.initialize(current)
        result = []
        for month in range(1,13):
            s = (await service.seasons())[0]
            def seed(c):
                for uid,xp in enumerate([91000,68000,68000 if month%3==0 else 46000,31000,15000,5000,4900,94000,60000],1):
                    populate(c,"12",s,uid,xp,6 if uid==8 else 12,uid!=9)
            await service.tx(seed)
            await profiles.process()
            await service.tick(s.end)
            await service.tick(s.deadline-1)
            assert (await service.seasons())[1].state=="closing"
            await service.tick(s.deadline)
            partial = await service.distribute(s.deadline,limit=4)
            service = Seasons(db,12)
            await service.initialize(s.deadline+1)
            rest = await service.distribute(s.deadline+1)
            assert await service.distribute(s.deadline+2)==0
            def verify(c):
                count = lambda sql:c.execute(sql,("12",s.key)).fetchone()[0]
                participants = count("SELECT participants FROM season_final WHERE guild=? AND season=?")
                entries = count("SELECT count(*) FROM season_snapshot WHERE guild=? AND season=? AND metric='xp_month'")
                payouts = count("SELECT count(*) FROM season_deliveries WHERE guild=? AND season=?")
                ranks = count("SELECT count(*) FROM season_deliveries WHERE guild=? AND season=? AND tier LIKE 'p%'")
                sales = count("SELECT count(*) FROM season_assets WHERE guild=? AND season=? AND purpose='sale'")
                assert (entries,participants,ranks,sales)==(8,6,6,3)
                assert payouts==partial+rest
                assert not c.execute("PRAGMA foreign_key_check").fetchone()
                return [s.number,s.key,(s.end-s.start)//86400,local(s.deadline).strftime("%Y-%m-%d %H:%M"),
                        entries,participants,ranks,payouts-ranks,partial,rest,sales]
            result.append(await service.read(verify))
        return result


if __name__=="__main__":
    records = asyncio.run(simulate())
    with Path("docs/season-simulation.csv").open("w",encoding="utf-8-sig",newline="") as f:
        csv.writer(f,lineterminator="\n").writerows([["番号","対象月","日数","確定可能日時JST","公開人数","入賞資格人数",
            "順位報酬件数","到達報酬件数","停止前配布","復旧配布","限定商品"],*records])
    print([sum(row[n] for row in records) for n in range(4,11)])
