"""Pinned Windows OpenSSH transport. Public data only, both keys via agent."""
import os, re, tempfile, subprocess, base64
from pathlib import Path
from copy import deepcopy
from bot.exchange import (NS,LIMIT,raw,parse,require,signing_bytes,install,fingerprint,changed)

def profile(path):
    data=Path(path).read_bytes()
    require(len(data)<4096,"設定サイズ超過")
    p=parse(data)
    require(set(p)=={"host","port","guild","host_key","access_key","approval_key"},"接続設定が不正です")
    require(re.fullmatch("[a-zA-Z0-9][a-zA-Z0-9.-]{0,252}",p["host"]) and
            type(p["port"]) is int and 1<=p["port"]<=65535 and re.fullmatch("[1-9][0-9]{0,19}",p["guild"]),"宛先エラー")
    for k in ("host_key","access_key","approval_key"):
        require(re.fullmatch(r"ssh-ed25519 [A-Za-z0-9+/]{68}",p[k]) and
                base64.b64decode(p[k][12:],validate=True).startswith(b"\0\0\0\x0bssh-ed25519\0\0\0\x20"),"公開鍵の形式を確認してください")
    require(len(set(p[k] for k in ("host_key","access_key","approval_key")))==3,"鍵を用途別に分離してください")
    return p

def execute(tool,args,stdin):
    path=Path(os.environ["SystemRoot"])/'System32'/'OpenSSH'/(tool+'.exe')
    if tool in ("ssh","ssh-keygen"):
        role,flag=("接続","-i") if tool=="ssh" else ("承認","-f")
        key=Path(args[args.index(flag)+1]).read_text(encoding="ascii").strip()
        keys=execute("ssh-add",["-L"],b"").decode("utf8","replace").splitlines()
        require(any(" ".join(x.split()[:2])==key for x in keys),role+"鍵が未登録です。PowerShell の ssh-add で鍵を登録し、求められた場合だけ入力してください。")
    try:
        proc=subprocess.run([str(path),*args],input=stdin,capture_output=True,timeout=65,creationflags=subprocess.CREATE_NO_WINDOW)
    except (OSError,subprocess.TimeoutExpired):
        raise ValueError("接続または署名に失敗しました。公開履歴を再取得してください。")
    if tool=="ssh-add" and proc.returncode:
        raise ValueError("SSH エージェントと登録鍵を確認してください。PowerShell で ssh-add を使用します。")
    require(proc.returncode==0,"SSH接続・ホスト鍵・エージェントを確認してください。" if tool=="ssh" else "承認用の鍵をSSHエージェントで確認してください。")
    return proc.stdout

def call(p,request):
    with tempfile.TemporaryDirectory() as td:
        folder=Path(td)
        known=folder/'known_hosts'
        known.write_text("hibiki-pinned "+p["host_key"]+"\n",encoding="ascii")
        access=folder/'access.pub'
        access.write_text(p["access_key"]+"\n",encoding="ascii")
        if request["op"] in ("publish","maintenance","rollout"):
            key=folder/'approval.pub'
            key.write_text(p["approval_key"]+"\n",encoding="ascii")
            signature=execute("ssh-keygen",["-Y","sign","-f",str(key),"-n",NS],signing_bytes(request["body"]))
            request=dict(request,signature=signature.decode("ascii"))
        payload=raw(request)
        require(len(payload)<=LIMIT,"更新サイズ超過")
        args=["-F","none","-T","-a","-x","-p",str(p["port"]),"-i",str(access)]
        for option in ["HostKeyAlias=hibiki-pinned","StrictHostKeyChecking=yes","GlobalKnownHostsFile=none",
                       'UserKnownHostsFile="'+known.as_posix()+'"',"HostKeyAlgorithms=ssh-ed25519",
                       "BatchMode=yes","ClearAllForwardings=yes","IdentitiesOnly=yes","ConnectTimeout=10",
                       "UpdateHostKeys=no","PreferredAuthentications=publickey"]:
            args+=["-o",option]
        result=parse(execute("ssh",args+["hibiki-link@"+p["host"],NS],payload))
        if "error" in result:
            raise ValueError("VPS 接続済み　Bot 応答なし" if result["error"]=="BOT_UNAVAILABLE" else result["error"])
        info=result["ok"]
        if request["op"]!="publish":
            require(info["guild"]==p["guild"],"サーバーID不一致")
            if "definition" in info:require(fingerprint(info["definition"])==info["digest"],"定義破損")
        return info

def adopt(ws,info):
    d=info["definition"]
    install(d,info["assets"],ws.assets)
    ws.check_base(d)
    old=ws.base,ws.base_hash,ws.data
    try:
        ws.start(d)
        ws.save()
    except Exception:
        ws.base,ws.base_hash,ws.data=old
        raise

def recover(ws,info,section,code=None):
    past=info["definition"]
    require(past["revision"]<ws.base["revision"],"過去の版を選択してください")
    d=deepcopy(ws.data)
    if section=="items":
        current=next(x for x in d["items"] if x["code"]==code)
        original=next((x for x in past["items"] if x["code"]==code),None)
        require(original,"この版には存在しません。販売停止を使用してください。")
        current.update(original)
        d["events"].pop(code,None)
        if code in past["events"]:d["events"][code]=past["events"][code]
    else:
        d[section]=deepcopy(past[section])
        if section=="growth":d[section]["curves"].update(ws.base["growth"]["curves"])
    install(past,info["assets"],ws.assets)
    ws.replace(d)

