"""Run offline with python -m bot.shop.simulate."""
import csv
from collections import Counter
from datetime import datetime
from pathlib import Path
from random import Random

from bot.activity.model import JST
from .drops import draw
from .model import RARITIES, initial, settings

MODELS = [("低活動",10,30,18080,46),("標準",30,120,23440,29),("高活動",60,240,29740,18)]
HEAD = ["モデル","日数","基本発行C","分解C","総発行C","購入数","消費C","残高C","期待個数",
        *["期待"+r for r in RARITIES],"試行獲得数",*["試行"+r for r in RARITIES],"重複率%","発見種","収集率%"]


def expected(chances,cap):
    dist = [1.0]+[0.0]*cap
    for chance in chances:
        p = chance/10000
        for n in range(cap,0,-1):
            dist[n] += p*(dist[n-1]-(dist[n] if n<cap else 0))
        if cap:
            dist[0] *= 1-p
    return sum(i*p for i,p in enumerate(dist))


def simulate(name,msg,vc,monthly,prestige):
    start = int(datetime(2026,6,1,tzinfo=JST).timestamp())
    items = {x.code:x for x in initial(start)}
    pools = [[x.code for x in items.values() if x.droppable and x.rarity==r] for r in range(6)]
    daily = [x.code for x in items.values() if x.shop=="daily"]
    rng = Random(707+msg)
    rotation = Random(707)
    cfg = settings()
    chances = [cfg["message"]]*msg+[cfg["voice"]]*(vc//10)
    mean = expected(chances,cfg["cap"])
    counts = Counter()
    found = set()
    recycled = spent = bought = duplicates = 0
    for day in range(1,366):
        now = start+(day-1)*86400
        income = monthly*day//30
        hits = 0
        for chance in chances:
            if hits == cfg["cap"]:
                break
            if rng.randrange(10000)<chance:
                hits += 1
                rarity,code = draw(rng,cfg["weights"],pools)
                counts[rarity] += 1
                if code in found:
                    duplicates += 1
                    recycled += items[code].salvage
                found.add(code)
        lineup = rotation.sample(daily,6)
        options = [x for x in items.values() if x.on_sale(now) and x.code not in found
                   and (x.shop!="daily" or x.code in lineup) and (not x.prestige or day>=prestige)]
        for x in sorted(options,key=lambda x:(x.ends or float("inf"),x.cost)):
            if x.cost<=income+recycled-spent:
                spent += x.cost
                bought += 1
                found.add(x.code)
        if day in (30,90,365):
            yield [name,day,income,recycled,income+recycled,bought,spent,income+recycled-spent,
                   round(mean*day,3),*[round(mean*day*w/10000,4) for w in cfg["weights"]],
                   counts.total(),*[counts[r] for r in range(6)],
                   round(100*duplicates/max(counts.total(),1),1),len(found),round(100*len(found)/len(items),1)]


if __name__ == "__main__":
    with Path("docs/shop-simulation.csv").open("w",encoding="utf-8-sig",newline="") as f:
        writer = csv.writer(f,lineterminator="\n")
        writer.writerow(HEAD)
        for model in MODELS:
            writer.writerows(simulate(*model))
