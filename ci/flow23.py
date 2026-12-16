"""Synthetic Beta.15 DB, actual approval, release, two backups and offline migration."""
import os, sys, tempfile, shutil, sqlite3, time, subprocess, json
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path("desktop").resolve()))
from bot.exchange import signing_bytes, NS
from ops.rollout import Worker,Layout,save,guard,Fault,DB,database,fingerprint
from packages import package
from home23 import request
from ops import update
class Fixture(Layout):
    def point(self,link,dest):link.write_text(str(dest))
    def target(self,link):return Path(link.read_text())

old=Path(sys.argv[1]).resolve()
dist=Path(sys.argv[2]).resolve()
python=Path(sys.argv[3]).resolve()
with tempfile.TemporaryDirectory() as tmp:
    root=Path(tmp).resolve()
    l=Fixture(root)
    store=l.stores/"initial"
    for p in [l.etc,l.inbox,l.control,l.releases,l.backups,store]:p.mkdir(parents=True)
    import ast
    script=ast.literal_eval(next(n.value for n in ast.parse(Path("ci/verify23.py").read_text(encoding="utf8")).body if isinstance(n,ast.Assign)))
    subprocess.run([python,"-B","-c",script,store,Path("desktop").resolve()],cwd=old,check=True,env=dict(os.environ,PYTHONPATH=str(old)))
    tag=(old/"VERSION").read_text().strip()
    app=l.releases/tag
    shutil.copytree(old/"bot/shop/assets",app/"bot/shop/assets")
    (app/"VERSION").write_text(tag)
    l.point(l.current,app);l.point(l.live,store)
    shutil.copyfile(sys.argv[4],l.key)
    with database(store/DB) as c:current=c.execute("select digest from content_history where revision=3").fetchone()[0]
    before=fingerprint(store/DB)
    worker=Worker(l)
    info=dict(guild="12",version=tag,digest=current,revision=3,pending=False,online=True)
    req=request(info,worker.state,"upgrade",package(dist,tag))
    key=root/"ephemeral"
    subprocess.run(["ssh-keygen","-q","-t","ed25519","-N","","-f",key],capture_output=True,check=True)
    (l.etc/"content_signers").write_text('publisher namespaces="'+NS+'" '+' '.join(key.with_suffix('.pub').read_text().split()[:2])+'\n')
    req["signature"]=subprocess.run(["ssh-keygen","-Y","sign","-f",key,"-n",NS],input=signing_bytes(req["body"]),capture_output=True,check=True).stdout.decode()
    native=subprocess.run
    def run(cmd,*a,**kw):
        if cmd[0]=="/usr/bin/ssh-keygen":cmd=["ssh-keygen"]+cmd[1:]
        if os.name=="nt" and "env" in kw:
            kw["env"].update(SystemRoot=os.environ["SystemRoot"],PATH=os.environ["SystemRoot"]+"\\System32",PYTHONUTF8="1")
            kw["stderr"]=None
        return native(cmd,*a,**kw)
    def handshake(l,t,p):
        print("mock supervisor",p)
        save(l.journal,t)
    with patch("subprocess.run",run),patch.object(update,"prepare"),patch.object(update,"handshake",handshake),patch.object(update,"python",return_value=python):
        try:worker.handle(dict(req,body=dict(req["body"],hash="0"*64)))
        except Fault as e:assert str(e)=="approval"
        else:raise AssertionError
        worker.handle(req)
        for i in range(1800):
            if not worker.state["busy"]:break
            time.sleep(.1)
        assert worker.state["stage"]=="done",worker.state
    assert len(list(l.backups.iterdir()))==2 and not l.journal.exists()
    assert before==fingerprint(l.target(l.live)/DB)
    assert Worker(l).state["stage"]=="done"
    print("PASS actual ZIP, SSH approval and tamper rejection, backup x2 + restore, DB migration, offline smoke, worker reload. Mock pointers, supervisor and dependency setup.")
