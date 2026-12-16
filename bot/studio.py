from bot.content import DATA, UI
"""Shared, bounded artwork for Discord embeds. All values are also available as text."""
import asyncio
import io
import logging
from math import sin, cos, pi, exp

import discord
from PIL import Image,ImageDraw,ImageOps

from bot.access import edit_image
from bot.images import font,png
from bot.shop.model import ASSETS, COLORS, RARITY_JA

NAVY,CARD,WHITE,DIM,ACCENT,MINT = (UI[k] for k in ("navy","card","white","dim","accent","mint"))
LIMIT=asyncio.Semaphore(2)


def text(d,x,y,value,size,width,color=WHITE,bold=False,anchor="lm"):
    value=" ".join(str(value).split())[:128]
    f=font(size,bold)
    if d.textlength(value,font=f)>width:
        while value and d.textlength(value+"…",font=f)>width:
            value=value[:-1]
        value+="…"
    d.text((x,y),value,font=f,anchor=anchor,fill=color)


def banner(color=0x789AB6):
    im=Image.new("RGB",(2400,480),NAVY)
    d=ImageDraw.Draw(im)
    hue=discord.Colour(color).to_rgb()
    for x in range(2400):
        k=exp(-((x-1870)/820)**2)*.22
        d.line((x,0,x,480),tuple(int(a+(b-a)*k) for a,b in zip((14,22,39),hue)))
    for n in range(20):
        points=[]
        for x in range(850,2402,4):
            k=(x-850)/1550
            y=247+min(1,k*4)*((n-10)*8+sin(k*9.6+n*.071)*142*sin(k*pi)+cos(k*14-n*.09)*50)
            points.append((x,y))
        c=tuple(min(255,int((a+50)*(.32+.65*sin(n*pi/20)**2))) for a in hue)
        d.line(points,c,3)
    for idx,h in enumerate((32,72,46,94,52)):
        x=100+idx*32
        d.rounded_rectangle((x,237-h,x+17,237+h),8,fill=MINT if idx in (1,3) else ACCENT)
    text(d,310,227,"Hibiki",155,520,WHITE,True)
    return im.resize((1200,240),Image.Resampling.LANCZOS)


def progress(rows):
    im=Image.new("RGB",(960,len(rows)*252),NAVY)
    d=ImageDraw.Draw(im)
    for n,(name,value,target,status,amount) in enumerate(rows):
        y=n*252
        tone={"受取可能":"#FFDA83","受取済み":MINT,"進行中":"#ABC9FF"}.get(status,DIM)
        text(d,24,y+48,name,51,912,WHITE,True)
        text(d,24,y+115,status,43,215,tone,True)
        text(d,935,y+115,amount,46,684,WHITE,True,"rm")
        d.rounded_rectangle((24,y+182,558,y+205),11,"#394D66")
        span=int(534*min(1,max(0,value/max(1,target))))
        if span:
            d.rounded_rectangle((24,y+182,24+max(span,8),y+205),11,tone)
        text(d,935,y+191,f"{value:,} / {target:,}",46,360,DIM,True,"rm")
        d.line((24,y+251,936,y+251),"#394D66",3)
    return im


def podium(rows):
    im=Image.new("RGB",(960,len(rows)*106+14),NAVY)
    d=ImageDraw.Draw(im)
    for n,(place,name,score) in enumerate(rows):
        y=60+n*106
        if n%2:
            d.rectangle((0,y-51,960,y+51),CARD)
        tone={1:"#FFDA83",2:"#D6E2FA",3:"#EFAE8A"}.get(place,DIM)
        text(d,20,y,f"{place}位",48,146,tone,True)
        text(d,179,y,name,48,353,WHITE,True)
        text(d,940,y,score,48,396,WHITE,True,"rm")
    return im


def products(items,unit,assets,states,columns=1):
    if columns not in (1,2,3):
        raise ValueError("columns")
    wide=columns==1
    width=960//columns
    height=338 if wide else 528
    im=Image.new("RGB",(960,((len(items)+columns-1)//columns)*height),NAVY)
    d=ImageDraw.Draw(im)
    for idx,item in enumerate(items):
        x,y=idx%columns*width,idx//columns*height
        if not wide or idx%2:
            d.rounded_rectangle((x+4,y+3,x+width-5,y+height-4),16,CARD)
        src=io.BytesIO(assets[item.code]) if item.code in assets else ASSETS/(item.asset+".png")
        box=(354,315) if wide else (width-40,182)
        with Image.open(src) as original:
            if original.width*original.height>4000000:
                raise ValueError("asset limit")
            art=ImageOps.contain(original.convert("RGBA"),box,Image.Resampling.LANCZOS)
            im.paste(art,(x+20+(box[0]-art.width)//2,y+(height if wide else 212)//2-art.height//2),art)
        tone=tuple(max(145,b) for b in discord.Colour(COLORS[item.rarity]).to_rgb())
        left=x+(392 if wide else 22)
        top=y+(41 if wide else 222)
        limit=x+width-22-left
        text(d,left,top,item.name,54 if wide else 48,limit,WHITE,True)
        text(d,left,top+68,RARITY_JA[item.rarity],43,limit,tone,True)
        state=states[item.code]
        if unit:
            text(d,left,top+145,f"{item.cost:,} {unit}",68,limit,MINT,True)
        parts=state.split(" ・ ")
        status=parts[-1]
        text(d,left,top+(221 if unit else 149),status,48,limit,"#FFDA83" if "不足" in status or "未達" in status else WHITE,True)
        if len(parts)>1:
            text(d,left,top+273,parts[0],42,limit,DIM)

    return im


async def illustrate(i,embed,view,artist,*args,fallback=None):
    files=[]
    try:
        async with LIMIT:
            buf=await asyncio.to_thread(lambda:png(artist(*args)))
        if buf.getbuffer().nbytes<=5*1024*1024:
            files=[discord.File(buf,filename="screen.png")]
            embed.set_image(url="attachment://screen.png")
    except Exception as exc:
        logging.warning("画面画像の代替表示 %s",type(exc).__name__)
    if not files and fallback is not None:
        embed=fallback
    await edit_image(i,content=None,embed=embed,attachments=files,view=view,fallback=fallback)
