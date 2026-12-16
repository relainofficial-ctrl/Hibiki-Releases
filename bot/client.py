import logging
import os
import time

import discord
from discord.ext import commands

from . import VERSION
from .access import Tree
from .db import Database
from .registry import bind_actions, synchronize

EXTENSIONS = ("bot.extensions.core", "bot.activity.service",
              "bot.growth.service", "bot.economy.service", "bot.missions.service", "bot.shop.service",
              "bot.profile.service", "bot.seasons.service", "bot.health", "bot.panels")


class Bot(commands.Bot):
    def __init__(self, config):
        super().__init__(command_prefix=(), help_command=None, max_messages=None,
                         intents=discord.Intents(guilds=True, members=True, voice_states=True,
                                                 guild_messages=True, message_content=True), tree_cls=Tree,
                         allowed_mentions=discord.AllowedMentions.none())
        self.config = config
        self.started = time.monotonic()
        self.target = discord.Object(id=config.guild_id)
        self.db = Database(config.data / "bot.sqlite3")

    def dispatch(self, event, /, *args, **kwargs):
        if getattr(getattr(self,"db",None),"paused",False) and event in {
            "message","valid_voice","valid_message","voice_state_update",
            "member_update"
        }:
            return
        return super().dispatch(event,*args,**kwargs)

    async def load_modules(self):
        await self.db.initialize(self.target.id)
        import asyncio
        # The historic SQL files stay byte-identical. Retire collection only on real startup
        # (or a disposable smoke DB), after the updater has compared both stores.
        def retire(c):
            for name in ("analytics_inventory_insert","analytics_inventory_update"):
                c.execute("DROP TRIGGER IF EXISTS "+name)
        await asyncio.to_thread(self.db._transaction,retire)
        if os.getenv("HIBIKI_LINK_UID") or (self.db.path.parent/"publication").is_dir():
            from pathlib import Path
            from .publisher import Publisher
            self.publisher=Publisher(self.db,self.target.id,Path("/etc/discord-bot/content_signers"))
            self.publisher.ready=self.is_ready
            if hasattr(self,"operations"):
                self.publisher.operations=self.operations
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
