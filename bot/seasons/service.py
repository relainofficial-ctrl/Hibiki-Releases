import logging
import time

import discord
from discord import app_commands
from discord.ext import commands,tasks

from bot.growth.store import season_at
from bot.extensions.core import card
from .store import Seasons
from .views import season


class SeasonSystem(commands.Cog):
    def __init__(self,bot):
        self.bot = bot
        self.store = Seasons(bot.db,bot.target.id)
        self.error = None

    async def cog_load(self):
        await self.store.initialize()
        await self.store.distribute()
        self.worker.start()

    def cog_unload(self):
        self.worker.cancel()

    @tasks.loop(seconds=15)
    async def worker(self):
        if not self.bot.is_ready():
            return
        try:
            await self.store.tick()
            await self.store.distribute()
            self.error = None
            await self.send_notifications()
        except Exception as exc:
            self.error = type(exc).__name__
            logging.error("シーズン処理失敗 %s",self.error)

    async def send_notifications(self):
        guild = self.bot.get_guild(self.bot.target.id)
        if not guild:
            return
        g = self.store.g
        rows = await self.store.tx(lambda c:c.execute("""DELETE FROM season_notifications WHERE rowid IN
            (SELECT rowid FROM season_notifications WHERE guild=? ORDER BY rowid LIMIT 30)
            RETURNING season,member,kind,body""",(g,)).fetchall())
        for key,m,kind,body in rows:
            member = guild.get_member(int(m))
            if member and (await self.store.prefs(m))[kind+"_notice"]:
                try:
                    await member.send(embed=card(self.bot,key+"　シーズン"+("報酬" if kind=="reward" else "通知"),body))
                except (discord.HTTPException,OSError):
                    logging.warning("シーズンDMを送信できませんでした。")

    @app_commands.command(name="season",description="月間シーズン・順位報酬・達成状況・履歴")
    async def status(self,interaction:discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        if (await self.store.seasons())[0].key!=season_at(time.time()):
            await self.store.tick()
        await season(interaction)


async def setup(bot):
    await bot.add_cog(SeasonSystem(bot),guild=bot.target)
