"""Apply the dashboard threshold on legacy management cards too."""
from collections import defaultdict
from .metrics import Guard


async def groups(i,query,args=(),money=False):
    from .store import Analytics
    store=getattr(i.client.get_cog("AnalyticsSystem"),"store",None)
    if not isinstance(store,Analytics):
        return set()
    g=store.guild
    def read(c):
        minimum=c.execute("SELECT minimum FROM analytics_config WHERE guild=?",(g,)).fetchone()[0]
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
