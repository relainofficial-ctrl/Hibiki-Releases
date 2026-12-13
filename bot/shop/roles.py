import asyncio
from dataclasses import replace

import discord

from .store import catalogue, persist, snapshot, stamp, version


def manageable(guild, role):
    me = guild.me
    return bool(role and me and me.guild_permissions.manage_roles and not role.managed
                and not role.is_default() and role < me.top_role)


def safe_role(guild, role_id):
    role = guild.get_role(int(role_id))
    if not manageable(guild,role) or role.permissions.value:
        return False
    return not any(any(p.value for p in channel.overwrites_for(role).pair()) for channel in guild.channels)


def can_wear(guild, member, role_id):
    return (safe_role(guild,role_id) and member.id != guild.owner_id
            and not member.bot and member.top_role < guild.me.top_role)


class Roles:
    def __init__(self, store):
        self.store = store
        self.lock = asyncio.Lock()

    async def deleted(self, role_id):
        g, rid = self.store.g, str(role_id)
        def write(c):
            item = next((i for i in catalogue(c,g).values() if i.role == rid),None)
            if not item:
                return
            if not item.retired:
                rev, cfg, _ = version(c,g)
                persist(c,g,replace(item,selling=False,retired=True,revision=rev+1))
                snapshot(c,g,cfg,rev+1,"system")
            c.execute("DELETE FROM equipment WHERE guild=? AND code=?", (g,item.code))
            c.execute("""UPDATE role_sync SET wanted=0,state='deleted',revision=revision+1
                         WHERE guild=? AND role=? AND state!='deleted'""", (g,rid))
        await self.store.tx(write)

    async def sync(self, guild, user=None, full=False):
        if not guild or guild.unavailable or str(guild.id) != self.store.g:
            return False
        async with self.lock:
            g = self.store.g
            if full:
                registered = await self.store.read(lambda c: [i.role for i in catalogue(c,g).values()
                                                              if i.role and not i.retired])
                for rid in registered:
                    if not guild.get_role(int(rid)):
                        await self.deleted(rid)
            def pending(c):
                return c.execute("""SELECT s.member,s.role,s.wanted,s.revision,EXISTS(
                        SELECT 1 FROM equipment e JOIN inventory i USING(guild,member,code)
                        JOIN item_master a USING(guild,code)
                        WHERE e.guild=s.guild AND e.member=s.member AND e.category='role'
                        AND i.qty>0 AND a.role=s.role)
                    FROM role_sync s WHERE s.guild=? AND state!='deleted' AND (? OR state!='ok')
                    AND (? IS NULL OR s.member=?) ORDER BY wanted,changed""",
                    (g,full,user,str(user))).fetchall()
            blocked = set()
            for m, rid, wanted, revision, equipped in await self.store.read(pending):
                if m in blocked and wanted:
                    continue
                role = guild.get_role(int(rid))
                if not role:
                    await self.deleted(rid)
                    blocked.add(m)
                    continue
                member = guild.get_member(int(m))
                error = None
                try:
                    if wanted != equipped:
                        error = "equipment"
                    elif not member:
                        error = "member"
                    elif wanted and not can_wear(guild,member,rid):
                        error = "unsafe"
                    elif not safe_role(guild,rid) and role in member.roles:
                        error = "unsafe"
                    elif bool(wanted) != (role in member.roles):
                        if not manageable(guild,role) or member.id == guild.owner_id or not member.top_role < guild.me.top_role:
                            error = "hierarchy"
                        else:
                            change = member.add_roles if wanted else member.remove_roles
                            await change(role,reason="装飾ロールの同期")
                except (discord.HTTPException,OSError,TimeoutError) as exc:
                    error = type(exc).__name__
                def record(c):
                    return c.execute("""UPDATE role_sync SET state=?,error=?,changed=?
                        WHERE guild=? AND member=? AND role=? AND revision=?""",
                        ("pending" if error else "ok",error,stamp(),g,m,rid,revision)).rowcount
                if not await self.store.tx(record) or error:
                    blocked.add(m)
            return not blocked
