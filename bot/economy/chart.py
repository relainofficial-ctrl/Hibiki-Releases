from datetime import date, timedelta

from PIL import Image, ImageDraw

from bot.images import font_path, font, png
from bot.growth.model import number


def graph(data):
    path = font_path()
    image = Image.new("RGB", (1024, 376), "#0E1627")
    d = ImageDraw.Draw(image)
    ink, secondary, mint = "#F5F7FF", "#B4C1DC", "#84C6BE"

    def label(x, y, text, size=20, color=secondary, anchor="lm"):
        d.text((x, y), text, font=font(size), fill=color, anchor=anchor)

    today = date.fromisoformat(data["day"])
    dates = [today-timedelta(days=n) for n in reversed(range(30))]
    values = [data["daily"][day.isoformat()] for day in dates]
    peak = max(values)
    from bot.studio import text
    text(d,32,42,"所持金",48,360,secondary)
    text(d,992,42,"30日間の獲得",48,550,secondary,False,"rm")
    text(d,32,119,number(data["wallet"].balance),70,472,ink,True)
    text(d,992,119,"+"+number(sum(values)),64,472,mint,True,"rm")
    d.line((44,295,978,295),fill="#465674",width=2)
    for index, (day, amount) in enumerate(zip(dates, values)):
        x = 62 + index * 31
        if amount:
            height = max(4, 106*amount//peak)
            d.rounded_rectangle((x-10,295-height,x+10,295),4,mint if index==29 else "#91A4FF")
        if index in (0,10,20,29):
            label(max(105,min(919,x)),336,day.strftime("%m/%d"),46,secondary,"mm")
    return png(image)
