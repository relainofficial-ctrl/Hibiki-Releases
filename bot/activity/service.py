import asyncio
import logging
import time

import discord
from bot.access import edit_image
from discord import app_commands
from discord.ext import commands, tasks

from bot.access import Panel
from bot.extensions.core import card
from .charts import chart
from .model import PERIODS, Seat, Activity
from .store import Ledger


def duration(seconds):
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    return f"{h:,}時間 {m:02}分" if h else f"{m}分 {s:02}秒"


def participants(guild):
    seats = {}
    for channel in [*guild.voice_channels, *guild.stage_channels]:
        for user, state in channel.voice_states.items():
            member = guild.get_member(user)
            if member is None or member.bot:
                continue
            seats[user] = Seat(channel.id, state.deaf or state.self_deaf,
                               channel == guild.afk_channel or state.afk,
                               False, tuple(r.id for r in member.roles), state.mute or state.self_mute)
    return seats


class Report(Panel):
    def __init__(self, owner, target):
        super().__init__(owner)
        self.target = target

    @discord.ui.select(placeholder="表示期間", options=[
        discord.SelectOption(label=name, value=key) for key, name in PERIODS.items()])
    async def period(self, i, select):
        await i.response.defer()
        await self.render(i, select.values[0])

    async def render(self, i, period):
        ledger = i.client.get_cog("ActivityStats").ledger
        async def deny():
            await i.edit_original_response(content="この統計は非公開です。", embed=None,
                                           attachments=[], view=None)
        if not await ledger.can_view(i.user.id, self.target.id):
            return await deny()
        data = await ledger.stats(self.target.id, period, int(time.time()))
        values = data["totals"]
        try:
            png = await asyncio.to_thread(chart, data, period)
        except (ValueError, OSError, RuntimeError):
            png = None
        if not await ledger.can_view(i.user.id, self.target.id):
            return await deny()
        embed = card(i.client, f"{self.target.display_name} ｜ {PERIODS[period]}",
                     f"活動日数　**{values['days']:,}日**　・　日本時間")
        embed.add_field(name="メッセージ", value=f"**{values['messages']:,}件**\n有効 {values['eligible']:,}件")
        embed.add_field(name="VC参加", value=f"**{duration(values['seconds'])}**\n有効 {duration(values['active'])}")
        if not png:
            return await i.edit_original_response(embed=embed,attachments=[],view=self)
        embed.set_image(url="attachment://activity.png")
        await edit_image(i, embed=embed, attachments=[discord.File(png, filename="activity.png")],
                                       view=self)


class ActivityStats(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.ledger = Ledger(bot.db, bot.target.id, bot.dispatch)
        self.connected = False
        self.gateway_lock = asyncio.Lock()
        self.last_prune = 0

    async def cog_load(self):
        await self.ledger.load()
        now = int(time.time())
        await self.ledger.prune(now)
        self.last_prune = now
        self.heartbeat.start()

    async def cog_unload(self):
        self.heartbeat.stop()
        try:
            await self.sample()
        finally:
            self.heartbeat.cancel()

    @commands.Cog.listener()
    async def on_message(self, message):
        guild=message.guild
        if (self.bot.db.paused or guild is None or guild.id!=self.bot.target.id
                or message.webhook_id is not None or message.author.bot or message.author.id==self.bot.user.id
                or message.type not in (discord.MessageType.default,discord.MessageType.reply)):
            return
        member=guild.get_member(message.author.id)
        if not member or abs((discord.utils.utcnow()-message.created_at).total_seconds())>30:
            return
        await self.ledger.message(Activity(guild.id,member.id,message.id,message.channel.id,
            int(message.created_at.timestamp()),tuple(r.id for r in member.roles),
            getattr(message.channel,"parent_id",None),message.content))

    async def sample(self, reset=False):
        async with self.gateway_lock:
            if getattr(getattr(self.ledger,"db",None),"paused",False) is True or not self.connected:
                return
            guild = self.bot.get_guild(self.bot.target.id)
            if guild is None or guild.unavailable:
                self.connected = False
                return
            await self.ledger.voice(participants(guild), int(time.time()), reset=reset)

    @tasks.loop(seconds=30)
    async def heartbeat(self):
        try:
            await self.sample()
            now = int(time.time())
            self.ledger.recent.expire(now)
            if now - self.last_prune >= 3600:
                await self.ledger.prune(now)
                self.last_prune = now
        except Exception as exc:
            logging.error("統計の定期処理失敗 %s", type(exc).__name__)

    @commands.Cog.listener()
    async def on_ready(self):
        self.connected = True
        await self.sample(reset=True)

    @commands.Cog.listener()
    async def on_resumed(self):
        await self.on_ready()

    @commands.Cog.listener()
    async def on_disconnect(self):
        self.connected = False

    @commands.Cog.listener()
    async def on_guild_unavailable(self, guild):
        if guild.id == self.bot.target.id:
            self.connected = False

    @commands.Cog.listener()
    async def on_guild_available(self, guild):
        if guild.id == self.bot.target.id:
            await self.on_ready()

    @commands.Cog.listener()
    async def on_voice_state_update(self, member, before, after):
        if member.guild.id == self.bot.target.id:
            await self.sample()

    @commands.Cog.listener()
    async def on_member_update(self, before, after):
        if after.guild.id == self.bot.target.id and after.voice and before.roles != after.roles:
            await self.sample()

    @app_commands.command(name="stats", description="メッセージとVCの活動統計を表示")
    @app_commands.describe(member="公開中のメンバー（省略時は自分）")
    async def stats(self, interaction: discord.Interaction, member: discord.Member | None = None):
        await interaction.response.defer(ephemeral=True)
        await Report(interaction.user.id, member or interaction.user).render(interaction, "7")


async def setup(bot):
    await bot.add_cog(ActivityStats(bot), guild=bot.target)
