"""Local catalogue and candidate exchange. No Bot connection or database."""
from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
import tempfile
from zipfile import ZipFile, ZIP_DEFLATED
from PIL import Image, ImageOps
from bot.content import BASE, encode, decode, unique
from bot.shop import model
from bot.manager import validate
from ops.content_pack import compile_draft

FIELDS = dict(name="名前",description="説明",icon="アイコン",asset="画像",category="分類",
              rarity="レアリティ",price="価格",discount="割引率",salvage="分解価格",
              shop="店舗",level="必要レベル",prestige="必要転生",selling="販売",
              recyclable="分解",droppable="ドロップ",retired="廃止")
ASSETS = model.ASSETS
ID = re.compile("[a-z0-9_-]{1,32}")
SECRET = re.compile(r"-----BEGIN [\w ]*PRIVATE KEY|(?:mfa\.[\w-]{24,}|[\w-]{22,32}\.[\w-]{6}\.[\w-]{24,})|(?:DISCORD_TOKEN|BOT_TOKEN)\s*=",re.I)
ERRORS={"daily pool":"日替わりの販売商品は6件以上必要です。","drop pool":"抽選対象がないレアリティがあります。",
        "achievement reward":"実績の報酬とアイテムの参照を確認してください。","sale window":"限定期間の変更は未対応です。"}
def stamp():
    return datetime.now().strftime("%Y%m%d-%H%M%S-%f")

def digest(data):
    return sha256(data).hexdigest()

def pack(obj):
    return json.dumps(obj,ensure_ascii=False,separators=(",",":"),allow_nan=False).encode()

def safe(raw):
    if SECRET.search(raw.decode("utf8")):
        raise ValueError("認証情報に似た入力があるため保存できません。")

def atomic(path,raw):
    path=Path(path)
    path.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as f:
        tmp=Path(f.name)
        f.write(raw)
        f.flush()
        os.fsync(f.fileno())
    try:
        os.replace(tmp,path)
    finally:
        tmp.unlink(missing_ok=True)

def cost(x):
    return x["price"]*(100-x["discount"])//100

def state(x):
    return "廃止" if x["retired"] else "非売品" if x["shop"]=="none" else "販売予定" if x["selling"] else "販売停止"

def display(k,v):
    if k=="rarity": return model.RARITY_JA[v]
    if k=="shop": return model.SHOPS[v]
    if k=="category": return model.CATEGORIES[v]
    if type(v) is bool: return "有効" if v else "無効"
    if k in ("price","salvage"): return f"{v:,} C"
    if k=="discount": return f"{v}%"
    return str(v)

def read_small(path):
    path=Path(path)
    if path.stat().st_size>2_000_000: raise ValueError("定義サイズの上限は2 MBです。")
    raw=path.read_bytes()
    safe(raw)
    return raw

def card_errors(data,base):
    prior={x["code"]:x for x in base["items"]}
    issues=[]
    seen=set()
    for x in model.initial(1767225600,data):
        try:
            if x.code in seen: raise ValueError("ID重複")
            seen.add(x.code)
            if x.code.startswith("s20"): raise ValueError("シーズン予約ID")
            if x.code in prior and x.category!=prior[x.code]["category"]: raise ValueError("既存分類は変更できません。")
            if "@" in x.name+x.description+x.icon: raise ValueError("メンション不可")
            if x.category=="role": raise ValueError("装飾ロールはDiscordで登録してください。")
            x.validate()
        except ValueError as e:
            issues.append(f"{x.code} ・ {e}")
    if not seen.issuperset(prior): issues.append("既存IDの削除は禁止されています。")
    return issues

class Workspace:
    def __init__(self,root):
        self.root=Path(root)
        self.assets=self.root/"assets"
        self.assets.mkdir(exist_ok=True,parents=True)
        self.history=self.root/"history"
        self.history.mkdir(exist_ok=True)
        self.current=self.root/"draft.json"
        self.error=""
        for source in ASSETS.glob("*.png"):
            path=self.assets/source.name
            if not path.is_file() or digest(path.read_bytes())!=digest(source.read_bytes()):
                atomic(path,source.read_bytes())
        self.start(BASE)
        if not self.current.exists():self.save()
        if self.current.exists():
            try: self.read(self.current)
            except Exception:
                self.error="下書きを読み込めません。履歴を確認してください。"
                self.current.rename(self.root/("unreadable-"+stamp()+".json"))

    @contextmanager
    def local(self):
        previous=model.ASSETS
        model.ASSETS=self.assets
        try: yield
        finally: model.ASSETS=previous

    def start(self,base):
        self.base=deepcopy(base)
        self.base_hash=digest(encode(base))
        self.data=deepcopy(base)
        self.data["revision"]+=1

    @property
    def items(self): return self.data["items"]

    def get(self,code):
        return next(x for x in self.items if x["code"]==code)

    def refs(self,key):
        return [x["code"] for x in self.items if x["asset"]==key]

    def images(self):
        return sorted(f.stem for f in self.assets.glob("*.png") if ID.fullmatch(f.stem))

    def photo(self,key):
        if not ID.fullmatch(key): raise ValueError("画像IDが不正です。")
        path=self.assets/(key+".png")
        if not path.is_file() or path.is_symlink(): raise ValueError("素材が見つかりません。")
        if path.stat().st_size>2*1024**2: raise ValueError("素材の容量超過")
        raw=path.read_bytes()
        if key.startswith("hm_") and key!="hm_"+digest(raw)[:24]:
            raise ValueError(f"画像が変更されています　{key}")
        if not key.startswith("hm_") and (not (ASSETS/path.name).is_file() or (ASSETS/path.name).read_bytes()!=raw):
            raise ValueError("未登録の素材です。")
        return raw

    def register(self,path,edge=1200):
        path=Path(path)
        if path.suffix.lower() not in (".png",".jpg",".jpeg",".webp") or path.stat().st_size>12*1024**2:
            raise ValueError("PNG・JPEG・WebP、12 MB以内を選択してください。")
        if edge not in (512,960,1200,1600): raise ValueError("画像サイズが不正です。")
        try:
            with Image.open(path,formats=["PNG","JPEG","WEBP"]) as im:
                if im.width*im.height>16_000_000 or getattr(im,"n_frames",1)!=1:
                    raise ValueError("静止画像・1,600万画素までです。")
                img=ImageOps.exif_transpose(im).convert("RGBA")
                img.thumbnail((edge,edge),Image.Resampling.LANCZOS)
                img.info.clear()
                out=BytesIO()
                img.save(out,"PNG")
        except OSError as exc: raise ValueError("画像を開けません。") from exc
        raw=out.getvalue()
        if len(raw)>2*1024**2: raise ValueError("変換後2 MBを超過。短い長辺を選んでください。")
        key="hm_"+digest(raw)[:24]
        atomic(self.assets/(key+".png"),raw)
        return key

    def compile(self, data=None, base=None):
        data=self.data if data is None else data
        base=self.base if base is None else base
        raw=pack(data)
        safe(raw)

        with self.local():
            errors=card_errors(data,base)
            if errors: raise ValueError("\n".join(errors))
            for key in {x["asset"] for x in data["items"]}: self.photo(key)
            try: return compile_draft(raw,base)
            except ValueError as e: raise ValueError(ERRORS.get(str(e),str(e))) from e

    def edit(self,patches,addition=None,commit=True):
        doc=deepcopy(self.data)
        if addition is not None:
            doc["items"].append(deepcopy(addition))
        for row in doc["items"]:
            changes=patches.get(row["code"],{})
            if not changes.keys()<=FIELDS.keys(): raise ValueError("IDは変更できません。")
            row.update(changes)
        if not patches.keys()<={x["code"] for x in self.items}: raise ValueError("対象が見つかりません。")
        self.compile(doc)
        if commit:
            self.save(doc)
            self.data=doc

    def changes(self):
        old={x["code"]:x for x in self.base["items"]}
        for row in self.items:
            before=old.get(row["code"])
            diff=[(FIELDS[k],display(k,before[k]) if before else "—",display(k,row[k]))
                  for k in FIELDS if not before or before[k]!=row[k]]
            if diff: yield row,before,diff

        from bot.exchange import delta, LABELS
        for key,values in delta(self.base,self.data).items():
            if key!="items":
                yield {"name":LABELS[key],"code":key},True,values

    def replace(self,data):
        self.save(data)
        self.data=data

    def save(self,doc=None):
        data=self.data if doc is None else doc
        self.compile(data)
        obj={"format":1,"base":self.base,"hash":self.base_hash,"draft":data,"digest":digest(encode(data))}
        raw=pack(obj)
        if len(raw)>2_000_000: raise ValueError("下書きが2 MBを超えています。")
        if self.current.exists():
            atomic(self.history/(stamp()+".json"),self.current.read_bytes())
        atomic(self.current,raw)

    def check_base(self,b):
        with self.local():
            validate(b,BASE)
            for x in b["items"]: self.photo(x["asset"])
        if b["revision"]==1 and encode(b)!=encode(BASE): raise ValueError("初版の内容が一致しません。")

    def read(self,path,allow_export=False):
        obj=json.loads(read_small(path),object_pairs_hook=unique)
        if allow_export and set(obj)==set(BASE):
            self.check_base(obj)
            self.start(obj)
            return
        b,d=obj["base"],obj["draft"]
        if obj["format"]!=1 or digest(encode(b))!=obj["hash"] or digest(encode(d))!=obj["digest"]:
            raise ValueError("下書きのハッシュが一致しません。")
        self.check_base(b)
        self.compile(d,b)
        self.start(b)
        self.data=d

    def load(self,path):
        old=self.base,self.base_hash,self.data
        try:
            if Path(path).suffix.lower()==".csv":
                b=decode(read_small(path))
                self.check_base(b)
                self.start(b)
            else: self.read(path,allow_export=True)
            self.save()
        except Exception:
            self.base,self.base_hash,self.data=old
            raise

    def notice(self):
        lines=["Hibiki  コンテンツ更新のお知らせ",""]
        for row,old,changes in self.changes():
            title=row["name"]
            if old is True: line="設定変更"
            elif not old: line="新登場" if row["shop"]!="none" else "新アイテム"
            elif row["retired"] or not row["selling"] or row["shop"]=="none": line="販売終了" if old["selling"] and old["shop"]!="none" else "内容変更"
            elif not old["selling"] or old["retired"] or old["shop"]=="none": line="販売開始"
            elif cost(old)!=cost(row): line=f"価格変更　{cost(old):,} → {cost(row):,} C"
            else: line="内容変更"
            lines.append(f"・{title}　{line}")
        return "\n".join(lines)

    def export(self,path):
        if not list(self.changes()): raise ValueError("変更はありません。")
        raw=self.compile()
        files={"docs/hibiki_next.csv":raw}
        for key in sorted({x["asset"] for x in self.items if x["asset"].startswith("hm_")}):
            files["bot/shop/assets/"+key+".png"]=self.photo(key)
        if sum(map(len,files.values()))>48*1024**2: raise ValueError("追加素材の合計が48 MBを超えています。")
        hashes={name:digest(value) for name,value in files.items()}
        files["review/manifest.json"]=pack(dict(manager="0.7.0",base_revision=self.base["revision"],base_sha256=self.base_hash,
                                             revision=self.data["revision"],sha256=hashes))
        files["review/notice.txt"]=self.notice().encode("utf-8-sig")
        files["review/changes.json"]=pack([dict(code=x["code"],changes=diff) for x,_,diff in self.changes()])
        out=BytesIO()
        with ZipFile(out,"w",ZIP_DEFLATED) as z:
            for name,value in files.items(): z.writestr(name,value)
        with ZipFile(out) as z:
            if z.testzip() or any(digest(z.read(k))!=v for k,v in hashes.items()): raise ValueError("ZIP検証失敗")
        if Path(path).suffix.lower()!=".zip": raise ValueError("ZIP形式を指定してください。")
        if Path(path).exists(): raise ValueError("既存ファイルです。別の名前を指定してください。")
        atomic(path,out.getvalue())
        return digest(out.getvalue())

