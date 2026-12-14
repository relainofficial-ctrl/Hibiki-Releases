"""Non-executable exchange format shared by Windows and the Bot."""
import base64, hashlib, json, os, re, tempfile
from io import BytesIO
from pathlib import Path
from PIL import Image
from .content import encode, unique

LABELS=dict(items="アイテム",events="イベント予約",growth="育成・XP",drops="ドロップ率",missions="ミッション報酬",
            templates="ミッション条件",achievements="実績",titles="称号",ranking="ランキング",groups="順位グループ",
            season="シーズン",palette="テーマカラー",months="月別名称",ui="文言・表示")
LIMIT=70*1024**2
NS="hibiki-content-v1"

def require(ok, reason):
    if not ok: raise ValueError(reason)

def raw(x):
    return json.dumps(x,ensure_ascii=False,allow_nan=False,separators=(",",":")).encode()

def parse(data):
    require(len(data)<=LIMIT,"容量超過")
    return json.loads(data.decode("utf8"),object_pairs_hook=unique)

def sha(b):
    return hashlib.sha256(b).hexdigest()

def fingerprint(d):
    return sha(encode(d))

def changed(a,b):
    return [k for k in LABELS if a[k]!=b[k]]

def restart(a,b):
    return any(k not in {"items","events","drops","missions","growth"} or
               (k=="growth" and (a[k]["curves"]!=b[k]["curves"] or a[k]["current"]!=b[k]["current"]))
               for k in changed(a,b))

def delta(a,b):
    result={}
    def show(x):
        return x if isinstance(x,str) else raw(x).decode()
    def walk(x,y,path,rows):
        if x==y:return
        if isinstance(x,dict) and isinstance(y,dict):
            for k in dict.fromkeys([*x,*y]):
                walk(x.get(k),y.get(k),(path+" / "+k).strip(" /"),rows)
        elif isinstance(x,list) and isinstance(y,list) and x and isinstance(x[0],dict):
            walk({r["code"]:r for r in x},{r["code"]:r for r in y},path,rows)
        else:rows.append((path,show(x),show(y)))
    for k in changed(a,b):
        rows=result[k]=[]
        walk(a[k],b[k],"",rows)
    return result

def atomic(path,data):
    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as f:
        tmp=Path(f.name)
        if os.name=="posix" and (path.parent.name=="publication" or path.parent.parent.name=="publication"):
            os.fchmod(f.fileno(),0o640)
        f.write(data);f.flush();os.fsync(f.fileno())
    try:os.replace(tmp,path)
    finally:tmp.unlink(missing_ok=True)

def images(d,folder):
    return {k:base64.b64encode((folder/(k+".png")).read_bytes()).decode()
            for k in sorted({x["asset"] for x in d["items"] if x["asset"].startswith("hm_")})
            if re.fullmatch("hm_[a-f0-9]{24}",k)}

def install(d,files,folder):
    keys={x["asset"] for x in d["items"] if x["asset"].startswith("hm_")}
    require(set(files)==keys,"素材の不足または未参照画像")
    for key,b64 in files.items():
        buf=base64.b64decode(b64,validate=True)
        require(len(buf)<=2*1024**2 and key=="hm_"+sha(buf)[:24],"画像ハッシュ不一致")
        with Image.open(BytesIO(buf),formats=["PNG"]) as im:
            require(max(im.size)<=1600 and im.n_frames==1,"画像制限")
            im.load()
        path=folder/(key+".png")
        if path.exists():require(path.read_bytes()==buf,"素材競合")
        else:atomic(path,buf)

def proposal(guild,base,d,folder):
    require(changed(base,d),"変更はありません")
    return dict(protocol=NS,guild=str(guild),base=fingerprint(base),revision=base["revision"],
                approval="publish",definition=d,assets=images(d,folder))

def signing_bytes(p):
    return (NS+":"+sha(raw(p))).encode()

