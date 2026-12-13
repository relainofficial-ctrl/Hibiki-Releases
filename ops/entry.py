"""Installed at a fixed, root-owned location. Invoke with Python -I."""
import os
from contextlib import contextmanager
import sys
import time
from pathlib import Path

if __name__=="__main__":
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]))

from ops.common import Layout,Fault,check,lock,read,space
from ops.backup import snapshot,prune,restore_test
from ops.update import build,migrate,record,tick,recover,smoke
from ops.release import META,SIG,ARCHIVE,verify,unpack
from ops.supervisor import supervise


def bootstrap(l,bundle,tag,guild):
    check(guild.isdecimal() and 0<int(guild)<2**64,"guild")
    meta=verify((bundle/META).read_bytes(),(bundle/SIG).read_bytes(),l.key,tag)
    check(not l.journal.exists(),"maintenance")
    if l.current.is_symlink():
        check(l.target(l.current).name==tag and l.target(l.live).is_dir(),"already-installed")
        return
    check(not l.live.is_symlink(),"partial-install")
    space(l.app,800*1024**2)
    app=l.releases/tag
    if app.exists():
        check(app.is_dir() and app.resolve()==app and not (l.stores/"initial").exists(),"partial-install")
        import uuid
        app.rename(l.releases/("incomplete-"+uuid.uuid4().hex))
    unpack((bundle/ARCHIVE).read_bytes(),meta,app)
    build(app)
    dest=l.stores/"initial"
    dest.mkdir(mode=0o770)
    migrate(app,dest,guild)
    smoke(l,app,dest,guild)
    l.point(l.live,dest)
    l.point(l.current,app)
    record(l,"installed",tag,current=tag)


@contextmanager
def manager_lock(l,op):
    deadline=time.monotonic()+(2100 if op=="backup" else 0)
    while True:
        guard=lock(l.control/"manager.lock")
        try:
            guard.__enter__()
            break
        except Fault:
            if time.monotonic()>=deadline:
                raise
            time.sleep(10)
    try:
        yield
    finally:
        guard.__exit__(None,None,None)


def main(argv):
    check(sys.version_info[:2]==(3,12) and os.geteuid()!=0,"runtime")
    op=argv[1]
    l=Layout()
    now=int(time.time())
    if op=="supervise":
        return supervise(l)
    with manager_lock(l,op):
        try:
            if op=="bootstrap":
                bootstrap(l,Path(argv[2]),argv[3],argv[4])
            elif op=="update":
                tick(l,now)
            elif op=="recover":
                with lock(l.control/"operation.lock"):
                    recover(l)
            elif op in ("backup","manual"):
                with lock(l.control/"operation.lock"):
                    check(not l.journal.exists(),"maintenance")
                    folder=snapshot(l,"regular" if op=="backup" else "manual",now)
                    restore_test(folder)
                    prune(l)
                    record(l,"backup",folder.name,backup=now,backup_error="")
            elif op=="restore-test":
                folder=Path(argv[2]).resolve()
                check(folder.parent==l.backups,"backup-path")
                print(restore_test(folder))
            else:
                raise Fault("operation")
        except Exception as exc:
            code=str(exc) if isinstance(exc,Fault) else type(exc).__name__
            field="backup_error" if op in ("backup","manual","restore-test") else "failure"
            record(l,op+"-error",code,**{field:code})
            raise
    return 0


if __name__=="__main__":
    try:
        sys.exit(main(sys.argv))
    except Exception as exc:
        print("Operation failed",str(exc) if isinstance(exc,Fault) else type(exc).__name__,file=sys.stderr)
        sys.exit(1)
