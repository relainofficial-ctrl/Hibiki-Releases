from math import cos,sin,pi
from random import Random

from PIL import Image,ImageColor,ImageDraw

from bot.images import font,png
from bot.shop.art import mix,poly,gradient


def art(kind,number,color,variant):
    """Original monthly designs. Only the encoded PNG is used once registered."""
    hue = ImageColor.getrgb(color)
    pale = mix(hue,(255,255,255),.48)
    dusk = mix(hue,(6,13,32),.78)
    rng = Random(f"{number}:{variant}")
    mark = f"S{number:02}"
    if kind=="collection":
        im = Image.new("RGBA",(360,360))
        d = ImageDraw.Draw(im)
        sides = 6+(number+sum(map(ord,variant)))%5
        for r,col in [(160,hue),(153,dusk),(135,pale),(132,dusk)]:
            d.polygon(poly(180,180,r,sides),col)
        for j in range(12):
            x,y = 180+104*sin(j*pi/6),180+104*cos(j*pi/6)
            d.polygon(poly(x,y,8 if j%3==0 else 4,4),hue)
        d.text((180,180),mark,font=font(48,True),anchor="mm",fill=pale)
        d.text((180,229),{"p10":"TOP 10","a0":"ENTRY","a5":"NOVA"}.get(variant,variant.upper()),
               font=font(16,True),anchor="mm",fill=hue)
    elif kind=="frame":
        im = Image.new("RGBA",(900,450))
        d = ImageDraw.Draw(im)
        for inset,col,w in [(6,dusk,12),(10,hue,6),(22,pale,2)]:
            d.rounded_rectangle((inset,inset,899-inset,449-inset),30,outline=col,width=w)
        for x in (42,858):
            for y in (42,408):
                d.polygon(poly(x,y,38,4),hue)
                d.polygon(poly(x,y,29,4),dusk)
                d.polygon(poly(x,y,17,4),pale)
        d.rounded_rectangle((245,1,655,64),18,dusk,outline=hue,width=2)
        inscription = {"p1":"GOLD","p2":"SILVER","p3":"BRONZE","p10":"TOP 10","shop2":"LUNA"}
        d.text((450,32),mark+" "+inscription.get(variant,"AURORA"),fill=pale,anchor="mm",font=font(40,True))
    else:
        im = gradient(900,450,dusk,hue)
        d = ImageDraw.Draw(im)
        for _ in range(130):
            x,y = rng.randrange(900),rng.randrange(320)
            d.ellipse((x,y,x+2,y+2),pale)
        cx = 535+rng.randint(-65,95)
        for r in [95,115,143]:
            d.ellipse((cx-r,166-r,cx+r,166+r),outline=pale,width=1)
        d.ellipse((cx-75,91,cx+75,241),pale)
        for j in range(4):
            points = [(x,260+47*j+42*cos(x/(52+number%13)+j)+rng.randrange(17)) for x in range(0,920,10)]
            d.polygon(points+[(910,450),(0,450)],mix(dusk,hue,.59-.17*j))
        if kind=="theme":
            for j,tint in enumerate((dusk,pale,hue)):
                d.rounded_rectangle((244+j*145,104,372+j*145,346),36,tint)
        d.text((846,394),mark,font=font(42,True),anchor="rm",fill=pale)
    return png(im).getvalue()
