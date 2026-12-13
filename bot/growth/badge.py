import colorsys
import io
import math

from PIL import Image, ImageDraw

from .model import number

METALS = (
    ("通常", 0x9EA9BA), ("Prestige I ・ ブロンズ", 0xE29B68),
    ("Prestige II ・ シルバー", 0xD6E3F2), ("Prestige III ・ ゴールド", 0xFFD565),
    ("Prestige IV ・ プラチナ", 0x91F0D2), ("Prestige V ・ ダイヤモンド", 0x76DAFF),
)


def style(cycle):
    if cycle < len(METALS):
        return METALS[cycle]
    rgb = colorsys.hsv_to_rgb(((cycle-6)*37+267) % 360 / 360, .53, 1)
    return "Prestige " + number(cycle), int.from_bytes(bytes(round(x*255) for x in rgb))


def badge(cycle, size=160):
    """Reusable transparent crest for embeds and future profile cards."""
    _, color = style(cycle)
    accent = "#" + f"{color:06x}"
    img = Image.new("RGBA", (480, 480))
    draw = ImageDraw.Draw(img)
    def ring(n, r, phase=0):
        return [(240+r*math.sin(phase+i*math.tau/n), 240-r*math.cos(phase+i*math.tau/n))
                for i in range(n)]
    sides = 6 if cycle < 6 else 6+(cycle//6)%5
    draw.polygon(ring(sides, 220), accent)
    draw.polygon(ring(sides, 197), "#151C31")
    draw.polygon(ring(sides, 177), outline=accent, width=4)
    if cycle >= 6:
        for x, y in ring(6+cycle%7, 139):
            if y < 352:
                draw.ellipse((x-7, y-7, x+7, y+7), accent)
    draw.polygon([(240, 124), (321, 226), (240, 340), (159, 226)], accent)
    draw.polygon([(240, 124), (240, 226), (159, 226)], "#F2F6FF")
    draw.polygon([(240, 226), (321, 226), (240, 340)], "#33415E")
    for i in range(min(5, cycle)):
        x = 240 + 27*(i-(min(5, cycle)-1)/2)
        draw.rounded_rectangle((x-8, 367, x+8, 382), 5, accent)
    return img.resize((size, size), Image.Resampling.LANCZOS)


def attachment(cycle):
    data = io.BytesIO()
    badge(cycle).save(data, format="PNG")
    data.seek(0)
    return data
