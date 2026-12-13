"""Build the original geometric PNG set offline with python -m bot.shop.art."""
from math import cos, sin, pi
from random import Random
from pathlib import Path

from PIL import Image, ImageDraw, ImageColor

from .model import ASSETS, COLORS

PALETTES = [("#101533", "#7763BC", "#FFB8AA"), ("#053142", "#169684", "#ADFFD5"),
            ("#451934", "#EE7549", "#FFEBA1"), ("#1B1142", "#8A40D4", "#FABEFF"),
            ("#071E47", "#328AC7", "#B6F4FF"), ("#370E39", "#D73D64", "#FFC494")]


def mix(a, b, t):
    return tuple(round(x*(1-t)+y*t) for x,y in zip(a,b))


def poly(x, y, r, sides, offset=0):
    return [(x+r*sin(2*pi*k/sides+offset), y-r*cos(2*pi*k/sides+offset)) for k in range(sides)]


def gradient(width, height, a, b):
    im = Image.new("RGB", (1, height))
    im.putdata([mix(a,b,y/(height-1)) for y in range(height)])
    return im.resize((width, height))


def scenery(i, category):
    a,b,c = map(ImageColor.getrgb, PALETTES[i])
    w,h = 1200,600
    im = gradient(w,h,a,b)
    d = ImageDraw.Draw(im)
    rng = Random(300+i)
    for _ in range(130):
        x,y = rng.randrange(w), rng.randrange(400)
        size = rng.choice([1,1,2,3])
        d.ellipse((x-size,y-size,x+size,y+size), mix(b,c,rng.random()))
    x,y = 250+i*129, 220+int(38*cos(i))
    for radius in range(130,205,26):
        d.ellipse((x-radius,y-radius,x+radius,y+radius), outline=mix(b,c,.45), width=2)
    d.ellipse((x-112,y-112,x+112,y+112), c)
    for k in range(4):
        points = [(j,335+65*k+65*sin(j/(85+i*12)+k+i)+rng.randint(-35,35)) for j in range(0,1260,60)]
        d.polygon([(0,h),*points,(w,h)],mix(a,b,.72-.21*k))
    if category == "theme":
        d.rounded_rectangle((74,75,1126,525),42,fill=a,outline=c,width=3)
        d.polygon(poly(258,300,126,5+i),b)
        d.polygon(poly(258,300,84,5+i,pi/5),c)
        for k,tint in enumerate([c,mix(b,c,.55),b,mix(a,b,.55)]):
            d.rounded_rectangle((456+155*k,155,586+155*k,445),50,fill=tint)
    if category == "frame":
        im = Image.new("RGBA",(w,h))
        d = ImageDraw.Draw(im)
        d.rounded_rectangle((8,8,w-9,h-9),52,outline=b,width=14)
        d.rounded_rectangle((32,32,w-33,h-33),34,outline=c,width=3)
        for x in (65,w-65):
            for y in (65,h-65):
                d.polygon(poly(x,y,53,4+i),a,outline=c,width=5)
                d.polygon(poly(x,y,32,4+i,pi/4),b)
                d.polygon(poly(x,y,16,4),c)
        for y in (24,h-24):
            for j in range(-i-1,i+2):
                d.polygon(poly(w/2+j*40,y,22 if j==0 else 11,4), c)
    return im.resize((900,450),Image.Resampling.LANCZOS)


def jewel(i):
    n = 3+i%6
    color = ImageColor.getrgb("#%06x"%COLORS[(i//3)%6]) if i < 18 else [(255,194,70),(152,124,255),(89,204,255)][i-18]
    pale,deep = mix(color,(255,255,255),.74), mix(color,(9,13,55),.63)
    im = Image.new("RGBA",(720,720))
    d = ImageDraw.Draw(im)
    for r in (272,300):
        d.arc((360-r,360-r,360+r,360+r),i*20,i*20+245,fill=color,width=5)
    for x,y in poly(360,360,299,5+i%8):
        d.polygon(poly(x,y,15,4),pale)
    outer = poly(360,360,235,n,pi*(i%3)/6)
    inner = poly(360,360,128,n,pi*(i%3)/6+pi/n)
    for j in range(n):
        d.polygon([outer[j-1],inner[j-1],outer[j]], mix(deep,pale,j/n),outline=pale,width=2)
        d.polygon([inner[j-1],outer[j],inner[j]],mix(color,deep,(j%3)*.36))
        d.polygon([inner[j-1],(360,360),inner[j]],mix(color,pale,j/n))
    d.polygon(poly(360,360,70,4+i%4),deep)
    d.polygon(poly(360,360,39,4),pale)
    return im.resize((360,360),Image.Resampling.LANCZOS)


def build():
    ASSETS.mkdir(exist_ok=True)
    sheet = Image.new("RGB",(1200,840),"#111728")
    for j,kind in enumerate(("background","frame","theme")):
        for i in range(6):
            art = scenery(i,kind)
            art.save(ASSETS/f"{kind}_{i+1}.png")
            tile = art.resize((180,90),Image.Resampling.LANCZOS)
            sheet.paste(tile,(10+i*200,14+j*112),tile if tile.mode=="RGBA" else None)
    names = [f"gem_{i+1:02}" for i in range(18)]+["ascend","solstice","festival"]
    for i,name in enumerate(names):
        art = jewel(i)
        art.save(ASSETS/f"{name}.png")
        tile = art.resize((146,146),Image.Resampling.LANCZOS)
        sheet.paste(tile,(14+170*(i%7),350+160*(i//7)),tile)
    sheet.save(Path("docs")/"shop-preview.png")


if __name__ == "__main__":
    build()
