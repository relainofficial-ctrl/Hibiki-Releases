import asyncio
import hashlib
import io
import json
import time
from collections import OrderedDict

from PIL import Image, ImageDraw, ImageOps

from bot.images import font, png
from bot.growth.badge import badge
from bot.shop.model import ASSETS

SIZE = (1600,900)
from bot.content import UI
WHITE, MUTED, DARK = UI["white"], UI["dim"], UI["navy"]
LIMIT = 2*1024*1024


def clean(value):
    return " ".join(str(value).split())[:120]


def label(d,x,y,text,size,color=WHITE,width=1200,bold=False,anchor="lm"):
    text = clean(text)
    f = font(size,bold)
    if d.textlength(text,font=f)>width:
        lo,hi = 0,len(text)
        while lo<hi:
            mid = (lo+hi+1)//2
            if d.textlength(text[:mid]+"…",font=f)<=width:
                lo = mid
            else:
                hi = mid-1
        text = text[:lo]+"…"
    d.text((x,y),text,font=f,fill=color,anchor=anchor)


def asset(key,data):
    raw = data.get("_assets",{}).get(key)
    with Image.open(io.BytesIO(raw) if raw else ASSETS/(key+".png")) as im:
        if im.width*im.height>3000000:
            raise ValueError("Asset size")
        return im.convert("RGBA")


def decode(raw):
    if not raw or len(raw)>LIMIT:
        raise ValueError("Avatar size")
    with Image.open(io.BytesIO(raw),formats=["PNG","JPEG","WEBP"]) as image:
        if max(image.size)>1024 or getattr(image,"n_frames",1)!=1:
            raise ValueError("Avatar dimensions")
        return ImageOps.fit(image.convert("RGB"),(256,256),Image.Resampling.LANCZOS)


def portrait(raw,accent):
    if raw:
        try:
            return decode(raw)
        except (OSError,ValueError,Image.DecompressionBombError):
            pass
    im = Image.new("RGB",(256,256),"#283752")
    d = ImageDraw.Draw(im)
    d.ellipse((79,47,177,145),accent)
    d.rounded_rectangle((33,159,223,320),75,accent)
    return im


def canvas(data):
    base = Image.new("RGB",SIZE,DARK)
    accent = data["color"]
    if data.get("theme"):
        tile = asset(data["theme"],data)
        accent = "#%02x%02x%02x"%tile.resize((1200,600)).getpixel((505,222))[:3]
    art = asset(data.get("background") or "background_1",data).resize((1600,800)).convert("RGB")
    if not data.get("background"):
        art = ImageOps.colorize(ImageOps.grayscale(art),"#11172C","#8BAAD0")
    # Keep the illustration visible at the right edge without sacrificing text contrast.
    mask = Image.new("L",(160,80))
    mask.putdata([int((30+90*(x/159)**1.7)*max(0,1-max(0,y-22)/38)) for y in range(80) for x in range(160)])
    base.paste(art,(0,-45),mask.resize(art.size))
    if data.get("frame"):
        source = asset(data["frame"],data)
        overlay = Image.new("RGBA",SIZE)
        # Scale the rails independently so the corner details stay clear of text.
        def segments(src,dst):
            edge = min(src//3,round(125*source.width/1200))
            return [(0,edge,0,96),(edge,src-edge,96,dst-96),(src-edge,src,dst-96,dst)]
        for x1,x2,x3,x4 in segments(source.width,1600):
            for y1,y2,y3,y4 in segments(source.height,900):
                piece = source.crop((x1,y1,x2,y2)).resize((x4-x3,y4-y3),Image.Resampling.LANCZOS)
                overlay.paste(piece,(x3,y3))
        base.paste(overlay,(0,0),overlay)
    return base,accent


def panel(d,box):
    d.rounded_rectangle(box,30,fill=UI["card"])


def render(data,raw=None):
    im,accent = canvas(data)
    d = ImageDraw.Draw(im)
    detail = data["detail"]
    # The avatar and name share one line group. Preserve the frame margins.

    face=portrait(raw,accent).resize((176,176),Image.Resampling.LANCZOS)
    mask=Image.new("L",(176,176))
    ImageDraw.Draw(mask).ellipse((0,0,175,175),255)
    im.paste(face,(109,104),mask)
    if data.get("outfit"):
        collar=asset(data["outfit"],data).resize((198,198),Image.Resampling.LANCZOS)
        im.paste(collar,(98,94),collar)
    label(d,322,149,data["name"],86,WHITE,960,True)
    label(d,323,243,data.get("title") or "メンバー",70,MUTED,949)
    if data.get("jewel"):
        gem=asset(data["jewel"],data).resize((160,160),Image.Resampling.LANCZOS)
        im.paste(gem,(1310,115),gem)
    if detail:
        for n,(name,value) in enumerate(data["metrics"][:6]):
            y=340+n*85
            if n%2:
                d.rounded_rectangle((90,y-41,1510,y+41),16,fill=UI["card"])
            label(d,110,y,name,70,MUTED,650)
            label(d,1490,y,value,73,WHITE,695,True,"rm")
        if not data["metrics"]:
            label(d,110,515,"表示する統計はありません",70,MUTED)
    else:
        if "level" in data:
            crest=badge(data["prestige"],110)
            im.paste(crest,(108,311),crest)
            label(d,238,367,f"Lv.{data['level']}",110,WHITE,460,True)
            label(d,1490,366,data["remaining"],81,WHITE,777,True,"rm")
            d.rounded_rectangle((110,449,1490,505),23,fill=UI["card"])
            span=int(1380*data["ratio"])
            if span:
                d.rounded_rectangle((110,449,110+max(6,span),505),min(23,span//2),fill=accent)
        cells=sorted(data["summary"],key=lambda pair:pair[0]!="所持通貨")
        for index,(name,value) in enumerate(cells[:2]):
            x=110+index*712
            label(d,x,600,name,70,MUTED,670)
            label(d,x,722,value,111,UI["mint"] if name=="所持通貨" else WHITE,670,True)
        if not cells and "level" not in data:
            label(d,110,540,"統計は非表示です",80,WHITE,1350,True)
    return encode(im)


def encode(im):
    out = png(im)
    if out.getbuffer().nbytes>5*1024*1024:
        raise ValueError("PNG limit")
    return out.getvalue()


class Renderer:
    def __init__(self,ttl=120,capacity=24*1024*1024):
        self.cache = OrderedDict()
        self.ttl,self.capacity = ttl,capacity
        self.limit = asyncio.Semaphore(2)
        self.generations = {}

    def invalidate(self,member):
        self.generations[member] = self.generations.get(member,0)+1
        for key in list(self.cache):
            if key[0]==member:
                self.cache.pop(key)

    async def image(self,member,owner,data,avatar=None):
        key = (member,owner,self.generations.get(member,0),getattr(avatar,"key",""),
               hashlib.sha256(json.dumps({k:v for k,v in data.items() if k!="_assets"},sort_keys=True).encode()).digest())
        async with self.limit:
            now = time.monotonic()
            for k in list(self.cache):
                if self.cache[k][0]<=now:
                    del self.cache[k]
            if key in self.cache:
                self.cache.move_to_end(key)
                return self.cache[key][1]
            raw = None
            if avatar is not None:
                try:
                    raw = await asyncio.wait_for(avatar.replace(size=256,format="png").read(),3)
                    if len(raw)>LIMIT:
                        raw = None
                except Exception:
                    raw = None
            result = await asyncio.to_thread(render,data,raw)
            if self.generations.get(member,0)==key[2] and len(result)<=self.capacity:
                self.cache[key] = (now+self.ttl,result)
                while sum(len(v[1]) for v in self.cache.values())>self.capacity:
                    self.cache.popitem(last=False)
            return result
