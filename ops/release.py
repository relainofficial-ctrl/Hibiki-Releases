"""Build deterministic archives and verify signed release metadata."""
import argparse
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import tempfile
import zipfile
from pathlib import Path
from .common import check,version,atomic

MAX=64*1024**2
ARCHIVE="discord-bot.zip"
META="manifest.json"
SIG="manifest.sig"


def openssl(*args):
    binary="/usr/bin/openssl" if os.name=="posix" else shutil.which("openssl") or "C:/Program Files/Git/ucrt64/bin/openssl.exe"
    result=subprocess.run([binary,*args],capture_output=True,timeout=30)
    check(result.returncode==0,"signature")


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def allowed(name):
    return bool(re.fullmatch(r"(?:bot|ops|tests)/(?:[a-zA-Z0-9_]+/)*[a-zA-Z0-9_]+\.py|bot/migrations/[0-9]{3}_[a-z_]+\.sql|bot/shop/assets/[a-zA-Z0-9_-]+\.png|deploy/[a-zA-Z0-9_.-]+\.(?:service|timer|sh|example)|(?:[A-Z0-9_]+\.md|requirements\.txt|VERSION|\.env\.example|\.github/workflows/[a-z]+\.yml|\.gitignore|\.gitattributes)|docs/[a-zA-Z0-9_-]+\.(?:csv|png)",name))


def build(root,out,key=None,tag=None):
    v=re.fullmatch(r'VERSION = "(.*)"',(root/"bot/__init__.py").read_text().strip())[1]
    ver=version(v)
    check(tag is None or tag==v,"tag-mismatch")
    out.mkdir(parents=True,exist_ok=True)
    (out/SIG).unlink(missing_ok=True)
    names=subprocess.check_output(["git","ls-files","-z"],cwd=root).decode().split("\0")
    required={"docs/hibiki.csv","bot/panels.py","bot/studio.py","bot/mypage.py","bot/migrations/011_panels.sql","bot/migrations/012_permissions.sql",
              "bot/choices.py","tests/test_panels.py","tests/test_ui124.py","deploy/install.sh",
              "deploy/preflight.sh","ops/transfer.py","requirements.txt"}
    if (root/"docs/hibiki_next.csv").exists():
        required.add("docs/hibiki_next.csv")
    for base in ("bot","ops","tests","deploy"):
        required.update(p.relative_to(root).as_posix() for p in (root/base).rglob("*")
                        if p.is_file() and allowed(p.relative_to(root).as_posix()))
    check(required.issubset(names),"untracked-release-files")
    entries={"VERSION":(v+"\n").encode()}
    for name in names:
        if (name.startswith("UPDATE") and name!="UPDATE_ROLLBACK_GUIDE.md") or name in {
                "DISCORD_LIVE_TEST_REPORT.md","REMAINING_ISSUES.md","CLOUD_PREFLIGHT_REPORT.md"}:
            continue
        if not allowed(name):
            continue
        path=root/name
        check(path.resolve()==path and path.is_file(),"symlink")
        data=path.read_bytes()
        if not name.endswith(".png"):
            data=data.replace(b"\r\n",b"\n")
            check(not re.search(rb"(?i)(?:discord(?:app)?\.com/(?:api/webhooks|channels)/[0-9]{15,}|[\w-]{23,30}\.[\w-]{6}\.[\w-]{27,})",data),"private-link")
            check(not re.search(rb"(?m)^DISCORD_TOKEN=\S|-----BEGIN (?:RSA |OPENSSH |EC )?PRIVATE KEY-----",data),"secret")
        entries[name]=data
    with zipfile.ZipFile(out/ARCHIVE,"w") as z:
        for name,data in sorted(entries.items()):
            info=zipfile.ZipInfo(name)
            info.external_attr=(stat.S_IFREG|0o644)<<16
            z.writestr(info,data,compress_type=zipfile.ZIP_DEFLATED)
    raw=(out/ARCHIVE).read_bytes()
    summary=(root/"RELEASE_NOTES.md").read_text(encoding="utf8").strip()
    check(0<len(summary)<=1000,"notes")
    meta=dict(version=v,channel="stable" if ver[3]==2 else "beta",archive=ARCHIVE,
              size=len(raw),sha256=digest(raw),notes=summary)
    atomic(out/META,json.dumps(meta,sort_keys=True,ensure_ascii=False).encode())
    atomic(out/"SHA256SUMS",(meta["sha256"]+"  "+ARCHIVE+"\n").encode())
    atomic(out/"notes.md",(v+"\n\n"+summary+"\n\nSHA-256 `"+meta["sha256"]+"`\n").encode())
    if key:
        openssl("pkeyutl","-sign","-rawin","-inkey",key,"-in",out/META,"-out",out/SIG)
    return meta


def verify(raw,sig,key,expected):
    check(key.is_file() and not key.is_symlink() and len(sig)==64 and len(raw)<=16384,"signature")
    with tempfile.TemporaryDirectory() as tmp:
        p=Path(tmp)
        (p/META).write_bytes(raw)
        (p/SIG).write_bytes(sig)
        openssl("pkeyutl","-verify","-pubin","-rawin","-inkey",key,"-sigfile",p/SIG,"-in",p/META)
    meta=json.loads(raw)
    check(meta["version"]==expected and meta["archive"]==ARCHIVE and
          meta["channel"]==("stable" if version(expected)[3]==2 else "beta") and
          type(meta["size"]) is int and 0<meta["size"]<=MAX and
          re.fullmatch("[a-f0-9]{64}",meta["sha256"]) and len(meta["notes"])<=1000,"manifest")
    return meta


def validate(raw,meta):
    check(len(raw)==meta["size"] and digest(raw)==meta["sha256"],"checksum")


def unpack(raw,meta,dest):
    import io
    validate(raw,meta)
    check(not dest.exists() and not dest.is_symlink() and dest.parent.resolve()==dest.parent,"destination")
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        entries=z.infolist()
        check(len(entries)<=3000 and sum(f.file_size for f in entries)<=MAX*4,"archive-limit")
        seen=set()
        for f in entries:
            name=f.filename
            check(f.orig_filename==name and allowed(name) and name.casefold() not in seen and
                  stat.S_ISREG(f.external_attr>>16) and f.file_size<=MAX and not f.flag_bits&1,"archive-entry")
            seen.add(name.casefold())
        check(z.read("VERSION").decode().strip()==meta["version"] and
              z.read("bot/__init__.py").decode().strip()==f'VERSION = "{meta["version"]}"',"package-version")
        dest.mkdir(mode=0o750)
        for f in entries:
            path=dest/f.filename
            path.parent.mkdir(parents=True,exist_ok=True)
            with path.open("xb") as out:
                out.write(z.read(f))


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--output",type=Path,required=True)
    p.add_argument("--sign",type=Path)
    p.add_argument("--tag")
    args=p.parse_args()
    print(build(Path.cwd(),args.output,args.sign,args.tag)["sha256"])
