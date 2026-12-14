import hashlib
import os
import re
import shutil
import sqlite3
import tempfile
import time
import uuid
from contextlib import closing
from datetime import datetime
from pathlib import Path
from .common import JST,check,read,save,space,syncdir,version

DB="bot.sqlite3"


def checksum(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f,"sha256").hexdigest()


def database(path):
    check(path.is_file() and path.resolve()==path,"database-path")
    for suffix in ("-wal","-shm","-journal"):
        check(not Path(str(path)+suffix).is_symlink(),"database-link")
    return closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True,timeout=10))


def integrity(path):
    with database(path) as c:
        check(c.execute("PRAGMA integrity_check").fetchall()==[("ok",)] and
              not c.execute("PRAGMA foreign_key_check").fetchone(),"integrity")
        guilds=c.execute("SELECT guild_id FROM guild_settings").fetchall()
        check(len(guilds)==1 and guilds[0][0].isdecimal(),"guild")
        return guilds[0][0]


def clone(source,target):
    check(not target.exists() and not target.is_symlink() and target.parent.resolve()==target.parent,"restore-exists")
    space(target.parent,source.stat().st_size)
    with database(source) as src,closing(sqlite3.connect(target)) as dst:
        deadline=time.monotonic()+600
        def progress(*args):
            check(time.monotonic()<deadline,"backup-timeout")
        src.backup(dst,pages=256,progress=progress,sleep=.05)
        dst.execute("PRAGMA journal_mode=DELETE")
    return integrity(target)


def verify(folder):
    check(folder.is_dir() and folder.resolve()==folder,"backup-path")
    info=read(folder/"index.json")
    version(info["version"])
    check(DB in info["files"] and "settings.json" in info["files"],"backup-index")
    for name,h in info["files"].items():
        path=folder/name
        check((name in (DB,"settings.json","pending.json") or re.fullmatch("assets/[a-zA-Z0-9_-]+\\.png",name))
              and path.resolve()==path and checksum(path)==h,"backup-hash")
    check(integrity(folder/DB)==info["guild"],"backup-guild")
    return info


def snapshot(l,kind,now):
    from .policy import preferences
    check(kind in ("regular","before","final","manual"),"backup-kind")
    source=l.target(l.live)/DB
    app=l.target(l.current)
    tag=(app/"VERSION").read_text().strip()
    version(tag)
    space(l.backups,source.stat().st_size*2+32*1024**2)
    dest=l.backups/f"{now}-{kind}-{uuid.uuid4().hex[:10]}"
    with tempfile.TemporaryDirectory(dir=l.backups) as scratch:
        tmp=Path(scratch)/"copy"
        tmp.mkdir(mode=0o700)
        guild=clone(source,tmp/DB)
        (tmp/"assets").mkdir()
        for asset in (app/"bot/shop/assets").glob("*.png"):
            check(asset.is_file() and asset.resolve()==asset,"asset")
            shutil.copyfile(asset,tmp/"assets"/asset.name)
        for asset in (source.parent/"publication"/"assets").glob("hm_*.png"):
            check(re.fullmatch(r"hm_[a-f0-9]{24}\.png",asset.name) and asset.is_file() and
                  asset.resolve()==asset and asset.stat().st_size<=2*1024**2 and
                  asset.stem=="hm_"+checksum(asset)[:24],"content-asset")
            shutil.copyfile(asset,tmp/"assets"/asset.name)
        pending=source.parent/"publication"/"pending.json"
        if pending.exists():
            check(pending.resolve()==pending and pending.is_file() and pending.stat().st_size<=70*1024**2,"pending path")
            shutil.copyfile(pending,tmp/"pending.json")
        check(any((tmp/"assets").iterdir()),"missing-assets")
        save(tmp/"settings.json",preferences(l))
        files={p.relative_to(tmp).as_posix():checksum(p) for p in tmp.rglob("*") if p.is_file()}
        save(tmp/"index.json",dict(guild=guild,version=tag,kind=kind,stamp=now,files=files))
        verify(tmp)
        for p in tmp.rglob("*"):
            if p.is_file() and os.name=="posix":
                with p.open("rb") as f:
                    os.fsync(f.fileno())
        syncdir(tmp/"assets")
        syncdir(tmp)
        tmp.rename(dest)
        syncdir(l.backups)
    return dest


def keep(stamps):
    selected=set(sorted(stamps,reverse=True)[:4])
    for fmt,n in (("%Y-%m-%d",14),("%G-%V",8),("%Y-%m",12)):
        groups={}
        for t in sorted(stamps,reverse=True):
            groups.setdefault(datetime.fromtimestamp(t,JST).strftime(fmt),t)
        selected.update(list(groups.values())[:n])
    return selected


def prune(l):
    items={}
    for p in l.backups.iterdir():
        match=re.fullmatch(r"([0-9]+)-regular-[0-9a-f]{10}",p.name)
        if match and p.is_dir() and p.resolve()==p:
            items[p]=int(match[1])
    retained=keep(list(items.values()))
    for p,t in items.items():
        if t not in retained and verify(p)["kind"]=="regular":
            shutil.rmtree(p)


def restore_test(folder):
    info=verify(folder)
    with tempfile.TemporaryDirectory(dir=folder.parent) as tmp:
        path=Path(tmp).resolve()
        check(clone(folder/DB,path/DB)==info["guild"],"restore")
        shutil.copytree(folder/"assets",path/"assets")
        if "pending.json" in info["files"]:
            shutil.copyfile(folder/"pending.json",path/"pending.json")
        shutil.copyfile(folder/"settings.json",path/"settings.json")
        for name,h in info["files"].items():
            if name!=DB:
                check(checksum(path/name)==h,"asset-restore")
    return info["version"]
