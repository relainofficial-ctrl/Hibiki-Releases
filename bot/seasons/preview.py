"""Offline season design proofs with fictional users and real generated goods."""
import io
from pathlib import Path
from PIL import Image,ImageDraw

from bot.profile.cards import canvas,label,panel,encode,WHITE,MUTED
from .art import art
from .model import PALETTE,defaults

ACCENT = PALETTE[11]
GOLD,SILVER,BRONZE = "#FFD472","#BCCFE0","#E8A778"


def tile(im,box,kind,tag,color=ACCENT):
    piece = Image.open(io.BytesIO(art(kind,12,color,tag))).convert("RGBA")
    x,y,w,h = box
    piece = piece.resize((w,h),Image.Resampling.LANCZOS)
    im.paste(piece,(x,y),piece)


def page(en,ja,subtitle):
    im,_ = canvas(dict(color=ACCENT,background="background_5"))
    d = ImageDraw.Draw(im)
    label(d,92,78,"HIBIKI     /     "+en,24,ACCENT,800,True)
    label(d,1500,78,"2028    /    12",24,WHITE,320,True,"rm")
    label(d,88,164,ja,52,WHITE,1200,True)
    label(d,94,239,subtitle,25,MUTED)
    return im,d


def save(im,key):
    Path("docs/season"+key+"-preview.png").write_bytes(encode(im))


def build():
    im,d = page("SEASON  12","雪明り","開催中     2028年12月1日  〜  12月31日     /     日本時間")
    panel(d,(90,310,906,795))
    label(d,143,380,"シーズン経験値",25,ACCENT)
    label(d,139,479,"48,750 XP",72,WHITE,700,True)
    label(d,147,578,"次の報酬    シーズンマスターまで 11,250 XP",25,MUTED)
    d.rounded_rectangle((145,620,847,642),11,"#334861")
    d.rounded_rectangle((145,620,714,642),11,ACCENT)
    label(d,146,721,"有効活動 18 日    /    入賞条件達成",27,WHITE,720,True)
    panel(d,(935,310,1510,795))
    tile(im,(1093,338,260,260),"collection","p10")
    label(d,1223,639,"公開 XP 順位",24,MUTED,340,True,"mm")
    label(d,1223,712,"4 位",50,ACCENT,340,True,"mm")
    save(im,"")
    im,d = page("RANKING","シーズン XP","S12   雪明り     /     開催中     ・     公開ランキング")
    for n,(name,xp) in enumerate(zip(["Kohaku","朝凪","Sora","澪  /  Mio","Tsumugi"],
                                    ["72,800","64,240","53,100","48,750","43,900"])):
        y = 304+98*n
        d.rounded_rectangle((90,y,1510,y+84),21,"#25415A" if n==3 else "#182338")
        hue = [GOLD,SILVER,BRONZE,ACCENT,MUTED][n]
        label(d,140,y+42,f"0{n+1}",32,hue,130,True)
        label(d,276,y+42,name,29,WHITE,630,True)
        if n==3:
            label(d,940,y+42,"あなた",24,ACCENT)
        label(d,1448,y+42,xp+" XP",30,hue,390,True,"rm")
    label(d,104,837,"上位との差   4,350 XP       /       前回確定   6 位",24,ACCENT)
    save(im,"-ranking")
    im,d = page("REWARDS","到達報酬","累計 48,750 XP     /     4 段階達成     ・     確定後に自動配布")
    cfg = defaults()
    for n,(goal,kind) in enumerate(zip(cfg["goals"],cfg["items"])):
        x,y = 90+n%3*480,308+n//3*255
        panel(d,(x,y,x+456,y+228))
        label(d,x+26,y+44,f"{goal:,} XP",26,ACCENT if n<4 else MUTED,270,True)
        label(d,x+425,y+44,"到達" if n<4 else "未達",20,WHITE if n<4 else MUTED,90,False,"rm")
        if kind=="title":
            label(d,x+228,y+119,"S12   Master",33,GOLD,410,True,"mm")
        else:
            w = 108 if kind=="collection" else 190
            tile(im,(x+228-w//2,y+70,w,100),kind,"a"+str(n))
        label(d,x+228,y+193,["参加記念品","限定テーマ","限定背景","限定フレーム","シーズンマスター","特別コレクション"][n],
              22,WHITE,410,True,"mm")
    save(im,"-rewards")
    im,d = page("ARCHIVE","シーズン履歴","過去最高   2 位     /     入賞   3 回")
    for n,(month,name,status,rank) in enumerate([(12,"雪明り","開催中",4),(11,"紅葉","集計中",5),
            (10,"紫苑","確定済み",6),(9,"月影","確定済み",2),(8,"夕凪","確定済み",8)]):
        y = 304+n*104
        panel(d,(90,y,1510,y+88))
        label(d,140,y+44,f"S{month:02}",28,PALETTE[month-1],135,True)
        label(d,296,y+44,f"2028 / {month:02}     {name}",26,WHITE,620,True)
        label(d,922,y+44,status,23,ACCENT if n<2 else MUTED)
        label(d,1454,y+44,f"{rank} 位",30,WHITE,300,True,"rm")
    save(im,"-history")
    im,d = page("COLLECTION","シーズン限定コレクション","S12   雪明り     /     入賞記念フレームと月替わりの装飾")
    for n,tag in enumerate(["p1","p2","p3","shop0","shop1","shop2"]):
        x,y = 90+n%3*480,306+n//3*270
        panel(d,(x,y,x+455,y+245))
        hue = [GOLD,SILVER,BRONZE,ACCENT,ACCENT,ACCENT][n]
        tile(im,(x+68,y+22,320,160),["frame","frame","frame","background","theme","frame"][n],tag,hue)
        label(d,x+227,y+210,["1 位   Gold","2 位   Silver","3 位   Bronze","背景   8,000 C","テーマ   10,000 C","フレーム   12,000 C"][n],
              23,hue,424,True,"mm")
    save(im,"-collection")


if __name__=="__main__":
    build()
