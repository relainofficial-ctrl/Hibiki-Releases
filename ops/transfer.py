"""Offline handoff. No network, service control, automatic activation or overwrite."""
import argparse
import asyncio
import tempfile
from contextlib import nullcontext
from pathlib import Path
from .backup import DB, database, integrity, clone, checksum
from .common import lock, check, save, read
from bot.db import Database


def inventory(path):
    integrity(path)
    with database(path) as c:
        names=[r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
        counts={t:c.execute('SELECT count(*) FROM "' + t.replace('"','""') + '"').fetchone()[0] for t in names}
        check(c.execute("SELECT max(version) FROM schema_migrations").fetchone()[0] in (11,12,13),"schema")
        return counts


def compare(original,copy):
    expected,actual=inventory(original),inventory(copy)
    upgrade=expected["schema_migrations"] < actual["schema_migrations"]
    if upgrade:
        if expected["schema_migrations"]==11:
            expected.update(hibiki_roles=0,hibiki_role_history=0)
        expected["schema_migrations"]=actual["schema_migrations"]
        if actual["schema_migrations"]==13:
            expected.update(content_history=0)
    check(expected==actual,"row-counts")
    with database(copy) as c:
        c.execute("ATTACH DATABASE ? AS src",(original.as_uri()+"?mode=ro",))
        for name in inventory(original):
            quoted='"'+name.replace('"','""')+'"'
            if upgrade and name=="schema_migrations":
                check(not c.execute("SELECT * FROM src.schema_migrations EXCEPT SELECT * FROM main.schema_migrations LIMIT 1").fetchone(),"migration-history")
                continue
            for a,b in (("src","main"),("main","src")):
                check(not c.execute(f"SELECT * FROM {a}.{quoted} EXCEPT SELECT * FROM {b}.{quoted} LIMIT 1").fetchone(),"row-drift")


def verify(folder,guild):
    meta=read(folder/"transfer.json")
    path=folder/DB
    check(checksum(path)==meta["sha256"] and integrity(path)==str(guild),"transfer-mismatch")
    check(inventory(path)==meta["counts"],"inventory")
    return path


def export(source,dest,final=False):
    guard=source/"handoff.lock"
    with lock(source/"session.lock") if final else nullcontext():
        check(not guard.exists(),"already-frozen")
        dest.mkdir(mode=0o700)
        if final:
            guard.touch(mode=0o600,exist_ok=False)
        path=dest/DB
        guild=clone(source/DB,path)
        save(dest/"transfer.json",dict(counts=inventory(path),sha256=checksum(path),final=final))
        verify(dest,guild)
        return guild


def stage(folder,dest,guild,final=False):
    source=verify(folder,guild)
    if final:
        check(read(folder/"transfer.json")["final"] is True,"rehearsal-only")
    dest.mkdir(mode=0o700)
    target=dest/DB
    clone(source,target)
    asyncio.run(Database(target).initialize(guild))
    compare(source,target)
    with database(target) as c:
        check(c.execute("PRAGMA journal_mode").fetchone()[0]=="wal","wal")
    if final:
        target.chmod(0o660)
        dest.chmod(0o770)
    return inventory(target)


def rehearse(source):
    with tempfile.TemporaryDirectory(dir=source.parent) as name:
        tmp=Path(name).resolve()
        guild=export(source,tmp/"snapshot")
        counts=stage(tmp/"snapshot",tmp/"restore",guild)
        print("verified tables",len(counts),"panels",counts["permanent_panels"])
        return counts


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("command",choices=["rehearse","freeze","stage"])
    parser.add_argument("source",type=Path)
    parser.add_argument("--dest",type=Path)
    parser.add_argument("--guild",type=int)
    args=parser.parse_args()
    source=args.source.resolve(strict=True)
    if args.command=="rehearse":
        rehearse(source)
    else:
        check(args.dest and not args.dest.is_symlink(),"missing-dest")
        dest=args.dest.absolute()
        check(dest.parent.resolve()==dest.parent,"unsafe-parent")
        if args.command=="freeze":
            export(source,dest,True)
        else:
            check(args.guild,"guild")
            stage(source,dest,args.guild,True)
