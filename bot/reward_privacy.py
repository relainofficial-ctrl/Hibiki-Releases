"""Keep the existing privacy floor for reward summaries."""
from collections import defaultdict
class Guard:
    def __init__(self,c,g,k):
        self.k=k
        self.public=set()
        self.money=set()
        for m,coins in c.execute("""SELECT u.user_id,p.public FROM users u
            LEFT JOIN coin_preferences p ON p.guild=u.guild_id AND p.member=u.user_id
            LEFT JOIN season_preferences s ON s.guild=u.guild_id AND s.member=u.user_id
            WHERE u.guild_id=? AND u.stats_public=1 AND coalesce(s.participating,1)=1""",(g,)):
            self.public.add(m)
            if coins:
                self.money.add(m)

    def ok(self,people,money=False):
        ids=set(people)
        hidden=len(ids-(self.money if money else self.public))
        return len(ids)>=self.k and (hidden==0 or hidden>=self.k)




async def groups(i,query,args=(),money=False):
    from bot.economy.store import Economy
    store=getattr(i.client.get_cog("BotHealth"),"store",None)
    if not isinstance(store,Economy):
        return set()
    g=store.guild
    def read(c):
        minimum=c.execute("SELECT coalesce((SELECT minimum FROM analytics_config WHERE guild=?),5)",(g,)).fetchone()[0]
        guard=Guard(c,g,minimum)
        cohorts=defaultdict(set)
        for member,group in c.execute(query,(g,*args)):
            cohorts[group].add(member)
        return {k for k,members in cohorts.items() if guard.ok(members,money)}
    return await store.read_snapshot(read)


async def cash_groups(i):
    return await groups(i,"""WITH entries AS (SELECT * FROM coin_daily WHERE guild=? AND amount!='0')
        SELECT member,'balance' FROM entries UNION ALL
        SELECT member,direction FROM entries UNION ALL
        SELECT member,direction||source FROM entries UNION ALL
        SELECT member,day FROM entries WHERE direction='credit' UNION ALL
        SELECT member,substr(day,1,7) FROM entries WHERE direction='credit'""",money=True)
