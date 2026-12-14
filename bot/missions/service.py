import asyncio
import logging
import time

import discord
from discord import app_commands
from discord.ext import commands, tasks

from bot.activity.model import local
from bot.extensions.core import card
from .model import NAMES
from .store import MissionStore, config
from .views import Daily, Missions


class MissionCog(commands.Cog, name="Missions"):
    def __init__(self, bot):
        self.bot = bot
        self.store = MissionStore(bot.db, bot.target.id)
        self.lock = asyncio.Lock()
        self.check_at = 0
        self.wake = asyncio.Event()

    async def cog_load(self):
        await self.drain(silent=True)
        self.worker.start()

    def cog_unload(self):
        self.worker.cancel()

    @commands.Cog.listener()
    async def on_valid_message(self, event):
        if event.guild_id == self.bot.target.id:
            self.wake.set()

    @commands.Cog.listener()
    async def on_valid_voice(self, event):
        if event.guild_id == self.bot.target.id:
            self.wake.set()

    @tasks.loop(seconds=4)
    async def worker(self):
        try:
            check = self.bot.is_ready() and time.monotonic() >= self.check_at
            if self.wake.is_set() or check:
                await self.drain()
            if check:
                self.check_at = time.monotonic()+60
                await self.remind(int(time.time()))
        except Exception as exc:
            logging.error("ミッション反映失敗 %s", type(exc).__name__)

    async def drain(self, silent=False):
        changes = {}
        async with self.lock:
            self.wake.clear()
            while True:
                count, batch = await self.store.process()
                for member, hits in batch.items():
                    changes.setdefault(member, []).extend(hits)
                if count < 100:
                    break
        if not silent:
            for member, hits in changes.items():
                await self.after(int(member), None, hits)

    async def prefs(self, user, **kwargs):
        def write(c):
            args = self.store.guild, str(user)
            row = c.execute("""SELECT complete,daily,available,destination FROM mission_preferences
                            WHERE guild=? AND member=?""", args).fetchone() or (0, 0, 0, "dm")
            values = dict(zip(("complete", "daily", "available", "destination"), row))
            if kwargs:
                values.update(kwargs)
                c.execute("""INSERT INTO mission_preferences(guild,member,complete,daily,available,destination)
                    VALUES(?,?,?,?,?,?) ON CONFLICT(guild,member) DO UPDATE SET complete=excluded.complete,
                    daily=excluded.daily,available=excluded.available,destination=excluded.destination""",
                    (*args, *values.values()))
            return values
        if not kwargs:
            return await self.store.db.read_snapshot(write)
        return await self.store.tx(write)

    async def remind(self, now):
        day = local(now).date().isoformat()
        def pending(c):
            g = self.store.guild
            if not config(c, g, "check", now)["enabled"]:
                return []
            return c.execute("""UPDATE mission_preferences SET last_day=?
                WHERE guild=? AND daily=1 AND coalesce(last_day,'')!=? AND NOT EXISTS(
                  SELECT 1 FROM daily_receipts d WHERE d.guild=mission_preferences.guild
                  AND d.member=mission_preferences.member AND d.day=?) RETURNING member,destination""",
                (day, g, day, day)).fetchall()
        for member, dest in await self.store.tx(pending):
            await self.send(int(member), dest, "本日のデイリー報酬を「ミッション」で受け取れます。")

    async def after(self, user, award, hits):
        if award and award.count:
            growth = self.bot.get_cog("Growth")
            if growth:
                await growth.notify(user, award.before, award.after)
        if hits:
            prefs = await self.prefs(user)
            lines = []
            if prefs["complete"]:
                lines.append("達成　" + "・".join(dict.fromkeys(NAMES[k] for k, _ in hits))
                             + f"（{len(hits)}件）")
            if prefs["available"]:
                lines.append("「ミッション」で報酬を受け取れます。")
            if lines:
                await self.send(user, prefs["destination"], "\n".join(lines))

    async def send(self, user, destination, body):
        try:
            guild = self.bot.get_guild(self.bot.target.id)
            member = guild.get_member(user) if guild else None
            if not member:
                return
            sender = member
            if destination != "dm":
                if not await self.bot.get_cog("ActivityStats").ledger.visibility(user):
                    return
                sender = guild.get_channel(int(destination))
                if not sender or not sender.permissions_for(member).send_messages or not sender.permissions_for(member).view_channel:
                    return
                body = f"<@{user}>\n" + body
            await sender.send(embed=card(self.bot, "ミッション通知", body),
                              allowed_mentions=discord.AllowedMentions.none())
        except Exception as exc:
            await self.store.error("通知", exc)

    @app_commands.command(description="本日の報酬と受取カレンダーを表示")
    async def daily(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        await Daily(interaction.user.id).render(interaction)

    @app_commands.command(description="ミッションの進捗確認と報酬受取")
    async def mission(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        await self.drain()
        await Missions(interaction.user.id).render(interaction)


async def setup(bot):
    await bot.add_cog(MissionCog(bot), guild=bot.target)
