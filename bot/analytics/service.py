import logging
import time
import discord
from discord import app_commands
from discord.ext import commands,tasks
from bot.access import is_admin
from bot.activity.model import period_start
from .store import Analytics
from .diagnostics import Diagnostics
from .reports import Reports


def concurrency(guild):
    return len({m.id for ch in (*guild.voice_channels,*guild.stage_channels) for m in ch.members if not m.bot})


class AnalyticsSystem(commands.Cog):
    def __init__(self,bot):
        self.bot=bot
        self.store=Analytics(bot.db,bot.target.id)
        self.reports=Reports(self.store)
        self.diagnostics=Diagnostics(self.store)
        self.last=0
        self.peak_day=0
        self.peak=0

    async def cog_load(self):
        await self.store.initialize()
        self.loop.start()

    def cog_unload(self):
        self.loop.cancel()

    @tasks.loop(seconds=60)
    async def loop(self):
        if not self.bot.is_ready():
            return
        guild=self.bot.get_guild(self.bot.target.id)
        if not guild or guild.unavailable or not guild.chunked:
            return
        now=int(time.time())
        try:
            if now-self.last>=300 or period_start("today",now)!=period_start("today",self.last):
                members={m.id:int(m.joined_at.timestamp()) if m.joined_at else None for m in guild.members if not m.bot}
                day=period_start('today',now)
                peak=max(concurrency(guild),self.peak if self.peak_day==day else 0)
                await self.store.sample(now,members,peak)
                self.last=now
                await self.store.log("ok","snapshot")
            await self.reports.tick(guild,now)
            from bot.operations import notify_owner
            await notify_owner(guild)
        except Exception as exc:
            logging.error("分析処理失敗 %s",type(exc).__name__)
            try:
                await self.store.log("analytics",type(exc).__name__)
            except Exception:
                logging.error("診断履歴を保存できませんでした")

    @commands.Cog.listener()
    async def on_interaction(self,interaction):
        if interaction.type!=discord.InteractionType.component or interaction.guild_id!=self.bot.target.id:
            return
        custom=(interaction.data or {}).get("custom_id","")
        if custom.startswith("panel.") and custom.split(".")[1].isdigit() and time.time()>=int(custom.split(".")[1]):
            from bot.access import private
            if not interaction.response.is_done():
                await private(interaction,"操作期限が切れました。常設パネルのボタンかコマンドから開き直してください。")

    @commands.Cog.listener()
    async def on_voice_state_update(self,member,before,after):
        if member.guild.id==self.bot.target.id and not member.bot and after.channel and not before.channel:
            peak=concurrency(member.guild)
            day=period_start("today",time.time())
            self.peak=max(peak,self.peak if self.peak_day==day else 0)
            self.peak_day=day
            await self.store.tx(lambda c:c.execute("UPDATE analytics_days SET peak=max(peak,?) WHERE guild=? AND day=?",
                                                  (peak,self.store.guild,day)).rowcount)

    async def observe(self,m,joined):
        if not m.bot and m.guild.id==self.bot.target.id:
            await self.store.member(m.id,joined,int(time.time()))

    @commands.Cog.listener()
    async def on_member_join(self,member):
        await self.observe(member,True)

    @commands.Cog.listener()
    async def on_member_remove(self,member):
        await self.observe(member,False)

    @app_commands.command(name="analytics",description="サーバー全体の活動・経済を分析")
    @app_commands.default_permissions(administrator=True)
    @app_commands.check(is_admin)
    async def analytics(self,i:discord.Interaction):
        from .views import dashboard
        await i.response.defer(ephemeral=True)
        await dashboard(i)


async def setup(bot):
    await bot.add_cog(AnalyticsSystem(bot),guild=bot.target)
