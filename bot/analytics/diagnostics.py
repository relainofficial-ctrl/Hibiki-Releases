import asyncio
import json
import os
import shutil
import time
from pathlib import Path
from discord.ext import tasks
from bot.missions.model import bounds
from bot.missions.store import config

QUEUES={"xp_ledger":"state IN ('pending','error')","coin_queue":"state IN ('pending','error')",
        "mission_inputs":"processed=0","drop_events":"processed=0","role_sync":"state='pending'",
        "achievement_queue":"1","season_queue":"1","deferred_missions":"1",
        "report_history":"state IN ('pending','retry','sending')","season_notifications":"1"}


def rss():
    try:
        if os.name=="nt":
            import ctypes as ct
            class Counters(ct.Structure):
                _fields_=[("size",ct.c_ulong),("faults",ct.c_ulong),("peak",ct.c_size_t),
                          ("current",ct.c_size_t),("rest",ct.c_size_t*6)]
            data=Counters()
            data.size=ct.sizeof(data)
            if ct.windll.psapi.GetProcessMemoryInfo(ct.c_void_p(-1),ct.byref(data),data.size):
                return data.current
        else:
            return int(Path("/proc/self/statm").read_text().split()[1])*os.sysconf("SC_PAGE_SIZE")
    except (OSError,ValueError,AttributeError,IndexError):
        return None


def flags(c,g):
    now=int(time.time())
    def first(query,default=1):
        row=c.execute(query,(g,)).fetchone()
        return row[0] if row else default
    cfg=json.loads(first("SELECT data FROM profile_config WHERE guild=?","{}"))
    activity=json.loads(first("SELECT config FROM activity_settings WHERE guild=?","{}"))
    rules=json.loads(first("SELECT settings FROM mod_config WHERE guild=?","{}")).get("rules",{})
    shop=json.loads(first("SELECT settings FROM shop_versions WHERE guild=? ORDER BY revision DESC LIMIT 1","{}"))
    xp=first("SELECT enabled FROM xp_config WHERE guild=?")
    money=first("SELECT enabled FROM coin_config WHERE guild=?")
    def on(kind):
        return config(c,g,kind,bounds(kind,now)[0])["enabled"]
    return dict(stats=activity.get("messages",True) or activity.get("voice",True),level=xp,prestige=xp,wallet=money,
                daily=on("check") and money and xp,mission=any(on(k) for k in ("day","week","month")),
                shop=shop.get("enabled") and money,profile=cfg.get("profile"),achievement=cfg.get("achievements"),
                title=cfg.get("titles"),season=first("SELECT enabled FROM seasons WHERE guild=? ORDER BY start DESC LIMIT 1"),
                moderation=not rules or any(r[0] for r in rules.values()))


class Diagnostics:
    def __init__(self,store):
        self.store=store
        self.checked=0
        self.integrity="未検査"
        self.clock=time.monotonic()
        self.cpu=time.process_time()
        self.lock=asyncio.Lock()

    async def read(self,bot,detail):
        g=self.store.guild
        now=int(time.time())
        def query(c):
            queues={table:c.execute(f"SELECT count(*) FROM {table} WHERE guild=? AND {where}",(g,)).fetchone()[0]
                    for table,where in QUEUES.items()}
            season=c.execute("SELECT name FROM seasons WHERE guild=? AND state='open'",(g,)).fetchone()
            errors=c.execute("SELECT count(*) FROM diagnostic_history WHERE guild=? AND stamp>=? AND kind!='ok'",
                             (g,now-86400)).fetchone()[0]
            last=c.execute("SELECT max(stamp) FROM diagnostic_history WHERE guild=? AND kind='ok'",(g,)).fetchone()[0]
            latest=list(c.execute("""SELECT stamp,kind,detail FROM diagnostic_history WHERE guild=? AND kind!='ok'
                                    ORDER BY stamp DESC LIMIT 3""",(g,)))
            faults=sum(c.execute(f"SELECT count(*) FROM {t} WHERE guild=? AND error IS NOT NULL",(g,)).fetchone()[0]
                       for t in ("xp_ledger","coin_queue","drop_events","achievement_queue","season_queue","report_history"))
            return queues,season,errors,last,latest,faults,flags(c,g)
        queues,season,errors,last,latest,faults,features=await self.store.read_snapshot(query)
        fields={"有効機能":f"{sum(map(bool,features.values()))} / {len(features)}",
                "未処理":str(sum(queues.values())),"エラー":f"診断24h {errors} ・ 台帳 {faults}",
                "シーズン":season[0] if season else "開催なし"}
        if not detail:
            return fields
        async with self.lock:
            if now-self.checked>=21600:
                self.integrity=await self.store.read_snapshot(lambda c:
                    "正常" if c.execute("PRAGMA quick_check(1)").fetchone()==("ok",) else "異常")
                self.checked=now
        path=bot.db.path
        memory,free,size=await asyncio.to_thread(lambda:(rss(),shutil.disk_usage(path.parent).free,path.stat().st_size))
        clock,cpu=time.monotonic(),time.process_time()
        fields.update({"CPU（Bot・1コア基準）":f"{(cpu-self.cpu)/max(.001,clock-self.clock):.1%}",
                       "メモリ":f"{memory/2**20:.1f} MiB" if memory else "計測不可",
                       "空き容量":f"{free/2**30:.1f} GiB","DB本体":f"{size/2**20:.1f} MiB",
                       "SQLite quick_check":f"{self.integrity} <t:{self.checked}:R>",
                       "Gateway":f"{bot.latency*1000:.0f} ms" if bot.is_ready() else "計測待ち",
                       "最終正常処理（分析）":f"<t:{last}:R>" if last else "未観測"})
        self.clock,self.cpu=clock,cpu
        fields["モジュール・バックグラウンド処理"]="\n".join(
            name+"　"+("停止あり" if any(not loop.is_running() or loop.failed() for loop in
            (getattr(cog,k) for k,v in vars(type(cog)).items() if isinstance(v,tasks.Loop))) else "稼働")
            for name,cog in bot.cogs.items())
        fields["機能設定"]=" ・ ".join(f"{k} {'ON' if v else 'OFF'}" for k,v in features.items())
        fields["キュー"]=" ・ ".join(f"{k} {v}" for k,v in queues.items() if v) or "なし"
        fields["直近エラー"]="\n".join(f"<t:{t}:R> {kind} {name}" for t,kind,name in latest) or "記録なし"
        return fields
