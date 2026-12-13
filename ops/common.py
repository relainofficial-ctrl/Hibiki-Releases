import json
import os
import re
import shutil
import tempfile
from contextlib import contextmanager
from datetime import datetime, timezone, timedelta
from pathlib import Path

JST=timezone(timedelta(hours=9))
RESERVE=512*1024**2


class Fault(Exception):
    pass


def check(condition,reason):
    if not condition:
        raise Fault(reason)


def version(tag):
    m=re.fullmatch(r"v(0|[1-9][0-9]{0,7})\.(0|[1-9][0-9]{0,7})\.(0|[1-9][0-9]{0,7})(?:-(alpha|beta)\.([1-9][0-9]{0,7}))?",tag)
    check(m,"version")
    return (*map(int,m.groups()[:3]),{"alpha":0,"beta":1,None:2}[m[4]],int(m[5] or 0))


def space(path,needed=0):
    check(shutil.disk_usage(path).free>=RESERVE+needed,"disk-low")


def syncdir(path):
    if os.name=="posix":
        fd=os.open(path,os.O_RDONLY|os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def atomic(path,raw,mode=0o640):
    fd,name=tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd,"wb") as f:
            f.write(raw)
            f.flush()
            if os.name=="posix":
                os.fchmod(fd,mode)
            os.fsync(fd)
        os.replace(name,path)
        syncdir(path.parent)
    finally:
        Path(name).unlink(missing_ok=True)


def save(path,obj):
    atomic(path,json.dumps(obj,ensure_ascii=False,sort_keys=True).encode())


def read(path,default=None):
    try:
        check(path.is_file() and not path.is_symlink() and path.stat().st_size<=65536 or
              (not path.exists() and not path.is_symlink()),"unsafe-file")
        with path.open("rb") as f:
            raw=f.read(65537)
        check(len(raw)<=65536,"size")
        return json.loads(raw)
    except FileNotFoundError:
        return default


@contextmanager
def lock(path):
    with path.open("a+b") as f:
        try:
            if os.name=="nt":
                import msvcrt
                f.seek(0)
                msvcrt.locking(f.fileno(),msvcrt.LK_NBLCK,1)
            else:
                import fcntl
                fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except OSError as exc:
            raise Fault("busy") from exc
        yield


class Layout:
    def __init__(self,root=Path("/")):
        self.app=root/"opt/discord-bot"
        self.releases=self.app/"releases"
        self.current=self.app/"current"
        self.state=root/"var/lib/discord-bot"
        self.live=self.state/"live"
        self.stores=self.state/"stores"
        self.backups=self.state/"backups"
        self.control=self.state/"control"
        self.inbox=self.state/"inbox"
        self.journal=self.control/"transaction.json"
        self.status=self.control/"status.json"
        self.settings=self.inbox/"settings.json"
        self.etc=root/"etc/discord-bot"
        self.key=self.etc/"release.pub"
        self.repo=self.etc/"repository"

    def target(self,link):
        parent=self.releases if link==self.current else self.stores
        dest=link.resolve(strict=True)
        check(link.is_symlink() and dest.parent==parent and dest.is_dir(),"pointer")
        return dest

    def point(self,link,dest):
        parent=self.releases if link==self.current else self.stores
        check(dest.is_dir() and dest.resolve()==dest and dest.parent==parent,"unsafe-path")
        tmp=link.with_suffix(".next")
        tmp.unlink(missing_ok=True)
        tmp.symlink_to(dest,target_is_directory=True)
        os.replace(tmp,link)
        syncdir(link.parent)
