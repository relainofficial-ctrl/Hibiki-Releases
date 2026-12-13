import asyncio
import hashlib
import math
import time

from PIL import Image, ImageDraw
from bot.profile.cards import label, encode, DARK, MUTED
from .metrics import CHARTS,fmt

COLORS = ("#84C6BE","#99B6DE")
UNITS = {"day":"日別","week":"週別","month":"月別"}


def base(title,sub):
    im=Image.new("RGB",(1440,840),DARK)
    d=ImageDraw.Draw(im)
    label(d,48,65,title,72,width=1320,bold=True)
    label(d,48,156,sub,63,MUTED,width=1320)
    return im,d


def draw(report,key,names=None):
    data=report.charts[key]
    im,d=base(CHARTS[key],report.window.label)
    values=[v for row in data.values() for v in row.values() if v is not None]
    for j,name in enumerate(data):
        x=75+j*472
        d.ellipse((x,224,x+18,242),fill=COLORS[j])
        label(d,x+32,237,name,63,width=430)
    if not values:
        label(d,720,470,"データ不足",74,MUTED,anchor="mm")
    elif key in ("heatmap","vc_heat"):
        row=next(iter(data.values()))
        for h in range(24):
            x=166+49*h
            if h%4==0:
                label(d,x+21,315,f"{h:02}",63,MUTED,anchor="mm")
            for i in range(7):
                y=362+i*53
                if not h:
                    label(d,110,y+21,"月火水木金土日"[i],50)
                v=row.get((i,h))
                t=(v/max(1,max(values)))**.65 if v is not None else 0
                color=tuple(int(a+b*t) for a,b in zip((34,51,76),(61,174,119)))
                d.rounded_rectangle((x,y,x+41,y+44),7,fill=color)
        label(d,1310,237,"最大  "+fmt(max(values)),63,COLORS[0],anchor="rm")
    else:
        keys=list(dict.fromkeys(k for row in data.values() for k in row))
        if key in ("channels","vc_channels","sales"):
            keys=sorted(keys,key=lambda k:next(iter(data.values())).get(k) or 0,reverse=True)[:8]
        elif key not in ("levels","cycles","rarity","balances"):
            keys.sort()
            if len(keys)>60:
                keys=keys[-60:]
        width=1050/len(keys)
        high=max(4,math.ceil(max(values)/4)*4)
        for i in (0,2,4):
            y=640-72*i
            d.line((295,y,1345,y),fill="#344562",width=2)
            label(d,275,y,f"{high*i/4:,.0f}",63,MUTED,245,anchor="rm")
        for n,k in enumerate(keys):
            x=295+width*(n+.5)
            name=(names or {}).get(k,str(k))
            if n%max(1,(len(keys)+2)//3)==0:
                label(d,min(1240,max(360,x)),697,name[5:] if len(name)==10 and name[4]=="-" else name,63,MUTED,
                      300,anchor="mm")
            for j,row in enumerate(data.values()):
                v=row.get(k)
                if v is None:
                    continue
                bar=min(100,width*.81/len(data))
                left=x+(j-len(data)/2)*bar
                y=640-288*v/high
                d.rounded_rectangle((left,y,left+bar*.91,642),min(7,bar/4),fill=COLORS[j])
                if len(keys)*len(data)<=3:
                    label(d,left+bar*.45,y-42,fmt(v),63,COLORS[j],260,anchor="mm")
    label(d,48,787,f"{UNITS[report.unit]} ・ {report.k}人未満や記録不足は非表示",63,MUTED,1340)
    return encode(im)


async def image(store,scope,report,key,names=None):
    digest=hashlib.sha256(repr((report.charts[key],names)).encode()).digest()
    token=(store.guild,scope,report.window,report.unit,report.k,key,digest)
    async with store.lock:
        now=time.monotonic()
        cache=store.cache
        for old,(until,_) in list(cache.items()):
            if until<=now:
                del cache[old]
        if token not in cache:
            raw=await asyncio.to_thread(draw,report,key,names)
            while cache and (len(cache)>=32 or sum(len(v) for _,v in cache.values())+len(raw)>12000000):
                cache.pop(next(iter(cache)))
            cache[token]=(now+90,raw)
        return cache[token][1]
