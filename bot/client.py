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
        for extension in EXTENSIONS:
            await self.load_extension(extension)
        self.actions = bind_actions(self)

    async def setup_hook(self):
        await self.load_modules()
        await synchronize(self)

    async def on_ready(self):
        logging.info("接続完了 %s", VERSION)
