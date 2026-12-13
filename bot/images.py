import io
import os
from functools import lru_cache
from pathlib import Path

from PIL import ImageFont


def font_path():
    paths = [os.getenv("STATS_FONT"), "C:/Windows/Fonts/meiryo.ttc",
             "C:/Windows/Fonts/YuGothM.ttc",
             "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
             "/usr/share/fonts/opentype/ipafont-gothic/ipag.ttf"]
    return next((path for path in paths if path and Path(path).is_file()), None)


@lru_cache(maxsize=48)
def font(size,bold=False):
    regular = font_path()
    candidates = ["C:/Windows/Fonts/meiryob.ttc","/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc"] if bold else []
    for path in [*candidates,regular,"C:/Windows/Fonts/meiryo.ttc",
                 "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc","DejaVuSans.ttf"]:
        if path:
            try:
                return ImageFont.truetype(path,size,index=0)
            except OSError:
                pass
    return ImageFont.load_default(size)


def png(image):
    out = io.BytesIO()
    image.save(out, format="PNG")
    out.seek(0)
    return out
