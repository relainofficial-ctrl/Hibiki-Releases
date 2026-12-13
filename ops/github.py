import json
import re
import urllib.request
from urllib.parse import urlsplit
from .common import check,version,Fault
from .release import ARCHIVE,SIG,META,verify,validate


class Redirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        url=urlsplit(newurl)
        check(url.scheme=="https" and url.netloc in ("github.com","release-assets.githubusercontent.com",
              "objects.githubusercontent.com","api.github.com"),"redirect")
        return super().redirect_request(req,fp,code,msg,headers,newurl)


def fetch(url,limit):
    request=urllib.request.Request(url,headers={"User-Agent":"discord-bot-release-agent"})
    with urllib.request.build_opener(Redirect).open(request,timeout=40) as res:
        data=res.read(limit+1)
    check(len(data)<=limit,"download-limit")
    return data


def discover(l,channel,current):
    repo=l.repo.read_text().strip()
    check(re.fullmatch(r"[a-zA-Z0-9_-]+/[a-zA-Z0-9_-][a-zA-Z0-9_.-]*",repo),"repository")
    rows=json.loads(fetch("https://api.github.com/repos/"+repo+"/releases?per_page=100",8*1024**2))
    best=version(current)
    tag=None
    for row in rows:
        if row["draft"] or (channel=="stable" and row["prerelease"]):
            continue
        try:
            v=version(row["tag_name"])
        except Fault:
            continue
        if v>best and v[3]>=(2 if channel=="stable" else 1):
            best,tag=v,row["tag_name"]
    if not tag:
        return None,None
    base=f"https://github.com/{repo}/releases/download/{tag}/"
    meta=verify(fetch(base+META,16384),fetch(base+SIG,64),l.key,tag)
    def download():
        raw=fetch(base+ARCHIVE,meta["size"])
        validate(raw,meta)
        return raw
    return meta,download
