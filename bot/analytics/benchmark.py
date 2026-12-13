"""Run against disposable WAL files only."""
import asyncio
import csv
import tempfile
import time
from pathlib import Path
from bot.db import Database
from .diagnostics import rss
from .periods import window
from .store import Analytics


async def main():
    with tempfile.TemporaryDirectory() as tmp:
        db=Database(Path(tmp)/"load.sqlite3")
        await db.initialize(1)
        s=Analytics(db,1)
        await s.initialize()
        w=window("90",int(time.time()))
        def seed(c):
            def rows():
                for i in range(120000):
                    h=w.start+(i//1000)*3600
                    yield ("1",str(i%1000),str(i%20),h,h,h,3,1,60,30,1,1,2,60,60,h,h,0,0,0,0)
            c.executemany("INSERT INTO activity_hours VALUES("+",".join(["?"]*21)+")",rows())
            c.executemany("""INSERT INTO coin_transactions VALUES(NULL,'1',?,?,'credit','message',?,'',180,3,3,0)""",
                          ((str(i%1000),str(i),w.start+i) for i in range(100000)))
        await s.tx(seed)
        rows=[]
        for trial in range(3):
            start=time.perf_counter()
            task=asyncio.create_task(s.analyze(w))
            await asyncio.sleep(.02)
            write=time.perf_counter()
            await s.member(1001,True,w.start+trial)
            latency=time.perf_counter()-write
            r=await task
            elapsed=time.perf_counter()-start
            assert r.sections["messages"]["総投稿"][0]==360000
            assert r.sections["economy"]["発行量"][0]==300000
            rows.append([trial+1,120000,100000,round(elapsed,3),round(latency*1000,2),round((rss() or 0)/2**20,1)])
        with Path("docs/analytics-load.csv").open("w",newline="",encoding="utf8") as f:
            writer=csv.writer(f)
            writer.writerow(["trial","activity_rows","transactions","analysis_s","concurrent_write_ms","rss_after_MiB"])
            writer.writerows(rows)
        print(rows)


if __name__=="__main__":
    asyncio.run(main())
