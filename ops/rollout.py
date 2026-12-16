"""Local socket activated approval worker. Never accepts command lines."""
import base64, hashlib, json, os, re, socket, struct, subprocess, sys
import tempfile, threading, time, uuid
from pathlib import Path
if __name__=="__main__":
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from ops import release, update
from ops.common import Layout, Fault, check, lock, read, save, version
from ops.entry import manager_lock
from ops.backup import DB, database, restore_test, snapshot
from ops.policy import preferences

MAX=70*1024**2
NS="hibiki-content-v1"

def sha(data):
    return hashlib.sha256(data).hexdigest()

def authorize(l,req,state):
    check(set(req)=={"op","body","signature","files"} and req["op"]=="rollout","request")
    b=req["body"]
    check(set(b)=={"approval","guild","revision","digest","target","source","kind","seq","stamp","hash"}
          and b["approval"]=="hibiki-rollout-v1" and b["guild"]==state["guild"]
          and type(b["seq"]) is int and b["seq"]==state["seq"]+1
          and type(b["stamp"]) is int and abs(time.time()-b["stamp"])<120
          and type(b["revision"]) is int and b["revision"]>0
          and re.fullmatch("[0-9a-f]{64}",b["digest"]),"stale")
    check(b["kind"] in ("backup","upgrade","restart") and len(req["signature"])<=4096,"request")
    raw=json.dumps(b,ensure_ascii=False,allow_nan=False,separators=(",",":")).encode()
    with tempfile.TemporaryDirectory() as tmp:
        sig=Path(tmp)/"approval"
        sig.write_bytes(req["signature"].encode("ascii"))
        result=subprocess.run(["/usr/bin/ssh-keygen","-Y","verify","-f",str(l.etc/"content_signers"),
            "-I","publisher","-n",NS,"-s",str(sig)],input=(NS+":"+sha(raw)).encode(),capture_output=True,timeout=10)
        check(result.returncode==0,"approval")
    check(l.target(l.current).name==b["source"],"source")
    if b["kind"]!="upgrade":
        check(req["files"]==[] and (b["hash"]=="" if b["kind"]=="backup" else re.fullmatch("[0-9a-f]{64}",b["hash"])) and b["target"]==b["source"],"request")
        return None
    check(version(b["target"])>version(b["source"]) and len(req["files"])==3,"version")
    m,s,a=[base64.b64decode(x,validate=True) for x in req["files"]]
    meta=release.verify(m,s,l.key,b["target"])
    release.validate(a,meta)
    check(sha(m)==b["hash"],"manifest")
    return meta,a

def fingerprint(path):
    with database(path) as c:
        result={}
        for name,sql in c.execute("SELECT name,sql FROM sqlite_schema WHERE type='table' ORDER BY name"):
            check(re.fullmatch(r"\w+",name),"schema")
            h=hashlib.sha256(sql.encode())
            for row in c.execute('SELECT * FROM "'+name+'" NOT INDEXED'):
                h.update(repr(row).encode()+b"\n")
            result[name]=h.digest()
        result[".triggers"]=list(c.execute("SELECT name,sql FROM sqlite_schema WHERE type='trigger' ORDER BY name"))
        return result

def guard(l,b):
    cfg=preferences(l)
    check(not any(cfg[k] for k in ("auto","when","approved")),"automatic")
    store=l.target(l.live)
    check(l.target(l.current).name==b["source"],"source")
    marker=read(store/"maintenance21/state.json",{})
    check(marker.get("stage")=="running" and marker.get("guild")==b["guild"],"maintenance")
    with database(store/DB) as c:
        row=c.execute("SELECT revision,digest FROM content_history WHERE guild=? ORDER BY revision DESC LIMIT 1",(b["guild"],)).fetchone()
        check(row==(b["revision"],b["digest"]),"content")
    pending=store/"publication/pending.json"
    check(pending.exists()==(b["kind"]=="restart"),"pending")
    if pending.exists():
        check(pending.resolve()==pending and pending.stat().st_size<=MAX and sha(pending.read_bytes())==b["pending_hash"],"pending")
    return store

class Worker:
    def __init__(self,l):
        self.l=l
        self.file=l.control/"rollout.json"
        with database(l.target(l.live)/DB) as c:
            guilds=c.execute("SELECT guild_id FROM guild_settings").fetchall()
        check(len(guilds)==1,"guild")
        g=str(guilds[0][0])
        self.state=read(self.file,dict(guild=g,seq=0,stage="idle",busy=False))
        check(g==self.state["guild"],"guild")
        if self.state["busy"]:
            self.put(stage="interrupted",busy=False,error="journal" if l.journal.exists() else "check-live")
    def put(self,**kw):
        data=dict(self.state,**kw,updated=int(time.time()))
        save(self.file,data)
        self.state=data
    def handle(self,r):
        if r=={"op":"rollout_status"}:return self.state
        check(not self.state["busy"] and not self.l.journal.exists(),"busy")
        files=authorize(self.l,r,self.state)
        b=dict(r["body"])
        if b["kind"]=="restart":
            b["pending_hash"]=b["hash"]
        guard(self.l,b)
        self.put(**b,stage="accepted",busy=True,error="",backup="")
        try:threading.Thread(target=self.work,args=(b,files)).start()
        except Exception:
            self.put(stage="failed",busy=False,error="worker")
            raise
        return self.state
    def work(self,b,files):
        l=self.l
        def observe(stage,folder=None,dest=None):
            self.put(stage=stage)
            if dest:
                guard(l,b)
                check(fingerprint(folder/DB)==fingerprint(dest/DB),"data")
            elif folder:
                check(restore_test(folder)==b["source"],"restore")
                self.put(backup=folder.name)
        try:
            with manager_lock(l,"update"),lock(l.control/"operation.lock"):
                check(not l.journal.exists(),"busy")
                store=guard(l,b)
                now=int(time.time())
                self.put(stage="backup")
                if files:
                    update.apply(l,*files,now,observe=observe)
                elif b["kind"]=="backup":
                    observe("restore",snapshot(l,"manual",now))
                else:
                    txn=dict(old=b["source"],new=b["source"],store=store.name,guild=b["guild"])
                    try:
                        self.put(stage="stop")
                        update.handshake(l,txn,"stop")
                        guard(l,b)
                        observe("restore",snapshot(l,"final",int(time.time())))
                        update.finish(l)
                    except Exception:
                        if l.journal.exists():update.recover(l)
                        raise
                self.put(stage="done",busy=False)
        except Exception as e:
            self.put(stage="failed",busy=False,error=str(e)[:64] if isinstance(e,Fault) else type(e).__name__)

def serve():
    import pwd
    check(os.geteuid()==pwd.getpwnam("discordupdate").pw_uid!=0 and os.environ.get("LISTEN_PID")==str(os.getpid()) and os.environ.get("LISTEN_FDS")=="1","identity")
    uid=pwd.getpwnam("hibiki-link").pw_uid
    worker=Worker(Layout())
    listener=socket.socket(fileno=3)
    while True:
        with listener.accept()[0] as s:
            s.settimeout(30)
            try:
                check(struct.unpack("3i",s.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12))[1]==uid,"peer")
                with s.makefile("rb") as stream:
                    n=int.from_bytes(stream.read(4),"big")
                    check(0<n<=MAX,"size")
                    data=stream.read(n)
                    check(len(data)==n,"size")
                    answer=dict(ok=worker.handle(json.loads(data)))
            except Exception as e:
                answer=dict(error=str(e) if isinstance(e,Fault) else "request")
            try:s.sendall(json.dumps(answer).encode())
            except OSError:pass

if __name__=="__main__":serve()
