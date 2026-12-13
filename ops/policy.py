from datetime import datetime
from .common import JST,check,read,version

DEFAULT=dict(revision=0,auto=False,start=180,end=300,channel="stable",when=0,approved="",notify=True)


def preferences(l):
    cfg=read(l.settings,DEFAULT.copy())
    check(type(cfg)==dict and cfg.keys()==DEFAULT.keys() and
          all(type(cfg[k]) is type(v) for k,v in DEFAULT.items()) and
          0<=cfg["revision"]<2**63 and 0<=cfg["when"]<2**40 and
          0<=cfg["start"]<1440 and 0<=cfg["end"]<1440 and cfg["start"]!=cfg["end"] and
          cfg["channel"] in ("stable","beta"),"settings")
    if cfg["approved"]:
        version(cfg["approved"])
    return cfg


def eligible(cfg,tag,now):
    if version(tag)[3] < (1 if cfg["channel"]=="beta" else 2):
        return False
    if cfg["approved"]==tag:
        return now>=cfg["when"]
    if not cfg["auto"] or (cfg["approved"] and version(cfg["approved"])>version(tag)):
        return False
    dt=datetime.fromtimestamp(now,JST)
    minute=dt.hour*60+dt.minute
    a,b=cfg["start"],cfg["end"]
    return a<=minute<b if a<b else minute>=a or minute<b
