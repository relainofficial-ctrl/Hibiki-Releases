import logging

import discord
from discord import app_commands
from discord.ext import commands, tasks

from bot.access import private
from bot.extensions.core import card
from bot.shop.model import ShopError
from .cards import Renderer
from .present import scope
from .store import Profiles
from .views import browse, show


class ProfileCog(commands.Cog,name="Profiles"):
    def __init__(self,bot):
        self.bot = bot
        self.store = Profiles(bot.db,bot.target.id)
        self.renderer = Renderer()

    async def cog_load(self):
        await self.store.initialize()
        await self.store.process()
        self.worker.start()

    def cog_unload(self):
        self.worker.cancel()

    @tasks.loop(seconds=5)
    async def worker(self):
        if self.bot.is_ready():
            try:
                await self.refresh()
            except Exception as exc:
                logging.error("実績の確認失敗 %s",type(exc).__name__)

    async def refresh(self,user=None):
        for m,(awards,titles) in (await self.store.process(user)).items():
            if not awards and not titles:
                continue
            self.renderer.invalidate(int(m))
            p = await self.store.preferences(m)
            lines = []
            if awards and p["notify"]:
                lines.append(f"実績 {len(awards)} 件を達成しました。マイページの「実績」で確認できます。")
            if titles and p["notify_title"]:
                lines.append(f"称号 {len(titles)} 件を獲得しました。マイページの「称号」で確認できます。")
            if not lines:
                continue
            guild = self.bot.get_guild(self.bot.target.id)
            member = guild.get_member(int(m)) if guild else None
            if not member:
                continue
            dest = member
            if p["destination"]!="dm":
                if not p["public"] or not (await self.store.read(lambda c:scope(c,self.store.g,m)))[0]:
                    continue
                dest = guild.get_channel(int(p["destination"]))
                if not dest or not dest.permissions_for(member).view_channel or not dest.permissions_for(member).send_messages:
                    continue
                lines.insert(0,f"<@{m}>")
            try:
                await dest.send(embed=card(self.bot,"プロフィール","\n".join(lines)),
                                allowed_mentions=discord.AllowedMentions.none())
            except (discord.HTTPException,OSError):
                logging.warning("実績通知を送信できませんでした。")

    @app_commands.command(description="自分または公開中のプロフィールを表示")
    async def profile(self,interaction:discord.Interaction,member:discord.Member|None=None):
        await interaction.response.defer(ephemeral=True)
        target = member or interaction.user
        if target.id==interaction.user.id:
            await self.refresh(target.id)
        await show(interaction,target)

    async def open(self,i,kind):
        await i.response.defer(ephemeral=True)
        await self.refresh(i.user.id)
        try:
            await browse(i,kind)
        except ShopError as exc:
            await private(i,str(exc))

    @app_commands.command(description="実績の条件・進捗・報酬を確認")
    async def achievement(self,interaction:discord.Interaction):
        await self.open(interaction,"achievements")

    @app_commands.command(description="称号の獲得条件と装備を確認")
    async def title(self,interaction:discord.Interaction):
        await self.open(interaction,"titles")


async def setup(bot):
    await bot.add_cog(ProfileCog(bot),guild=bot.target)
