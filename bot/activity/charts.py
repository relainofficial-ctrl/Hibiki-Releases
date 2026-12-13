from datetime import timedelta

from PIL import Image, ImageDraw

from bot.images import font_path, font, png

from .model import local


def trend(stats, period):
    if period == "today":
        running = [0, 0]
        points = []
        for hour, pair in enumerate(stats["hourly"]):
            running = [a+b for a, b in zip(running, pair)]
            points.append(running if hour <= local(stats["now"]).hour else [0, 0])
        return list(range(24)), points
    series = stats["series"]
    today = local(stats["now"]).date()
    if period == "all":
        first = min(series, default=today.strftime("%Y-%m"))
        year, month = map(int, first.split("-"))
        keys = []
        while (year, month) <= (today.year, today.month):
            keys.append(f"{year:04}-{month:02}")
            year, month = year + (month == 12), month % 12 + 1
        labels = [k[2:].replace("-", "/") for k in keys]
    else:
        day = local(stats["start"]).date()
        keys = [(day + timedelta(days=i)).isoformat() for i in range((today-day).days + 1)]
        labels = [k[5:].replace("-", "/") for k in keys]
    return labels, [series.get(k, [0, 0]) for k in keys]


def chart(stats, period):
    path = font_path()
    image = Image.new("RGB", (1080, 556), "#0E1627")
    draw = ImageDraw.Draw(image)
    white, dim = "#F2F5FF", "#A4B1CB"
    colors = ["#99B6DE", "#84C6BE"]
    def text(x, y, s, size=19, color=dim, anchor="lm"):
        draw.text((x, y), str(s), font=font(size), fill=color, anchor=anchor)
    labels,points=trend(stats,period)
    for panel,(ticks,values) in enumerate(((labels,points),(list(range(24)),stats["hourly"]))):
        y=panel*278
        text(23,y+36,("本日の累計" if period=="today" else "活動推移") if not panel else "時間帯別",54,white)
        text(1055,y+36, f"{ticks[0]} 〜 {ticks[-1]}"+(" 時" if panel or period=="today" else ""),48,dim,"rm")
        step=660/len(ticks)
        for j,name in enumerate(("投稿","VC")):
            base=y+157+96*j
            high=max(p[j] for p in values)
            peak=f"{high:,}件" if not j else f"{high/60:,.0f}分"
            from bot.studio import text as fit
            fit(draw,24,base-32,name+" "+peak,48,350,colors[j],True)
            draw.line((390,base,1050,base),"#424E69",2)
            for k,point in enumerate(values):
                x=390+(k+.5)*step
                w=min(23,step*.34)
                if point[j]:
                    h=max(4,72*point[j]/high)
                    draw.rectangle((x-w,base-h,x+w,base),colors[j])
    return png(image)
