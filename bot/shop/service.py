import logging
import time

import discord
from discord import app_commands
from discord.ext import commands, tasks

from .drops import process
from .roles import Roles
from .store import Shop
from .views import Browser


class Items(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.store = Shop(bot.db,bot.target.id)
        self.roles = Roles(self.store)
        self.check = self.audit = 0

    async def cog_load(self):
        await self.store.initialize()
        await process(self.store)
        self.worker.start()

    def cog_unload(self):
        self.worker.cancel()

    @tasks.loop(seconds=5)
    async def worker(self):
        if not self.bot.is_ready():
            return
        try:
            await process(self.store)
            now = time.monotonic()
            if now >= self.check:
                self.check = now+60
                await self.roles.sync(self.bot.get_guild(self.bot.target.id),full=now>=self.audit)
                if now>=self.audit:
                    self.audit = now+600
        except Exception as exc:
            logging.error("ショップ同期失敗 %s",type(exc).__name__)

    @commands.Cog.listener()
    async def on_guild_role_delete(self,role):
        if role.guild.id == self.bot.target.id:
            await self.roles.deleted(role.id)

    @app_commands.command(description="常設・日替わり・期間限定の商品を購入")
    async def shop(self,interaction:discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        await Browser(interaction.user.id,"shop").show(interaction)

    @app_commands.command(description="所持品を装備・保護・分解")
    async def inventory(self,interaction:discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        await Browser(interaction.user.id,"inventory").show(interaction)

    @app_commands.command(description="アイテム図鑑と収集率を表示")
    async def collection(self,interaction:discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        await Browser(interaction.user.id,"collection").show(interaction)


async def setup(bot):
    await bot.add_cog(Items(bot),guild=bot.target)
