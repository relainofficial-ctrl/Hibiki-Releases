"""Offline examples with fictional data. Run from the project root."""
from pathlib import Path
import io
from PIL import Image,ImageDraw

from bot.shop.model import COLORS,RARITIES
from bot.growth.badge import badge
from .cards import render,canvas,label,panel,encode,MUTED,WHITE
from .model import GROUPS,condition


def avatar():
    image = Image.new("RGB",(256,256),"#233253")
    d = ImageDraw.Draw(image)
    d.ellipse((55,27,209,181),"#FDD9AB")
    d.polygon([(0,172),(91,87),(132,133),(172,98),(256,170),(256,256),(0,256)],"#667EC4")
    d.polygon([(0,178),(77,143),(156,188),(256,132),(256,256),(0,256)],"#365889")
    d.polygon([(0,207),(87,237),(203,171),(256,194),(256,256),(0,256)],"#182B50")
    buf = io.BytesIO()
    image.save(buf,"PNG")
    return buf.getvalue()


BASE = dict(name="星野  凪",brand="Hibiki",season="2026-12",detail=False,color="#8BE4D1",
            background="",bio="夜の散歩と、静かな音楽。",title="Pathfinder",
            level=38,prestige=0,ratio=.68,remaining="次まで 162 XP",
            summary=[("累計経験値","9,860 XP"),("所持通貨","4,820 C"),("今季 / 累計 XP順位","12位 / 48位")])
CUSTOM = dict(BASE,name="澪  /  Mio",title="Archivist",theme="theme_2",background="background_2",
              frame="frame_2",jewel="gem_14",bio="星の標本を集めています。")


def sheet(titles=False):
    im,accent = canvas(dict(color="#8BE4D1",background="background_5"))
    d = ImageDraw.Draw(im)
    label(d,104,98,"HIBIKI   /   "+("TITLES" if titles else "ACHIEVEMENTS"),24,accent,900,True)
    label(d,102,178,"称号コレクション" if titles else "メッセージ活動",52,WHITE,980,True)
    label(d,1480,176,"3 / 6    •    50%",34,WHITE,430,True,"rm")
    _,_,_,goals,names,ja = GROUPS[0]
    for n,(goal,name,jp) in enumerate(zip(goals,names.split("|"),ja.split())):
        x,y = 106+n%2*706,262+n//2*179
        panel(d,(x,y,x+680,y+157))
        color = f"#{COLORS[n]:06X}"
        icon = badge(n,92)
        im.paste(icon,(x+23,y+32),icon)
        label(d,x+140,y+45,name+"  /  "+jp if titles else condition("messages",goal),28,WHITE,390,True)
        label(d,x+644,y+46,("獲得済み" if titles else "達成済み") if n<3 else "未獲得" if titles else "進行中",
              21,accent if n<3 else MUTED,155,True,"rm")
        if titles:
            label(d,x+140,y+104,RARITIES[n],21,color,205,True)
            label(d,x+644,y+104,condition("messages",goal),22,MUTED,306,False,"rm")
        else:
            label(d,x+140,y+90,"称号   "+name,20,MUTED,300)
            label(d,x+644,y+90,f"{min(2460,goal):,} / {goal:,}",20,MUTED,260,False,"rm")
            d.rounded_rectangle((x+140,y+122,x+644,y+129),4,fill="#34425C")
            d.rounded_rectangle((x+140,y+122,x+140+int(504*min(1,2460/goal)),y+129),4,fill=accent)
    return encode(im)


def build():
    samples = {"default":BASE,"customized":CUSTOM,
        "prestige":dict(BASE,name="Haru Takahashi",background="background_3",frame="frame_3",
                        theme="theme_3",title="Ascendant",level=87,prestige=5,ratio=.81,
                        remaining="次まで 196 XP",summary=[("累計経験値","346,520 XP"),("所持通貨","32,400 C"),
                                                        ("今季 / 累計 XP順位","3位 / 5位")]),
        "private":dict(name="星野  凪",brand="Hibiki",season="2026-12",detail=False,color="#8BE4D1",
                       background="background_5",summary=[]),
        "detail":dict(CUSTOM,detail=True,metrics=[("有効メッセージ","2,460 件"),("VC参加時間","83 時間 24 分"),
             ("活動日数","54 日"),("コレクション収集率","59.0%"),("実績","21 / 50"),("お気に入り実績","発見種類数　20")])}
    for key,data in samples.items():
        Path(f"docs/profile-{key}.png").write_bytes(render(data,None if key=="private" else avatar()))
    for name in ("achievement","title"):
        Path(f"docs/{name}-preview.png").write_bytes(sheet(name=="title"))


if __name__=="__main__":
    build()
