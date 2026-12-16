"""Repeatable single-metric public leaderboard benchmark with synthetic activity."""
from pathlib import Path
import importlib.util
import sqlite3,statistics,sys,time,tempfile
from types import SimpleNamespace
from bot.db import Database,MIGRATIONS
from bot.seasons import ranking
from contextlib import closing

spec=importlib.util.spec_from_file_location("bot.seasons.previous",Path(sys.argv[1])/"bot/seasons/ranking.py")
old=importlib.util.module_from_spec(spec)
spec.loader.exec_module(old)
s=SimpleNamespace(key="2026-12",start=0,end=1000000000,state="open")
with tempfile.TemporaryDirectory() as td:
    p=Path(td)/"x.db"
    Database(p)._initialize(12,MIGRATIONS)
    with closing(sqlite3.connect(p)) as c:
        c.executemany("INSERT INTO users(guild_id,user_id,stats_public) VALUES('12',?,?)",((str(i),i%13!=0) for i in range(5000)))
        c.executemany("INSERT INTO activity_hours VALUES('12',?,'7',?,1,2,20,?,600,?,1,1,2,0,0,NULL,NULL,0,0,0,0)",((str(i),3600*j,(i+j)%19,10+((31*i+j)%590)) for i in range(5000) for j in range(20)))
        c.commit()
        print("Windows, SQLite",sqlite3.sqlite_version,"5000 members, 100000 activity rows, warm median of 5, ms")
        for metric,page in [('messages',0),('vc_month',210),('messages',9999)]:
            def call(mod):
                return vars(mod.board(c,'12',s,metric,'144',page,72000))
            ref=call(old)
            assert call(ranking)==ref
            times=[[],[]]
            for n in range(5):
                for k in (n%2,1-n%2):
                    t=time.perf_counter()
                    assert call((old,ranking)[k])==ref
                    times[k].append((time.perf_counter()-t)*1000)
            print(metric,ref['page']+1,'of',ref['pages'],'beta14/beta15',*(round(statistics.median(t),2) for t in times),'results identical')
