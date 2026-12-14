"""Hibiki / 星の航路 • deterministic originals, no remote URLs or fonts."""
from PIL import Image,ImageDraw,ImageColor
import math,random,tempfile
from pathlib import Path
from copy import deepcopy
from datetime import datetime
from bot.activity.model import JST
from bot.shop.model import VALUES

PALETTE=[("#78e2d0","#346288"),("#f3b294","#a15088"),("#a1cafc","#4251ae"),("#dec1ff","#714b9d"),
         ("#f4dc91","#956030"),("#fc94be","#8a3268"),("#b4e9a0","#357970"),("#a2edff","#5067a9")]
SETS=[
("outfit","旅人のケープ 海風のスカーフ 薄明の肩章 宵星の外套 天球の首飾り 星詠みの礼装",[2200,3600,6200,10500,17800,29800],[0,1,2,3,4,4],"アバターの襟元を飾る衣装"),
("background","朝凪の湖 珊瑚の入江 白夜の稜線 菫の夕空 黄金の岬 桃色の月 星砂の丘 銀河の海",[1100,1400,1700,2000,4500,7400,10200,14500],[0,0,1,1,2,3,3,4],"遠い水平線を望む背景"),
("frame","海図の縁 暁の窓 紺碧の羅針盤 藤の軌道 太陽の門 流星の冠",[2100,2800,3600,6200,9700,14800],[0,1,2,3,3,4],"星図を刻んだフレーム"),
("theme","潮騒 杏灯り 空色 夜菫 琥珀 紅霞",[2600,3300,4200,5000,8400,12400],[0,1,1,2,3,4],"カードの配色テーマ"),
("collection","珪砂の粒 夕潮の雫 星屑の欠片 雲母の葉 月長石 夢見の鍵 翡翠の羽 氷河の針 潮の結晶 日輪の核 水鏡の星 紫苑の雫 星雲の心臓 永遠の灯",[500,600,720,1000,1300,1650,2200,3200,5200,7500,12000,19000,32000,58000],[0,0,0,1,1,1,1,2,2,2,3,3,4,5],"航海で見つかる収集品"),
("prestige","一巡の勲章 三巡の星環 五巡の天鏡 十巡の燈台 二十五巡の極星",[16000,26000,38500,56000,89000],[2,3,3,4,5],"転生を記念する徽章"),
("season","春待ちの雪 花暦の印 夏至の光 秋霜の月 冬至の星",[6400,8200,10900,13600,16200],[2,2,3,3,4],"期間限定の記念章")]
def art(kind,i):
    light,deep=PALETTE[(i+(3 if kind=='season' else 0))%8]
    wide=kind in ('background','theme','frame')
    W,H=(960,480) if wide else (480,480)
    im=Image.new('RGBA',(W,H))
    d=ImageDraw.Draw(im)
    rng=random.Random(104+i)
    white="#fff8dc"
    def star(x,y,r,c=white,n=4):
        d.polygon([(x+math.cos(j*math.pi/n)*r*(1 if j%2==0 else .29),y+math.sin(j*math.pi/n)*r*(1 if j%2==0 else .29)) for j in range(n*2)],fill=c)
    if kind in ('theme','background'):
        a=ImageColor.getrgb(deep);b=ImageColor.getrgb(light)
        for y in range(H):
            t=(y/H)**.7
            d.line((0,y,W,y),tuple(round(x*(1-t)+v*t) for x,v in zip(a,b)))
        x=235+i*67;y=145+i%3*22
        for j in range(54):
            star(rng.randrange(W),rng.randrange(235),rng.randrange(2,7))
        d.ellipse((x-76,y-76,x+76,y+76),white)
        if i%2:d.ellipse((x-51,y-92,x+95,y+54),deep)
        for j in range(3):
            pts=[(k,280+43*j+int(48*math.sin(k/118+i+j*1.5)+20*math.sin(k/44+j))) for k in range(0,W+10,8)]
            d.polygon(pts+[(W,H),(0,H)],fill=[deep,'#303757','#161f38'][j])
        if kind=="theme":
            d.rectangle((0,442,W,480),light)
            for j,c in enumerate((deep,white,'#17243b')):d.rectangle((W-120*(j+1),442,W-120*j,480),c)
    elif kind=='frame':
        for margin,col,width in [(6,deep,12),(15,light,5),(23,white,2)]:
            d.rounded_rectangle((margin,margin,W-margin-1,H-margin-1),20+4*i,outline=col,width=width)
        for x in (36,W-36):
            for y in (36,H-36):
                d.ellipse((x-28,y-28,x+28,y+28),deep,light,4)
                star(x,y,24,white,4+i%3)
        for x in range(390,580,36):star(x,18,13 if x==462 else 6,white)
    elif kind=='outfit':
        # Transparent collar aligns with the lower third of a circular avatar.
        for flip in (-1,1):
            span=214-10*(i%3)
            pts=[(240+flip*x,y) for x,y in [(0,422),(151,338-8*i),(span,349),(178,410),(201,461),(63,458),(0,438)]]
            d.polygon(pts,deep,light,6)
            d.line(pts[1:4],white,5)
            for n in range(1+i%3):star(240+flip*(87+n*36),421-n*13,13,light)
        d.ellipse((194,366,286,458),deep,white,5)
        star(240,412,36,light,4+i%3)
    else:
        sides=4+i%5
        if kind!='collection':
            d.ellipse((47,47,433,433),deep,white,8)
            d.ellipse((66,66,414,414),'#17243b',light,4)
            for j in range(12):
                star(240+158*math.cos(j*math.pi/6),240+158*math.sin(j*math.pi/6),9,light)
        radius=158 if kind=='collection' else 121
        points=[(240+radius*math.sin(j*2*math.pi/sides),240-radius*math.cos(j*2*math.pi/sides)) for j in range(sides)]
        for j,a in enumerate(points):
            d.polygon([a,points[(j+1)%sides],(210,253)],[deep,light,'#526181'][j%3],white,3)
        star(230,222,66,white,4+i%3)
        for x,y,r in [(62,130,27),(413,95,32),(398,377,21)]:star(x,y,r,light)
    return im

def add(ws,month):
    start=datetime.strptime(month,"%Y-%m").replace(tzinfo=JST)
    end=start.replace(year=start.year+int(start.month==12),month=start.month%12+1)
    data=deepcopy(ws.data)
    if any(x["code"].startswith("voyage_") for x in data["items"]):
        raise ValueError("星の航路はすでに登録されています。")
    with tempfile.TemporaryDirectory() as tmp:
        for kind,names,prices,tiers,desc in SETS:
            for i,(name,price,tier) in enumerate(zip(names.split(),prices,tiers,strict=True)):
                code=f"voyage_{kind}_{i+1:02}"
                png=Path(tmp)/(code+".png")
                art(kind,i).save(png)
                drop=kind=="collection"
                shop="none" if drop and i>=10 else "daily" if i in (1,3) and kind not in ("season","prestige") else "regular"
                if kind=="season":
                    shop="limited";data["events"][code]=dict(start=int(start.timestamp()),end=int(end.timestamp()))
                prestige=[1,3,5,10,25][i] if kind=="prestige" else 0
                level=1 if drop or prestige or kind=="season" else [1,5,15,25,45,60,75,90][i]
                data["items"].append(dict(code=code,name=name,description=f"{desc}「{name}」。星の航路シリーズ。",icon="✦",
                    asset=ws.register(png),category=kind,rarity=tier,price=price,salvage=VALUES[tier],
                    shop=shop,discount=0,prestige=prestige,level=level,selling=shop!="none",recyclable=True,
                    droppable=drop,retired=False))
    ws.replace(data)

