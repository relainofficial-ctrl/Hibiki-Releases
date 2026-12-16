"""Loopback client for the CI-only daemon."""
import sys,subprocess,json
from pathlib import Path
from bot.exchange import NS,raw,proposal,signing_bytes
d=Path(sys.argv[1])
def send(obj,cmd=NS,key="access",known="known"):
    result=subprocess.run(["ssh","-T","-F","none","-a","-oHostKeyAlias=hibiki-pinned","-oStrictHostKeyChecking=yes",
        "-oUserKnownHostsFile="+str(d/known),"-oIdentitiesOnly=yes","-oBatchMode=yes","-i",str(d/(key+".pub")),
        "-p","23492","hibiki-link@127.0.0.1",cmd],input=raw(obj),capture_output=True,timeout=25)
    if cmd!=NS or key!="access" or known!="known":
        assert result.returncode!=0 and not result.stdout
        return
    assert result.returncode==0,result.stderr[:200]
    return json.loads(result.stdout)

if sys.argv[-1] in ("rollout","check-rollout"):
    import time,hashlib,base64
    from bot.content import encode
    def status():
        return send(dict(op="rollout_status"))["ok"]
    if sys.argv[-1]=="check-rollout":
        assert status()["stage"]=="done" and status()["seq"]==1
        print("PASS durable state after systemd restart")
        sys.exit()
    s=status()
    assert s["seq"]==0
    m,sig,a=[(d/"pack"/k).read_bytes() for k in ("manifest.json","manifest.sig","discord-bot.zip")]
    import sqlite3
    with sqlite3.connect(d/"store/bot.sqlite3") as c:
        digest=c.execute("select digest from content_history where revision=3").fetchone()[0]
    body=dict(approval="hibiki-rollout-v1",guild="12",revision=3,digest=digest,source="v0.1.0-beta.15",
              target="v0.1.0-beta.17",kind="upgrade",seq=1,stamp=int(time.time()),hash=hashlib.sha256(m).hexdigest())
    signed=subprocess.run(["ssh-keygen","-Y","sign","-f",str(d/"approve.pub"),"-n",NS],input=signing_bytes(body),capture_output=True,check=True).stdout.decode()
    req=dict(op="rollout",body=body,signature=signed,files=[base64.b64encode(x).decode() for x in (m,sig,a)])
    assert "error" in send(dict(req,body=dict(body,kind="other")))
    assert "error" in send(dict(req,files=[req["files"][0],req["files"][1],"eA=="]))
    answer=send(req)
    assert "ok" in answer,answer.get("error")
    before=None
    for _ in range(500):
        s=status()
        if before!=s["stage"]:print(s["stage"],flush=True);before=s["stage"]
        if not s["busy"]:break
        time.sleep(3)
    assert s["stage"]=="done" and s.get("backup"),s.get("error")
    assert "error" in send(req)
    print("PASS signed rollout on DB013 fixture with synthetic old version and mock supervisor")
    sys.exit()
query=dict(op="read",revision=0)
r=send(query)["ok"]
if len(sys.argv)>2:
    assert r["revision"]==2 and r["definition"]["items"][0]["price"]==1350
    print("PASS systemd restart and persistence")
    sys.exit()
assert r["revision"]==1
send(query,"not-a-permitted-operation")
(d/"untrusted").write_text("hibiki-pinned "+(d/"wrong.pub").read_text())
send(query,known="untrusted")
send(query,key="wrong")
send(query,key="approve")
assert "error" in send({"op":"shell"})
assert "error" in send({"op":"sql"})
a=r["definition"];b=json.loads(raw(a));b["revision"]=2;b["items"][0]["price"]=1350
body=proposal("12",a,b,d)
def sign(key):
    return subprocess.run(["ssh-keygen","-Y","sign","-f",str(d/key),"-n",NS],input=signing_bytes(body),capture_output=True,check=True).stdout.decode()
for key in ("release","access"):
    assert "error" in send(dict(op="publish",signature=sign(key),body=body))
req=dict(op="publish",signature=sign("approve.pub"),body=body)
b["items"][0]["price"]=1351
assert "error" in send(req)
b["items"][0]["price"]=1350
# Discard first acknowledgement, then retry exactly once.
first=send(req)
again=send(req)
assert again.get("ok",{}).get("state")=="already",(first,again)
assert first.get("ok",{}).get("state")=="applied",first
assert len(send(query)["ok"]["history"])==2
print("PASS OpenSSH pinned host / agent / forced command / UID / three key scopes / tamper / lost reply")

