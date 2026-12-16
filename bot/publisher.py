"""Restricted content RPC. Loaded only by an explicitly configured Bot."""
import asyncio, json, os, socket, struct, subprocess, tempfile, time
from pathlib import Path
from . import VERSION
from .content import DATA, UI, encode
from .exchange import (LIMIT, NS, atomic, fingerprint, images, install, parse, raw,
                       require, restart, sha, signing_bytes, changed)

def latest(c,g,revision=None):
    sql="SELECT digest,payload FROM content_history WHERE guild=?"
    row=c.execute(sql+" ORDER BY revision DESC LIMIT 1",(g,)).fetchone() if revision is None else c.execute(
        sql+" AND revision=?",(g,revision)).fetchone()
    if not row:return None
    d=json.loads(row[1])
    require(fingerprint(d)==row[0],"履歴破損")
    return d

def verify(body,sig,allowed):
    require(isinstance(sig,str) and len(sig)<2048,"署名形式")
    with tempfile.TemporaryDirectory() as temp:
        f=Path(temp)/'approval.sig'
        f.write_bytes(sig.encode("ascii"))
        result=subprocess.run(["ssh-keygen","-Y","verify","-f",str(allowed),"-I","publisher",
                               "-n",NS,"-s",str(f)],input=signing_bytes(body),capture_output=True,timeout=10)
        require(result.returncode==0,"コンテンツ署名を確認できません")

class Publisher:
    def __init__(self,db,guild,allowed):
        self.db,self.g,self.allowed=db,str(guild),allowed
        self.root=db.path.parent/'publication'
        self.assets=self.root/'assets'
        self.assets.mkdir(parents=True,exist_ok=True)
        self.pending=self.root/'pending.json'
        self.lock=asyncio.Lock()
        self.ready=lambda:False
        for f in (Path(__file__).parent/'shop'/'assets').glob("*.png"):
            atomic(self.assets/f.name,f.read_bytes())

    def verify_request(self,request):
        require(set(request)=={"op","body","signature"} and request["op"]=="publish","操作不許可")
        b=request["body"]
        require(set(b)=={"protocol","guild","base","revision","approval","definition","assets"} and
                b["protocol"]==NS and b["approval"]=="publish" and b["guild"]==self.g,"公開先不一致")
        require(len(raw(request))<=LIMIT and len(encode(b["definition"]))<=2_000_000,"容量超過")
        verify(b,request["signature"],self.allowed)
        return b

    def boot(self):
        # Called before importing modules that bind constants at import time.
        prev=self.db._transaction(latest,self.g)
        if self.pending.exists() and os.getenv("HIBIKI_LINK_UID"):
            try:
                request=parse(self.pending.read_bytes())
                b=self.verify_request(request)
                data=b["definition"]
                require(prev and fingerprint(prev) in {b["base"],fingerprint(data)},"予約競合")
                install(data,b["assets"],self.assets)
                self.bind(data)
                self.db._transaction(self.publish,request,True)
                self.pending.unlink(missing_ok=True)
            except Exception:
                self.pending.replace(self.root/'rejected.json')
                raise
        else:
            if prev and prev["revision"]>=DATA["revision"]:
                if prev["revision"]==DATA["revision"]:require(prev==DATA,"同一版の競合")
                self.bind(prev)
            else:self.bind(DATA)
            from .manager import activate
            self.db._transaction(activate,self.g,DATA)

    def bind(self,data):
        if DATA is not data:
            DATA.clear();DATA.update(data)
            UI.clear();UI.update(data["ui"])
        from .growth.model import bind_growth
        bind_growth(DATA["growth"])
        from .shop import model
        model.ASSETS=self.assets
        install(DATA,images(DATA,self.assets),self.assets)

    def publish(self,c,request,boot=False):
        from .manager import activate,validate
        b=request["body"]
        d=b["definition"]
        old=latest(c,self.g)
        if old==d and fingerprint(old)==fingerprint(d):
            return {"state":"already","revision":d["revision"]}
        require(b["base"]==fingerprint(old) and b["revision"]==old["revision"]
                and d["revision"]==old["revision"]+1,"競合。採用版を再取得してください")
        require(changed(old,d),"変更なし")
        if not boot and self.pending.exists():
            require(parse(self.pending.read_bytes())["body"]==b,"別の更新が再起動待ちです")
            return {"state":"pending","revision":d["revision"]}
        install(d,b["assets"],self.assets)
        validate(d,old)
        require(len(raw(d))<=2_000_000,"定義サイズ超過")
        backup=self.root/('before-'+str(old['revision'])+'-'+b["base"]+'.json')
        atomic(backup,raw(old))
        require(fingerprint(parse(backup.read_bytes()))==b["base"],"バックアップ検証失敗")
        cold=restart(old,d) and not boot
        if cold:c.execute("SAVEPOINT preview")
        activate(c,self.g,d)
        require(latest(c,self.g)==d,"反映検証失敗")
        if cold:
            c.execute("ROLLBACK TO preview")
            c.execute("RELEASE preview")
            atomic(self.pending,raw(request))
            return {"state":"pending","revision":d["revision"]}
        return {"state":"applied","revision":d["revision"]}

    def handle(self,request):
        if hasattr(self,"operations"):
            if request.get("op") in ("operations","maintenance"):
                return self.operations.handle(request)
            require(not self.operations.paused,"メンテナンス中です")
        if request.get("op")=="publish":
            self.verify_request(request)
            return self.db._transaction(self.publish,request)
        require(request=={"op":"status"} or (set(request)=={"op","revision"} and request["op"]=="read"
                and type(request["revision"]) is int and 0<=request["revision"]<=10**9),"操作不許可")
        def read(c):
            data=latest(c,self.g,request.get("revision") or None)
            require(data,"履歴がありません")
            history=c.execute("SELECT revision,digest,applied_at FROM content_history WHERE guild=? ORDER BY revision DESC LIMIT 100",(self.g,)).fetchall()
            return data,history
        d,h=self.db._transaction(read)
        info=dict(guild=self.g,version=VERSION,online=self.ready(),revision=d["revision"],digest=fingerprint(d),
                  pending=self.pending.exists(),history=h,rejected=(self.root/'rejected.json').exists())
        if info["pending"]:
            pending=self.pending.read_bytes()
            info.update(pending_hash=sha(pending),pending_digest=fingerprint(parse(pending)["body"]["definition"]))
        if request["op"]=="read":info.update(definition=d,assets=images(d,self.assets))
        return info

    async def listen(self,uid,path):
        async def reply(reader,writer):
            try:
                peer=writer.get_extra_info("socket").getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12)
                require(struct.unpack("3i",peer)[1]==uid,"UID")
                async with asyncio.timeout(45):
                    async with self.lock:
                        n=int.from_bytes(await reader.readexactly(4),'big')
                        require(0<n<=LIMIT,"size")
                        req=parse(await reader.readexactly(n))
                async with self.lock:
                    response=raw({"ok":await asyncio.to_thread(self.handle,req)})
            except Exception as e:
                reason=str(e) if type(e) is ValueError and len(str(e))<96 else "要求を拒否しました"
                response=raw({"error":reason})
            try:
                if len(response)<=LIMIT:
                    writer.write(response)
                    await asyncio.wait_for(writer.drain(),40)
            finally:writer.close()
        if path.is_socket():path.unlink()
        self.server=await asyncio.start_unix_server(reply,path=str(path))
        path.chmod(0o660)



