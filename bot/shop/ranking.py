from collections import defaultdict

from bot.activity.model import period_start
from .model import RANKS, CATEGORIES, RARITIES
from .store import stamp


def rates(items, owned):
    groups = defaultdict(list)
    for code, item in items.items():
        labels = ["全体", "限定" if item.limited else "常設", RARITIES[item.rarity], CATEGORIES[item.category]]
        if item.season:
            labels.append(item.season)
        for label in labels:
            groups[label].append(code in owned)
    return {key:(sum(group),len(group)) for key,group in groups.items()}


def display(metric, value):
    if metric == "collection":
        return f"{value:.2f}%"
    if metric.startswith("vc"):
        return f"{value//3600:,}時間{value//60%60:02}分{value%60:02}秒"
    return f"{value:,}件"


class Board:
    def __init__(self, store):
        self.store = store

    async def rank(self, user, metric, page=0, size=10, now=None):
        if metric not in RANKS:
            raise ValueError(metric)
        g = self.store.g
        args = [g]
        source = "activity_hours"
        aggregate = "SUM(active)" if metric.startswith("vc") else "SUM(eligible)"
        period = ""
        if metric.endswith("_month"):
            period = "AND hour_utc>=? AND hour_utc<=?"
            args.extend([period_start("month", stamp(now)), stamp(now)])
        if metric == "collection":
            source, aggregate = "discoveries", "count(*)"

        def read(c):
            rows = c.execute(f"""WITH scores AS (
                SELECT member,{aggregate} score FROM {source} JOIN users
                ON guild_id=guild AND user_id=member WHERE guild=? AND stats_public=1 {period}
                AND NOT EXISTS(SELECT 1 FROM season_preferences sp WHERE sp.guild=guild_id
                               AND sp.member=user_id AND sp.participating=0)
                GROUP BY member HAVING score>0), ranked AS (
                SELECT member,score,rank() OVER(ORDER BY score DESC) place,
                    row_number() OVER(ORDER BY score DESC,member) pos,count(*) OVER() n FROM scores)
                SELECT * FROM ranked WHERE member=? OR pos=1 OR pos BETWEEN ? AND ? ORDER BY pos""",
                (*args,str(user),page*size+1,(page+1)*size)).fetchall()
            base = c.execute("SELECT count(*) FROM item_master WHERE guild=?", (g,)).fetchone()[0]
            mine = next((r[2] for r in rows if r[0] == str(user)),None)
            entries = [(int(m),100*v/base if metric=="collection" else v,rank)
                       for m,v,rank,pos,_ in rows if page*size < pos <= (page+1)*size]
            return entries,mine,rows[0][4] if rows else 0
        return await self.store.read(read)
