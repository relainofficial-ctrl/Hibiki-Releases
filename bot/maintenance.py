"""Finite, signed maintenance protocol. Only the Bot process owns the database."""
import asyncio
import base64
import json
import hashlib
import secrets
import shutil
import sqlite3
import threading
import time
import zipfile
from contextlib import closing
from pathlib import Path

from ops.common import atomic, syncdir
from ops import renewal_core as core
from . import VERSION
from .health import QUEUES
from .db import settling
from .exchange import raw, require
from .publisher import Publisher, verify

DOMAIN = "hibiki-operations-v1"
CHUNK = 2 * 1024 * 1024
CHECKS = dict(QUEUES, role_sync="state NOT IN ('ok','deleted')")


def counts(c):
    return {k:c.execute(f'SELECT count(*) FROM "{k}" WHERE {where}').fetchone()[0]
            for k,where in CHECKS.items()}


def postcheck(c, folder, guild):
    p = json.loads((folder/"plan.json").read_bytes())
    key = core.sha(folder/"plan.json")
    before = p["before"]
    after = core.state(c)
    require(p["guild"] == guild and (folder/"consumed").read_text() == key, "承認履歴不一致")
    require(all(after[k] == before[k] for k in core.KEEP - {"diagnostic_history"}), "維持データ不一致")
    require(not any(after[k][0] for k in core.CLEAR + ["analytics_days","analytics_presence"]), "旧データあり")
    require(after["diagnostic_history"][0] == before["diagnostic_history"][0]+1, "監査件数不一致")
    row = c.execute("SELECT stamp FROM diagnostic_history WHERE guild=? AND kind='renewal20' AND detail=?",
                    (guild,key)).fetchall()
    require(len(row)==1 and row==c.execute("SELECT stamp FROM activity_cutoff WHERE guild=?",(guild,)).fetchall(),
            "確定時刻不一致")
    require(c.execute("SELECT sql FROM sqlite_schema WHERE name='frozen_snapshot_delete'").fetchone()==(core.GUARD,),
            "保護トリガー不一致")
    for table in ("activity_detail","activity_events","mission_inputs","xp_ledger","coin_queue","drop_events"):
        require(c.execute("SELECT 1 FROM sqlite_schema WHERE type='trigger' AND name=?",("renewal_"+table,)).fetchone(),
                "再流入防止の検査失敗")
    require(core.sha(folder/"before.db")==p["backup"], "退避DB不一致")
    with closing(sqlite3.connect((folder/"before.db").as_uri()+"?mode=ro",uri=True)) as old:
        for table,skip in (("permanent_panels",{"digest","checked"}),("season_final",{"participants"})):
            fields = ",".join('"'+r[1]+'"' for r in c.execute("PRAGMA table_info("+table+")") if r[1] not in skip)
            q = f"SELECT {fields} FROM {table} ORDER BY rowid"
            require(c.execute(q).fetchall()==old.execute(q).fetchall(),"投稿ID・シーズン設定不一致")
    require(not c.execute("SELECT 1 FROM season_final WHERE participants<>0").fetchone(),"人数不一致")


class Control:
    def __init__(self, db, guild, signers):
        self.db,self.guild,self.signers=db,str(guild),signers
        self.root=db.path.parent/"maintenance21"
        self.root.mkdir(mode=0o750,exist_ok=True)
        require(not self.root.is_symlink(),"保守領域不正")
        self.path=self.root/"state.json"
        self.mutex=threading.RLock()
        self.signal=threading.Event()
        self.cancel=threading.Event()
        self.ready=lambda:False
        self.offline=False
        require(not self.path.is_symlink(),"保守状態不正")
        self.s=json.loads(self.path.read_bytes()) if self.path.exists() else {"stage":"running","guild":self.guild}
        require(self.s["guild"]==self.guild,"対象不一致")
        self.db.paused=self.paused
        if self.stage=="committing":
            try:
                self.read(lambda c:postcheck(c,self.folder,self.guild))
                self.save("completed")
            except Exception:
                self.save("hold",error="確定状態が不明です。再送せず保全資料と監査履歴を確認してください。")
        elif self.stage in ("draining","making"):
            self.save("interrupted",error="前回の処理が中断しました。通常再開後に状況を確認してください。")
        else:
            self.save(self.stage)

    @property
    def folder(self):
        name=self.s["job"]
        require(len(name)==32 and all(x in "0123456789abcdef" for x in name),"作業番号不正")
        return self.root/name

    @property
    def stage(self):
        return self.s["stage"]

    @property
    def paused(self):
        return self.stage!="running"

    def save(self,stage,**extra):
        with self.mutex:
            data=dict(self.s,stage=stage,nonce=secrets.token_hex(24),**extra)
            atomic(self.path,raw(data),mode=0o640)
            self.s=data
            syncdir(self.root)

    def read(self,fn):
        with closing(sqlite3.connect(self.db.path.resolve(strict=True).as_uri()+"?mode=ro",uri=True,timeout=4)) as c:
            c.execute("BEGIN")
            return fn(c)

    def info(self):
        def snapshot(c):
            rev=c.execute("SELECT max(revision) FROM content_history WHERE guild=?",(self.guild,)).fetchone()[0]
            used=bool(c.execute("SELECT 1 FROM sqlite_schema WHERE name=?",(core.MARK,)).fetchone())
            return dict(queues=counts(c),revision=rev,used=used)
        s=self.s
        return dict(s,**self.read(snapshot),version=VERSION,online=self.ready(),offline=self.offline,
                    clock=int(time.time()),domain=DOMAIN)

    def safe(self):
        for file in ("pending.json","rejected.json"):
            p=self.db.path.parent/"publication"/file
            require(not p.exists() and not p.is_symlink(),"保留・拒否された公開処理を確認してください")
        require(not any(self.read(counts).values()),"キューが残っています")

    def prepare(self):
        self.safe()
        require(shutil.disk_usage(self.root).free > self.db.path.stat().st_size*5+
                sum(p.stat().st_size for p in (self.db.path.parent/"publication/assets").glob("*.png"))*2+
                128*1024**2, "空き容量不足")
        f=self.folder
        key=core.plan(self.db.path,self.guild,f,backup_only=self.info()['used'])
        p=json.loads((f/"plan.json").read_bytes())
        dest=f/"backup.zip"
        with zipfile.ZipFile(dest,"x",zipfile.ZIP_DEFLATED,compresslevel=1) as z:
            for name in ("before.db","role-review.json","plan.json"):
                z.write(f/name,name)
            for image in sorted((f/"assets").glob("*.png")):
                z.write(image,"assets/"+image.name)
        with zipfile.ZipFile(dest) as z:
            require(z.testzip() is None,"書庫検査失敗")
        with dest.open("r+b") as stream:
            import os
            os.fsync(stream.fileno())
        syncdir(f)
        require(time.time()<p["expires"],"承認期限切れ")
        summary={name:[row[0],"維持" if name in core.KEEP else "再生成" if name in core.REBUILD else "初期化"]
                 for name,row in p["before"].items()}
        self.save("preview",digest=key,archive=core.sha(dest),size=dest.stat().st_size,
                  expires=p["expires"],tables=summary,roles=len(json.loads((f/"role-review.json").read_bytes())))

    def work(self,action):
        try:
            if action=="prepare":
                self.prepare()
            else:
                self.safe()
                require(core.sha(self.folder/"backup.zip")==self.s["archive"],"退避書庫の変更")
                core.consume(self.db.path,self.guild,self.folder,self.s["digest"])
                self.read(lambda c:postcheck(c,self.folder,self.guild))
                self.save("completed")
        except Exception as exc:
            self.save("hold" if action=="commit" else "interrupted",
                      error=type(exc).__name__+" ・ 検査失敗。再送せず状態と退避資料を確認してください。")

    def run_job(self,action):
        threading.Thread(target=self.work,args=(action,),daemon=False).start()

    def handle(self,req):
        if req=={"op":"operations"}:
            return self.info()
        require(set(req)=={"op","body","signature"} and req["op"]=="maintenance","操作不許可")
        b=req["body"]
        require(type(b) is dict and len(raw(req))<8192 and set(b)==
                {"domain","guild","action","nonce","time","index","archive","digest","receipt","proof"},"形式不正")
        require(b["domain"]==DOMAIN and b["guild"]==self.guild and type(b["time"]) is int
                and abs(time.time()-b["time"])<=60,"対象または署名時刻不一致")
        verify(b,req["signature"],self.signers)
        with self.mutex:
            action=b["action"]
            require(b["nonce"]==self.s["nonce"] and b["archive"]==self.s.get("archive","")
                    and b["digest"]==self.s.get("digest",""),"状態が変わりました。再取得してください")
            if action=="pause":
                require(not self.paused and not self.offline and self.ready(),"稼働状態を確認してください")
                def fence(c):
                    self.save("draining",started=int(time.time()),tables={},job="",digest="",expires=0,archive="",receipt="",error="")
                    self.db.paused=True
                self.db._transaction(fence)
                self.signal.set()
            elif action=="cancel":
                require(self.stage=="draining","処理状態を確認してください")
                self.cancel.set()
                self.save("draining",error="中断しています")
            elif action=="resume":
                require(self.offline and self.stage in ("paused","preview","saved","interrupted","completed"),"再開不可")
                if self.stage=="completed":
                    self.read(lambda c:postcheck(c,self.folder,self.guild))
                self.save("running",error="")
                self.signal.set()
            elif action=="prepare":
                require(self.offline and self.stage in ("paused","preview","saved") ,"停止未完了")
                self.save("making",job=secrets.token_hex(16),tables={},error="",archive="",digest="",receipt="",expires=0)
                self.run_job(action)
            elif action in ("chunk","saved","commit"):
                require(self.offline and self.stage in ("preview","saved") and time.time()<self.s["expires"],
                        "承認期限または作業状態を確認してください")
                if action=="chunk":
                    n=b["index"]
                    require(type(n) is int and 0<=n*CHUNK<self.s["size"],"範囲外")
                    with (self.folder/"backup.zip").open("rb") as f:
                        f.seek(n*CHUNK)
                        return dict(guild=self.guild,data=base64.b64encode(f.read(CHUNK)).decode())
                if action=="saved":
                    r=b["receipt"]
                    require(type(r) is str and len(r)==64 and all(c in "0123456789abcdef" for c in r),"保全証明不正")
                    challenge=hashlib.sha256(self.s["nonce"].encode())
                    with (self.folder/"backup.zip").open("rb") as f:
                        for buf in iter(lambda:f.read(CHUNK),b""):
                            challenge.update(buf)
                    require(challenge.hexdigest()==b["proof"],"保全データの転送確認に失敗しました")
                    self.save("saved",receipt=r)
                else:
                    require(not self.info()["used"] and self.stage=="saved" and b["receipt"]==self.s["receipt"],"Windows保全が必要です")
                    self.save("committing")
                    self.run_job(action)
            else:
                raise ValueError("未対応の操作")
            return self.info()

async def finish_voice(bot, stamp):
    cog=bot.get_cog("ActivityStats")
    async with cog.gateway_lock:
        if cog.connected:
            guild=bot.get_guild(bot.target.id)
            if guild and not guild.unavailable:
                await cog.ledger.voice({},stamp)
        cog.connected=False
        cog.ledger.sessions={}
        cog.ledger.cursor=None


async def drain(bot, control, seconds=120):
    from .shop.drops import process
    token=settling.set(bot.db)
    try:
        async with asyncio.timeout(seconds):
            await finish_voice(bot,control.s["started"])
            while True:
                require(not control.cancel.is_set() and bot.is_ready(),"処理中断またはGateway切断")
                pending=await asyncio.to_thread(control.read,counts)
                if not any(pending.values()):
                    with control.mutex:
                        require(not control.cancel.is_set(),"処理中断")
                        control.save("paused")
                    return
                for name in ("Growth","Currency","Missions"):
                    await bot.get_cog(name).drain(silent=True)
                items=bot.get_cog("Items")
                await process(items.store)
                guild=bot.get_guild(bot.target.id)
                if pending["role_sync"]:
                    await items.roles.sync(guild)
                await bot.get_cog("Profiles").store.process()
                season=bot.get_cog("SeasonSystem")
                await season.store.tick()
                await season.store.distribute()
                await season.send_notifications()
                await asyncio.sleep(.4)
    except Exception as exc:
        control.save("interrupted",error=type(exc).__name__+" ・ 未処理を確認し、通常再開後に再試行してください。")
    finally:
        settling.reset(token)


class OfflineBridge:
    # Same UID, framing and socket permissions. No publish or content requests here.
    listen=Publisher.listen

    def __init__(self,control):
        self.handle=control.handle
        self.lock=asyncio.Lock()


async def serve(bot_type,config,uid,path,signers):
    from .db import Database
    db=Database(config.data/"bot.sqlite3")
    control=Control(db,config.guild_id,signers)
    if control.paused:
        control.offline=True
        bridge=OfflineBridge(control)
        await bridge.listen(uid,path)
        async with bridge.server:
            while not control.signal.is_set():
                await asyncio.sleep(.2)
            await asyncio.sleep(.5)
        return True
    async with bot_type(config) as bot:
        bot.db=db
        bot.operations=control
        control.ready=bot.is_ready
        session=asyncio.create_task(bot.start(config.token,reconnect=True))
        while not control.signal.is_set():
            if session.done():
                await session
                return False
            await asyncio.sleep(.2)
        await drain(bot,control)
        await asyncio.sleep(.5)
        await bot.close()
        await session
        return True
