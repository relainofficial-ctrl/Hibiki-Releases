"""Guild-local delegation. Never infer an assignment from Discord permission bits."""
import asyncio
import json
import time

SLOTS = {"admin":"Hibiki管理者", "mod":"運営サポート"}


def categories():
    from bot.extensions.navigation import ADMIN
    return set(ADMIN) - {"access"}


def valid_role(guild, rid):
    role = guild.get_role(rid)
    return role and rid != guild.id and not role.managed


def rows(c, guild):
    return {slot:(int(role or 0), set(json.loads(scopes)) & categories(), rev)
            for slot,role,scopes,rev in c.execute(
                "SELECT slot,role,scopes,revision FROM hibiki_roles WHERE guild=?", (str(guild),))}


async def policy(i):
    return await i.client.db.read_snapshot(rows, i.guild_id)


async def grants(i, member=None):
    guild = getattr(i, "guild", None)
    if not guild or i.guild_id != i.client.config.guild_id or guild.id != i.guild_id:
        return set()
    user = member or i.user
    if getattr(user, "bot", False):
        return set()
    if guild.owner_id == user.id:
        return categories() | {"access"}
    if guild.get_member(user.id) is None:
        return set()
    mapping = await policy(i)
    # discord.py can replace the cached Member object during a database await.
    cached = guild.get_member(user.id)
    if not cached or cached.id != user.id or getattr(cached,"bot",False):
        return set()
    ids = {r.id for r in getattr(user,"roles",())} & {r.id for r in cached.roles}
    result = set()
    for role, scopes, _ in mapping.values():
        if role in ids and valid_role(guild, role):
            result.update(scopes)
    return result & categories()


async def can(i, scope):
    allowed = await grants(i)
    return bool(allowed) if scope == "hub" else scope in allowed


def requires(scope):
    async def check(i):
        return await can(i,scope)
    return check


async def change(i, slot, rid, scopes, revision):
    if not await can(i,"access") or slot not in SLOTS or not scopes <= categories():
        raise PermissionError
    guild = i.guild
    def write(c):
        g = str(guild.id)
        if guild.owner_id != i.user.id:
            raise PermissionError
        data = rows(c,g)
        old, before, rev = data.get(slot,(0,set(),0))
        if rev != revision:
            raise ValueError("別の操作で設定が変わりました。更新してください。")
        if rid and (not valid_role(guild,rid) or any(v[0]==rid for k,v in data.items() if k!=slot)
                    or c.execute("SELECT 1 FROM item_master WHERE guild=? AND role=?", (g,str(rid))).fetchone()):
            raise ValueError("削除済み・全員・連携・装飾・他区分のロールは指定できません。")
        c.execute("""INSERT INTO hibiki_roles VALUES(?,?,?,?,?)
                     ON CONFLICT(guild,slot) DO UPDATE SET role=excluded.role,
                     scopes=excluded.scopes,revision=excluded.revision""",
                  (g,slot,str(rid) if rid else None,json.dumps(sorted(scopes)),rev+1))
        c.execute("INSERT INTO hibiki_role_history VALUES(?,?,?,?,?,?,?)",
                  (g,slot,rev+1,str(i.user.id),int(time.time()),
                   json.dumps([old,sorted(before)]), json.dumps([rid,sorted(scopes)])))
    await asyncio.to_thread(i.client.db._transaction,write)
