"""Offline cross-package rehearsal. No network or real credentials."""
import os,sys,asyncio,hashlib,subprocess,time,tempfile,json,copy
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile
from contextlib import closing
import sqlite3

root=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(root/'desktop'))
from bot.maintenance import Control,OfflineBridge
from bot.db import Database
from bot.publisher import Publisher
from bot.profile.store import Profiles
from bot.content import BASE
from bot.exchange import NS,parse,raw
from bot.manager import activate
from manager import Manager, Workspace, QApplication, theme
from operations import command,transfer
from secure_copy import restore
import connection
from ops.renewal_core import state
from bot.shop import model


def run(folder):
    app=QApplication([])
    theme(app)
    key=folder/'temporary'
    subprocess.run(['ssh-keygen','-q','-t','ed25519','-N','','-f',str(key)],check=True,capture_output=True)
    pub=" ".join(key.with_suffix('.pub').read_text().split()[:2])
    allowed=folder/'allowed'
    allowed.write_text('publisher namespaces="'+NS+'" '+pub+'\n')
    p=dict(host="test.invalid",port=22,guild="12",host_key=pub,approval_key=pub,access_key=pub)
    db=Database(folder/'bot.sqlite3')
    asyncio.run(db.initialize(12))
    publisher=Publisher(db,12,allowed)
    publisher.boot()
    asyncio.run(Profiles(db,12).initialize())
    d=copy.deepcopy(BASE)
    d["revision"]=2
    d["items"][0]["price"]=1420
    db._transaction(activate,'12',d)
    ctrl=Control(db,12,allowed)
    publisher.operations=ctrl
    ctrl.ready=lambda:True
    handler=publisher.handle
    def local(tool,args,data):
        if tool=="ssh-keygen":
            assert args[1]=="sign" and args[-1]==NS
            return subprocess.run(['ssh-keygen','-Y','sign','-f',str(key),'-n',NS],
                                  input=data,capture_output=True,check=True).stdout
        assert tool=="ssh" and args[-1]==NS
        return raw({"ok":handler(parse(data))})
    def status():return connection.call(p,{"op":"operations"})
    def action(a):return connection.call(p,command(status(),a))
    def wait(expected):
        for i in range(200):
            s=status()
            if s['stage']==expected:return s
            time.sleep(.05)
        raise AssertionError(s["stage"])
    with patch.object(connection,"execute",local):
        assert status()["revision"]==2
        action("pause")
        assert ctrl.db.paused
        assert not any(status()["queues"].values())
        ctrl.save("paused")
        ctrl=Control(db,12,allowed)
        ctrl.offline=True
        handler=OfflineBridge(ctrl).handle
        action("prepare")
        preview=wait("preview")
        assert len(preview['tables'])==93
        path=folder/'local.hbk'
        password=os.urandom(24).hex()
        saved=transfer(p,preview,path,password,lambda n:None)
        assert saved["stage"]=="saved"
        backup=folder/'test.zip'
        assert restore(path,password,backup)==saved["archive"]
        with ZipFile(backup) as z:
            assert z.testzip() is None
            z.extract("before.db",folder)
        with closing(sqlite3.connect(folder/"before.db")) as c:
            assert state(c)==ctrl.read(state)
        ctrl=Control(db,12,allowed)
        ctrl.offline=True
        handler=OfflineBridge(ctrl).handle
        assert status()["receipt"]==hashlib.sha256(path.read_bytes()).hexdigest()
        w=Manager(Workspace(folder/'manager'))
        w.go(7)
        w.ops.timer.stop()
        w.ops.conn=p
        w.ops.display(status())
        w.show()
        app.processEvents()
        assert w.ops.rows.rowCount()==93 and w.ops.actions['commit'].isEnabled()
        if len(sys.argv)>1:
            w.grab().save(str(Path(sys.argv[1])/'operations-preview.png'))
        w.close()
        action("commit")
        wait("completed")
        assert status()["used"] and status()["revision"]==2
        action("resume")
        assert not Control(db,12,allowed).paused
        print("PASS r2 / synthetic offline switch / signed requests / 93 rows in Qt / encrypted transfer / decrypted DB vs all table digests / reconnect / commit / resume")
        print("Transport mocked. Disposable key, real OpenSSH signatures. No Discord or VPS.")
    model.ASSETS=model.BUNDLED

if __name__=="__main__":
    with tempfile.TemporaryDirectory() as td:run(Path(td).resolve())
