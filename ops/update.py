import os
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path
from .backup import DB,clone,integrity,snapshot,verify
from .common import Fault,check,lock,read,save,space,syncdir,version
from .policy import eligible,preferences
from .release import unpack,validate


def record(l,event,detail="",**changes):
    data=read(l.status,{})
    data.update(changes)
    data["free"]=shutil.disk_usage(l.state).free
    if event:
        data["history"]=([[int(time.time()),event,detail]]+data.get("history",[]))[:20]
    save(l.status,data)


def python(app):
    return app/".venv/bin/python"


def execute(cmd,cwd,reason,extra=None,timeout=900):
    env={"PATH":"/usr/bin:/bin","HOME":"/nonexistent","LANG":"C.UTF-8","TZ":"Asia/Tokyo",
         "PYTHONDONTWRITEBYTECODE":"1","PIP_DISABLE_PIP_VERSION_CHECK":"1",**(extra or {})}
    result=subprocess.run(cmd,cwd=cwd,env=env,timeout=timeout,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    check(result.returncode==0,reason)


def build(app):
    execute([sys.executable,"-I","-m","venv",".venv"],app,"venv")
    execute([python(app),"-I","-m","pip","--isolated","install","--no-cache-dir","--only-binary=:all:",
             "--no-deps","-r","requirements.txt"],app,"dependencies")
    execute([python(app),"-I","-m","pip","check"],app,"dependencies")


def migrate(app,store,guild):
    execute([python(app),"-B","-m","bot","--check"],app,"migration",
            {"GUILD_ID":guild,"DISCORD_TOKEN":"offline","DATA_DIR":str(store),"LOG_DIR":str(store/"check-logs")})
    check(integrity(store/DB)==guild,"migration")
    for suffix in ("","-wal","-shm"):
        path=store/(DB+suffix)
        if path.exists():
            path.chmod(0o660)
    store.chmod(0o770)


def copy_publication(source,store):
    import re
    from .backup import checksum
    dest=store/"publication"/"assets"
    dest.mkdir(exist_ok=True,parents=True)
    dest.parent.chmod(0o770)
    dest.chmod(0o770)
    for asset in source.glob("hm_*.png"):
        check(re.fullmatch(r"hm_[a-f0-9]{24}\.png",asset.name) and asset.resolve()==asset and
              asset.is_file() and asset.stat().st_size<=2*1024**2 and
              asset.stem=="hm_"+checksum(asset)[:24],"content-asset")
        shutil.copyfile(asset,dest/asset.name)
        (dest/asset.name).chmod(0o660)


def smoke(l,app,store,guild):
    with tempfile.TemporaryDirectory(dir=l.stores) as tmp:
        scratch=Path(tmp)
        clone(store/DB,scratch/DB)
        copy_publication(store/"publication"/"assets",scratch)
        (scratch/".disposable").touch()
        execute([python(app),"-B","-m","bot","--smoke"],app,"startup",
                {"GUILD_ID":guild,"DISCORD_TOKEN":"offline","DATA_DIR":str(scratch),"LOG_DIR":str(scratch/"logs")})


def prepare(l,app,backup):
    build(app)
    with tempfile.TemporaryDirectory(dir=l.stores) as tmp:
        scratch=Path(tmp)
        guild=clone(backup/DB,scratch/DB)
        migrate(app,scratch,guild)
        execute([python(app),"-B","-m","unittest","discover","-s","tests"],app,"preflight",timeout=1200)


def handshake(l,txn,phase,timeout=150):
    txn.update(phase=phase,nonce=uuid.uuid4().hex)
    save(l.journal,txn)
    deadline=time.monotonic()+timeout
    while time.monotonic()<deadline:
        answer=read(l.inbox/"reply.json",{})
        if answer.get("nonce")==txn["nonce"]:
            check(answer.get("ok") is True,phase+"-failed")
            return
        time.sleep(1)
    raise Fault(phase+"-timeout")


def finish(l):
    l.journal.unlink()
    syncdir(l.control)


def recover(l):
    txn=read(l.journal)
    if not txn:
        return
    old=l.releases/txn["old"]
    store=l.stores/txn["store"]
    version(txn["old"])
    check(store.resolve()==store and store.parent==l.stores and old.resolve()==old,"manual-recovery")
    handshake(l,txn,"stop")
    check(integrity(store/DB)==txn["guild"] and (old/"VERSION").read_text().strip()==txn["old"],"manual-recovery")
    l.point(l.live,store)
    l.point(l.current,old)
    record(l,"rollback",txn["old"],health="rollback")
    finish(l)


def apply(l,meta,raw,now,cfg=None,observe=None):
    validate(raw,meta)
    tag=meta["version"]
    old=l.target(l.current)
    store=l.target(l.live)
    check(version(tag)>version(old.name),"downgrade")
    size=(store/DB).stat().st_size
    space(l.state,size*5+64*1024**2)
    space(l.app,800*1024**2)
    check(not l.journal.exists(),"maintenance")
    marker=store/"maintenance21/state.json"
    check(not marker.exists() or read(marker)["stage"]=="running","maintenance")
    before=snapshot(l,"before",now)
    if observe:observe("prepare",before)
    app=l.releases/tag
    if app.exists():
        check(app.is_dir() and not app.is_symlink() and app.resolve()==app,"unsafe-path")
        app.rename(l.releases/("failed-"+uuid.uuid4().hex))
    unpack(raw,meta,app)
    prepare(l,app,before)
    space(l.state,size*3)
    if cfg is not None:
        check(preferences(l)==cfg and eligible(cfg,tag,int(time.time())),"conflict")
    txn=dict(old=old.name,store=store.name,new=tag,guild=verify(before)["guild"])
    try:
        if observe:observe("stop")
        handshake(l,txn,"stop")
        check(not marker.exists() or read(marker)["stage"]=="running","maintenance")
        final=snapshot(l,"final",int(time.time()))
        if observe:observe("restore",final)
        dest=l.stores/uuid.uuid4().hex
        dest.mkdir(mode=0o770)
        dest.chmod(0o770)
        check(not (store/"publication"/"pending.json").exists(),"content-pending")
        guild=clone(final/DB,dest/DB)
        copy_publication(final/"assets",dest)
        check(txn["guild"]==guild,"wrong-db")
        migrate(app,dest,guild)
        smoke(l,app,dest,guild)
        if observe:observe("probe",final,dest)
        l.point(l.live,dest)
        l.point(l.current,app)
        handshake(l,txn,"probe")
        record(l,"verified",tag,health="probe-ok",failure="",final=final.name)
        finish(l)
    except Exception:
        if l.journal.exists():
            recover(l)
        raise
    record(l,"committed",tag,current=tag,latest=tag)


def tick(l,now):
    from .github import discover
    if l.journal.exists():
        with lock(l.control/"operation.lock"):
            recover(l)
        return
    cfg=preferences(l)
    current=l.target(l.current).name
    status=read(l.status,{})
    latest=status.get("latest",current)
    due=latest!=current and eligible(cfg,latest,now) and status.get("blocked")!=[latest,cfg["revision"]]
    if (status.get("revision")==cfg["revision"] and now-status.get("checked",0)<1800 and not due):
        return
    meta,download=discover(l,cfg["channel"],current)
    tag=meta["version"] if meta else current
    record(l,"available" if tag!=status.get("latest") and meta else "",tag,
           current=current,latest=tag,notes=meta["notes"] if meta else "",checked=now,
           revision=cfg["revision"],failure="")
    if not meta or not eligible(cfg,tag,now):
        return
    if status.get("blocked")==[tag,cfg["revision"]]:
        record(l,"",failure=status.get("failure") or "approval-required")
        return
    space(l.app,meta["size"]+800*1024**2)
    raw=download()
    with lock(l.control/"operation.lock"):
        check(l.target(l.current).name==current and preferences(l)==cfg,"conflict")
        record(l,"preparing",tag,blocked=[tag,cfg["revision"]])
        apply(l,meta,raw,now,cfg)
