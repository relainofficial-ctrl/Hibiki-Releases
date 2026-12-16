import asyncio
import logging
import time

import discord
from bot.access import edit_image
from discord import app_commands
from discord.ext import commands, tasks

from bot.extensions.core import card
from .badge import attachment
from .model import number
from .store import GrowthStore
from .views import Ranking, level_card, prestige_screen


class Growth(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.store = GrowthStore(bot.db, bot.target.id)
        self.wake = asyncio.Event()
        self.retry_at = 0
        self.check_at = 0
        self.lock = asyncio.Lock()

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
            logging.error("XP台帳の処理失敗 %s", type(exc).__name__)
            self.wake.set()

    async def drain(self, silent=False):
        async with self.lock:
            self.wake.clear()
            now = time.monotonic()
            retry = now >= self.retry_at
            self.check_at = now + 60
            if retry:
                self.retry_at = now + 300
            merged = {}
            while True:
                count, changes = await self.store.process(retry=retry)
                retry = False
                for member, (before, after) in changes.items():
                    merged[member] = (merged.get(member, (before,))[0], after)
                if count < 100:
                    break
        if not silent:
            for member, (before, after) in merged.items():
                await self.notify(member, before, after)

    async def notify(self, uid, old, new):
        if new.level == old.level and old.prestige == new.prestige:
            return
        try:
            mode, dest = await self.store.settings(uid)
            cycles = new.prestige - old.prestige
            lines = []
            if mode in ("level", "both") and (new.level > old.level or (cycles and old.level < 100)):
                lines.append(f"Lv.{old.level} → Lv.{100 if cycles else new.level}")
            if cycles and mode in ("prestige", "both"):
                lines.append(f"転生 +{number(cycles)}回　・　現在 Lv.{new.level}（累計{number(new.prestige)}回）")
            if not lines:
                return
            guild = self.bot.get_guild(self.bot.target.id)
            member = guild.get_member(uid) if guild else None
            if not member:
                return
            sender = member
            if dest != "dm":
                if not await self.bot.get_cog("ActivityStats").ledger.visibility(uid):
                    return
                sender = guild.get_channel(int(dest))
                if not sender or not sender.permissions_for(member).view_channel or not sender.permissions_for(member).send_messages:
                    return
                lines.insert(0, f"<@{uid}>")
            await sender.send(embed=card(self.bot, "育成通知", "\n".join(lines)),
                              allowed_mentions=discord.AllowedMentions.none())
        except Exception as exc:
            logging.warning("育成通知の送信失敗 %s", type(exc).__name__)

    @app_commands.command(description="レベル・経験値・転生進捗を表示")
    async def level(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        profile = await self.store.profile(interaction.user.id)
        data = await asyncio.to_thread(attachment, profile[0].prestige)
        await edit_image(interaction, embed=level_card(self.bot, profile),
            attachments=[discord.File(data, filename="badge.png")])

    @app_commands.command(description="転生条件・履歴・自動転生設定を表示")
    async def prestige(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        await prestige_screen(interaction)

    @app_commands.command(description="シーズン・累計ランキングと過去の確定順位を表示")
    async def rank(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        await Ranking(interaction.user.id).render(interaction)


async def setup(bot):
    await bot.add_cog(Growth(bot), guild=bot.target)
