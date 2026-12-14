import logging
import os
import time

import discord
from discord.ext import commands

from . import VERSION
from .access import Tree
from .db import Database
from .registry import bind_actions, synchronize

EXTENSIONS = ("bot.extensions.core", "bot.moderation.service", "bot.activity.service",
              "bot.growth.service", "bot.economy.service", "bot.missions.service", "bot.shop.service",
              "bot.profile.service", "bot.seasons.service", "bot.analytics.service", "bot.panels")


class Bot(commands.Bot):
    def __init__(self, config):
        super().__init__(command_prefix=(), help_command=None, max_messages=None,
                         intents=discord.Intents(guilds=True, members=True, moderation=True, voice_states=True,
                                                 guild_messages=True, message_content=True), tree_cls=Tree,
                         allowed_mentions=discord.AllowedMentions.none())
        self.config = config
        self.moderation_verified = os.getenv("LIVE_MODERATION_VERIFIED")=="1"
        self.started = time.monotonic()
        self.target = discord.Object(id=config.guild_id)
        self.db = Database(config.data / "bot.sqlite3")

    async def load_modules(self):
        await self.db.initialize(self.target.id)
        import asyncio
        if os.getenv("HIBIKI_LINK_UID") or (self.db.path.parent/"publication").is_dir():
            from pathlib import Path
            from .publisher import Publisher
            self.publisher=Publisher(self.db,self.target.id,Path("/etc/discord-bot/content_signers"))
            self.publisher.ready=self.is_ready
            await asyncio.to_thread(self.publisher.boot)
        else:
            from .manager import activate
            await asyncio.to_thread(self.db._transaction, activate, str(self.target.id))
        for extension in EXTENSIONS:
            await self.load_extension(extension)
        self.actions = bind_actions(self)

    async def setup_hook(self):
        await self.load_modules()
        await synchronize(self)
        if hasattr(self,"publisher") and os.getenv("HIBIKI_LINK_UID"):
            from pathlib import Path
            uid=int(os.environ["HIBIKI_LINK_UID"])
            if uid<=0 or uid==os.getuid():raise ValueError("invalid bridge uid")
            await self.publisher.listen(uid,Path("/run/hibiki-link/content.sock"))

    async def close(self):
        server=getattr(getattr(self,"publisher",None),"server",None)
        if server:
            server.close()
            await server.wait_closed()
        await super().close()

    async def on_ready(self):
        logging.info("接続完了 %s", VERSION)
