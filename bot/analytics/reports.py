import asyncio
from datetime import datetime,timezone
import discord
from bot.activity.model import period_start
from .metrics import fmt
from .periods import Window

KINDS={"week":"週次","month":"月次"}


def secure(channel,guild):
    if (not channel or channel.guild.id!=guild.id or channel.type!=discord.ChannelType.text
            or not guild.chunked or not guild.me or channel.permissions_for(guild.default_role).view_channel):
        return False
    p=channel.permissions_for(guild.me)
    if not (p.send_messages and p.view_channel and p.embed_links and p.read_message_history):
        return False
    if any(channel.permissions_for(role).view_channel and not role.permissions.administrator
           and not (role.is_bot_managed() and role.tags.bot_id==guild.me.id)
           for role in getattr(guild,"roles",())):
        return False
    for target,over in channel.overwrites.items():
        if over.view_channel and target.id!=guild.me.id:
            rights=getattr(target,"guild_permissions",getattr(target,"permissions",None))
            if getattr(target,"is_bot_managed",lambda:False)() and target.tags.bot_id==guild.me.id:
                continue
            if not rights or not rights.administrator:
                return False
    return all(m.id==guild.me.id or m.guild_permissions.administrator or not channel.permissions_for(m).view_channel
               for m in guild.members)


def overview(report):
    return "\n".join(f"{key}　**{fmt(*pair)}**　{report.changes.get(('overview',key),'')}"
                     for key,pair in report.sections["overview"].items())


class Reports:
    def __init__(self,store):
        self.store=store
        self.lock=asyncio.Lock()

    async def reserve(self,now):
        g=self.store.guild
        def write(c):
            for kind,ch,minute,since in c.execute(
                    "SELECT kind,channel,minute,effective FROM report_config WHERE guild=? AND enabled=1",(g,)):
                end=period_start(kind,now)
                while end+minute*60>=since and end>0:
                    start=period_start(kind,end-1)
                    due=end+minute*60
                    if due<=now:
                        saved=c.execute("""INSERT OR IGNORE INTO report_history(guild,kind,period,due,destination,state)
                            VALUES(?,?,?,?,?,'pending')""",(g,kind,start,due,ch))
                        if not saved.rowcount:
                            break
                    end=start
            row=c.execute("""SELECT h.kind,h.period,due,destination,attempts FROM report_history h
                JOIN report_config r USING(guild,kind) WHERE h.guild=? AND r.enabled=1 AND destination=r.channel
                AND h.due>=r.effective AND state IN ('pending','retry','sending') AND retry<=?
                ORDER BY due LIMIT 1""",(g,now)).fetchone()
            if row:
                c.execute("""UPDATE report_history SET state='sending',retry=?,attempts=attempts+1
                    WHERE guild=? AND kind=? AND period=?""",(now+600,g,*row[:2]))
            return row
        return await self.store.tx(write)

    async def tick(self,guild,now):
        async with self.lock:
            job=await self.reserve(now)
            if not job:
                return
            kind,start,due,ch,attempt=job
            marker=f"report • {kind} • {start}"
            state,mid,error,retry="sent",None,None,0
            try:
                channel=guild.get_channel(int(ch))
                if not secure(channel,guild):
                    raise PermissionError
                if attempt:
                    async for msg in channel.history(limit=None,after=datetime.fromtimestamp(due-1,timezone.utc)):
                        if msg.author.id==guild.me.id and any(e.footer.text==marker for e in msg.embeds):
                            mid=str(msg.id)
                            break
                if not mid:
                    report=await self.store.analyze(Window(start,period_start(kind,due)))
                    embed=discord.Embed(title=KINDS[kind]+"レポート",description=report.window.label+
                        "   /   前期間比\n\n"+overview(report),colour=0x5266CF).set_footer(text=marker)
                    on,target,_,_= (await self.store.config())[2][kind]
                    if not on or target!=ch or not secure(guild.get_channel(int(ch)),guild):
                        raise PermissionError
                    mid=str((await channel.send(embed=embed,allowed_mentions=discord.AllowedMentions.none())).id)
            except Exception as exc:
                state,error,retry="retry",type(exc).__name__,now+min(3600,60*2**min(attempt,6))
                await self.store.log("report",error)
            await self.store.tx(lambda c:c.execute("""UPDATE report_history SET state=?,message=?,error=?,retry=?
                WHERE guild=? AND kind=? AND period=? AND attempts=? AND state='sending'""",
                (state,mid,error,retry,self.store.guild,kind,start,attempt+1)).rowcount)
            return state
