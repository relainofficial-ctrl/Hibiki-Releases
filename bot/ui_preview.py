"""Offline layout proofs. Never opens the live DB or authenticates."""
import asyncio
import re
import tempfile
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock,patch
from datetime import datetime
import discord
from PIL import Image,ImageDraw

from bot.client import Bot
from bot.config import Config
from bot.extensions.navigation import ADMIN,route
from bot.panels import Spec,render,open_private,NAMES
from bot.studio import NAVY,CARD,DIM,WHITE,MINT,ACCENT,text,banner
from bot.activity.model import JST

OUT=Path("docs/ui-beta6")


SAMPLE_NAMES={44:"星野 凪",45:"日向 蒼",46:"Mio",47:"楓",48:"水野 蓮"}


WIDTHS=(320,360,390,430)


def compare(names,path):
    samples=[]
    for name,width in names:
        with Image.open(OUT/(name+".png")) as original:
            samples.append(original.resize((width,round(original.height*width/original.width)),Image.Resampling.LANCZOS))
    result=Image.new("RGB",(sum(s.width+16 for s in samples)+16,max(s.height for s in samples)+68),"#26354C")
    d=ImageDraw.Draw(result)
    x=16
    for (name,width),sample in zip(names,samples):
        mode={"shop":"詳細","shop-compact":"コンパクト","shop-text":"文字"}.get(name,"")
        text(d,x,26,f"{width}px  {mode}",17,width,WHITE,True)
        result.paste(sample,(x,52))
        x+=width+16
    result.save(path)


def plain(s):
    s=re.sub(r"<t:(\d+):.>",lambda m:datetime.fromtimestamp(int(m[1]),JST).strftime("%m/%d %H:%M"),s)
    s=re.sub(r"<@(\d+)>",lambda m:SAMPLE_NAMES.get(int(m[1]),"メンバー"),s)
    s=re.sub(r"[\U00010000-\U0010ffff]","",s)
    return s.replace("**","").replace("## ","").replace("\x60","").strip()


def proof(key,result,art=None):
    from bot.images import font
    im=Image.new("RGB",(960,16000),NAVY)
    d=ImageDraw.Draw(im)
    y=16
    def line(value,size=48,tone=WHITE,bold=False):
        nonlocal y
        face=font(size,bold)
        for part in plain(value).splitlines():
            remaining=part.strip()
            if not remaining:
                y+=28
            while remaining:
                n=min(110,len(remaining))
                while n>1 and face.getlength(remaining[:n])>906:
                    n-=1
                text(d,26,y+size//2+5,remaining[:n],size,910,tone,bold)
                y+=size+19
                remaining=remaining[n:].strip()
    embed=result.get("embed")
    if embed:
        assert len(embed)<=6000 and len(embed.fields)<=25
        assert len(embed.title or "")<=256 and len(embed.description or "")<=4096
        assert all(len(f.name)<=256 and len(f.value)<=1024 for f in embed.fields)
    if embed and embed.title:
        line(embed.title,58,WHITE,True)
        y+=10
    if result.get("content"):
        line(result["content"],48,MINT)
    if embed and embed.description:
        line(embed.description)
    if embed:
        for field in embed.fields:
            y+=14
            line(field.name,43,ACCENT,True)
            line(field.value)
    if embed and embed.footer.text:
        line(embed.footer.text,42,DIM)
    if result.get("attachments"):
        raw=result["attachments"][0].fp
        raw.seek(0)
        art=Image.open(raw).convert("RGB")
    if art:
        art=art.resize((960,round(art.height*960/art.width)),Image.Resampling.LANCZOS)
        im.paste(art,(0,y+8))
        y+=art.height+32
    v=result.get("view")
    if v:
        components=v.to_components()
        assert len(components)<=5
        for row in components:
            assert sum(1 if b["type"]==2 else 5 for b in row["components"])<=5
            for component in row["components"]:
                assert len(component.get("custom_id",""))<=100
                assert len(component.get("options",[]))<=25
                assert len(component.get("label",""))<=80
            buttons=row["components"]
            # Simulate narrow wrapping, without changing Discord's actual row definitions.
            x=20
            for b in buttons:
                drop=b["type"]!=2
                name=b.get("label") or b.get("placeholder") or "選択"
                color="#395B78" if b.get("style")==1 else "#673849" if b.get("style")==4 else "#23334A"
                width=920 if drop else min(920,max(154,int(font(43,True).getlength(name))+60))
                if x+width>940:
                    y+=110
                    x=20
                d.rounded_rectangle((x,y,x+width,y+94),14,color)
                text(d,x+width//2,y+46,name+("    ▾" if drop else ""),43,width-22,
                     "#B6C3D6" if b.get("disabled") else WHITE,True,"mm")
                x+=width+14
            y+=110
    assert y<15950
    im.crop((0,0,960,y+16)).save(OUT/(key+".png"))


async def main():
    OUT.mkdir(exist_ok=True,parents=True)
    (OUT/"mobile").mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory() as folder:
        path=Path(folder)
        async with Bot(Config("offline",12,"Hibiki",path,path)) as bot:
            await bot.load_modules()
            bot._connection.user=NS(id=88)
            user=NS(id=44,display_name="星野 凪")
            i=NS(client=bot,guild_id=12,user=user,permissions=discord.Permissions.all(),
                 response=AsyncMock(),edit_original_response=AsyncMock())
            i.response.is_done=lambda:False
            await bot.get_cog("Currency").bank.grant(44,4820,"test","sample")
            await bot.get_cog("ActivityStats").ledger.visibility(44,True)
            s=bot.get_cog("Panels").records
            await s.tx(lambda c:c.execute("INSERT INTO xp_scores VALUES('12','44','','3000')"))
            for member,xp in [(45,9600),(46,1500),(47,600),(48,600)]:
                await bot.get_cog("ActivityStats").ledger.visibility(member,True)
                await s.tx(lambda c:c.execute("INSERT INTO xp_scores VALUES('12',?,'',?)",(str(member),str(xp))))
            from bot.shop.store import own,stamp
            from bot.missions.store import increment
            items=(await bot.get_cog("Items").store.data(44))[0]
            chosen=[x for x in items.values() if x.shop=="regular" and x.on_sale(stamp())][:6]

            def seed(c):
                for x in chosen[:3]:
                    own(c,"12","44",x.code,stamp(),"regular")
                increment(c,"12","44",stamp(),"valid_message",6)
            await s.tx(seed)
            e,v,_=await render(bot,Spec.new("all"))
            proof("main",dict(embed=e,view=v),banner())
            for key in [*NAMES,"edit"]:
                if key=="rank":
                    i.guild=NS(get_member=lambda ident:NS(display_name=SAMPLE_NAMES[ident]))
                await open_private(i,key)
                if key=="rank":
                    del i.guild
                proof(key,i.edit_original_response.await_args.kwargs)
            for cmd in ("help","ping"):
                action=bot.tree.get_command(cmd,guild=bot.target)
                await action.callback(action.binding,i)
                proof(cmd,(i.response.send_message if cmd=="ping" else i.edit_original_response).await_args.kwargs)
            from bot.extensions.core import Settings,preferences,CATEGORIES
            from dataclasses import replace
            from bot.panels import dashboard
            from bot.missions.views import Missions
            from bot.shop.views import Browser
            for period in ("week","month"):
                missions=Missions(44)
                missions.kind=period
                await missions.render(i)
                proof("mission-"+period,i.edit_original_response.await_args.kwargs)
            browser=Browser(44,"shop")
            browser.path=("shop",None,None)
            await browser.show(i)
            store=bot.get_cog("Profiles").store
            for mode in ("compact","text","detail"):
                await store.update(44,await store.preferences(44),{"list_mode":mode})
                await browser.show(i)
                if mode!="detail":
                    proof("shop-"+mode,i.edit_original_response.await_args.kwargs)
            await browser.detail(i,chosen[0].code)
            detail=i.edit_original_response.await_args.kwargs
            proof("shop-detail",detail)
            await detail["view"].children[1].callback(i)
            proof("shop-confirm",i.edit_original_response.await_args.kwargs)
            with patch.object(bot,"is_ready",return_value=True):
                await open_private(i,"admin")
                proof("admin-normal",i.edit_original_response.await_args.kwargs)
                with patch.object(bot.db,"healthy",AsyncMock(return_value=False)):
                    await open_private(i,"admin")
                    proof("admin-error",i.edit_original_response.await_args.kwargs)
                demo=replace(Spec.new("rank"),channel=14,message=50,public=True,state="権限不足",revision=1)
                await s.put(demo)
                await open_private(i,"admin")
                proof("admin-warning",i.edit_original_response.await_args.kwargs)
                await dashboard(i)
                proof("admin-repair",i.edit_original_response.await_args.kwargs)
                await s.remove(demo)
            for key in CATEGORIES:
                proof("settings-"+key,dict(embed=await preferences(bot,False,44,key),view=Settings(44,key)))
            from bot.panels import editor
            await editor(i,Spec.new("all"))
            proof("admin-panel-editor",i.edit_original_response.await_args.kwargs)
            for key in ADMIN:
                i.edit_original_response.reset_mock()
                i.response.edit_message.reset_mock()
                await route(i,key)
                result=(i.edit_original_response.await_args or i.response.edit_message.await_args).kwargs
                proof("admin-"+key,result)


    compare([(name,360) for name in ("shop","shop-compact","shop-text")],OUT/"shop-columns.png")
    for path in OUT.glob("*.png"):
        if path.stem!="shop-columns":
            compare([(path.stem,w) for w in WIDTHS],OUT/"mobile"/path.name)


if __name__=="__main__":
    asyncio.run(main())
