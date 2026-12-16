"""Pinned Ed25519 releases. Never trust a key supplied by a ZIP."""
import base64, io, json, re, hashlib, shutil, subprocess, tempfile, os
from pathlib import Path
from zipfile import ZipFile
from cryptography.hazmat.primitives.serialization import load_der_public_key
from cryptography.exceptions import InvalidSignature
from bot.exchange import parse, raw, sha, require
from ops.common import version

PUBLIC="MCowBQYDK2VwAyEALW8xqWz+jQiFia/6hh8LzHXtPOfSoB5rzoBUgymLzrg="
CURRENT="0.7.0"

def signed(data,sig):
    try:load_der_public_key(base64.b64decode(PUBLIC)).verify(sig,data)
    except InvalidSignature:raise ValueError("署名が一致しません。公式の配布ファイルを選び直してください。")
    return parse(data)

def entries(z,max_bytes):
    seen=set()
    require(0<len(z.infolist())<=5000 and sum(i.file_size for i in z.infolist())<=max_bytes,"展開容量超過")
    for i in z.infolist():
        n=i.filename
        require(n==i.orig_filename and n.casefold() not in seen and len(n)<210 and
                not re.search(r'[\\:\x00-\x1f*?<>|"]',n) and
                all(p and not p.endswith((".", " ")) and not re.fullmatch(r"(?i)(con|prn|aux|nul|com\d|lpt\d)",p.split(".")[0]) for p in n.split("/"))
                and ((i.external_attr>>16)&0o170000) in (0,0o100000),"配布ファイルのパスが不正です")
        seen.add(n.casefold())
    return set(z.namelist())

def package(path,source):
    require(path.stat().st_size<=50*1024**2,"更新サイズ超過")
    with ZipFile(path) as z:
        names=entries(z,50*1024**2)
        require(names==set("manifest.json manifest.sig discord-bot.zip notes.md release.pub SHA256SUMS".split()),"Bot 配布 ZIP を選択してください")
        m,s,a=[z.read(k) for k in ("manifest.json","manifest.sig","discord-bot.zip")]
        d=signed(m,s)
        require(d["archive"]=="discord-bot.zip" and d["size"]==len(a) and d["sha256"]==sha(a)
                and z.read("SHA256SUMS").decode().strip()==sha(a)+"  discord-bot.zip","配布物が破損しています")
        require(version(d["version"])>version(source),"現在より新しい版を指定してください")
        with ZipFile(io.BytesIO(a)) as inner:
            entries(inner,300*1024**2)
            require(inner.read("VERSION").decode().strip()==d["version"],"バージョン不一致")
        return d,sha(m),[base64.b64encode(x).decode("ascii") for x in (m,s,a)]

def manager_info(data,sig,archive,current=CURRENT):
    d=signed(data,sig)
    require(d["product"]=="HibikiManager" and re.fullmatch(r"\d+\.\d+\.\d+",d["version"]) and
            d["archive"]==f'HibikiManager-v{d["version"]}-windows-x64.zip' and
            version("v"+d["version"])>version("v"+current),"Manager の新版を選択してください")
    require(sha(archive)==d["sha256"],"Manager の ZIP が破損しています")
    return d

def install_manager(path,root,confirm):
    require(path.stat().st_size<=300*1024**2,"サイズ超過")
    data=path.read_bytes()
    d=manager_info(Path(str(path)+".json").read_bytes(),Path(str(path)+".sig").read_bytes(),data)
    with ZipFile(io.BytesIO(data)) as z:
        names=entries(z,800*1024**2)
        exe="HibikiManager/HibikiManager.exe"
        require(exe in names and all(n.startswith("HibikiManager/") for n in names),"配布構成が不正です")
        if not confirm(d):return
        root.mkdir(exist_ok=True,parents=True)
        dest=root/d["version"]
        require(not dest.exists(),"展開済みです。更新先のフォルダーを確認してください")
        with tempfile.TemporaryDirectory(dir=root) as tmp:
            z.extractall(tmp)
            test=subprocess.run([str(Path(tmp)/exe),"--self-test"],cwd=tmp,timeout=90,env=dict(os.environ,PYINSTALLER_RESET_ENVIRONMENT="1"))
            require(test.returncode==0,"新版の起動検査に失敗しました。現在の版を継続してください")
            (Path(tmp)/"HibikiManager").rename(dest)
        return dest/"HibikiManager.exe"
