import asyncio
import logging
import time
from collections import Counter

import discord
from discord import app_commands
from discord.ext import commands, tasks

from bot.extensions.core import card
from bot.growth.model import number
from .store import Economy
from .views import WalletView


class Currency(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.bank = Economy(bot.db, bot.target.id)
        self.wake = asyncio.Event()
        self.lock = asyncio.Lock()
        self.retry_at = self.check_at = 0

    async def cog_load(self):
        await self.drain(silent=True)
        self.worker.start()

    async def cog_unload(self):
        self.worker.cancel()
        # Maintenance owns settlement while the intake barrier is active.
        if not self.bot.db.paused:
            await self.drain(silent=True)

    @commands.Cog.listener()
    async def on_valid_message(self, event):
        if event.guild_id == self.bot.target.id:
            self.wake.set()

    @commands.Cog.listener()
    async def on_valid_voice(self, event):
        if event.guild_id == self.bot.target.id:
            self.wake.set()

    @tasks.loop(seconds=3)
    async def worker(self):
        if not self.wake.is_set() and time.monotonic() < self.check_at:
            return
        try:
            await self.drain()
        except Exception as exc:
            logging.error("通貨台帳の処理失敗 %s", type(exc).__name__)
            self.wake.set()

    async def drain(self, silent=False):
        changes = Counter()
        async with self.lock:
            self.wake.clear()
            now = time.monotonic()
            self.check_at = now + 60
            retry = now >= self.retry_at
            if retry:
                self.retry_at = now + 300
            while True:
                count, batch = await self.bank.process(retry)
                changes.update(batch)
                retry = False
                if count < 100:
                    break
        if not silent and changes:
            cfg = await self.bank.config()
            for user, amount in changes.items():
                try:
                    if not (await self.bank.preferences(user))[1]:
                        continue
                    guild = self.bot.get_guild(self.bot.target.id)
                    member = guild.get_member(user) if guild else None
                    if member:
                        await member.send(embed=card(self.bot, f"{cfg.icon}　{cfg.name} 獲得",
                                                     f"**＋{number(amount)} {cfg.unit}**"),
                                          allowed_mentions=discord.AllowedMentions.none())
                except Exception as exc:
                    logging.warning("通貨通知の送信失敗 %s", type(exc).__name__)

    @app_commands.command(description="自分の所持金・獲得推移・取引履歴を表示")
    async def wallet(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        await WalletView(interaction.user.id).render(interaction)


async def setup(bot):
    await bot.add_cog(Currency(bot), guild=bot.target)
