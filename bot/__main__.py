import argparse
import asyncio
import logging
import signal
import sys
import os
from pathlib import Path

import discord

from .client import Bot
from .config import Config, ConfigError
from .logs import configure


async def run(config):
    loop = asyncio.get_running_loop()
    task = asyncio.current_task()
    if sys.platform != "win32":
        loop.add_signal_handler(signal.SIGTERM, task.cancel)
    try:
        link=os.getenv("HIBIKI_LINK_UID")
        if link:
            from .maintenance import serve
            uid=int(link)
            if uid<=0 or uid==os.getuid():
                raise ValueError("invalid bridge uid")
            return await serve(Bot,config,uid,Path("/run/hibiki-link/content.sock"),Path("/etc/discord-bot/content_signers"))
        marker=config.data/"maintenance21/state.json"
        if marker.exists():
            import json
            if json.loads(marker.read_bytes())["stage"]!="running":
                raise ConfigError("保守中です。中継設定を復旧してください。")
        async with Bot(config) as bot:
            await bot.start(config.token, reconnect=True)
    finally:
        if sys.platform != "win32":
            loop.remove_signal_handler(signal.SIGTERM)


async def smoke(config):
    # Called only with a disposable database clone and no network login.
    async with Bot(config) as bot:
        await bot.load_modules()
        from .registry import command_set
        if not command_set(bot.tree.get_commands(guild=bot.target)):
            raise RuntimeError("commands")


async def probe(config):
    # Only the gateway client runs during the maintenance transaction.
    from ops.backup import integrity
    from .client import EXTENSIONS
    from importlib import import_module
    for module in EXTENSIONS:
        import_module(module)
    if integrity((config.data / "bot.sqlite3").resolve()) != str(config.guild_id):
        raise RuntimeError("guild")
    async with discord.Client(intents=Bot(config).intents) as client:
        ready=False
        @client.event
        async def on_ready():
            nonlocal ready
            ready=client.get_guild(config.guild_id) is not None
            await client.close()
        await asyncio.wait_for(client.start(config.token,reconnect=False),85)
        if not ready:
            raise RuntimeError("gateway")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true", help="通信せずに構成と DB を確認")
    parser.add_argument("--smoke",action="store_true",help=argparse.SUPPRESS)
    parser.add_argument("--probe",action="store_true",help="保守中の読み取り専用接続確認")
    args = parser.parse_args()
    try:
        config = Config.load()
        configure(config)
        if args.smoke:
            if config.token!="offline" or not (config.data/".disposable").is_file():
                raise ConfigError("一時DBを指定してください。")
            asyncio.run(smoke(config))
        elif args.probe:
            asyncio.run(probe(config))
        elif args.check:
            from .db import Database
            asyncio.run(Database(config.data / "bot.sqlite3").initialize(config.guild_id))
            logging.info("設定・DB 初期化完了（認証未確認）")
        else:
            while asyncio.run(run(config)):
                pass
    except ConfigError as exc:
        print(exc, file=sys.stderr)
        return 2
    except (KeyboardInterrupt, asyncio.CancelledError):
        logging.info("停止しました。")
    except discord.PrivilegedIntentsRequired:
        logging.error("Developer Portal で Server Members Intent と Message Content Intent を有効にしてください。")
        return 2
    except discord.LoginFailure:
        logging.error("Discord 認証失敗。DISCORD_TOKEN を確認してください。")
        return 2
    except Exception as exc:
        logging.error("起動・実行失敗 %s", type(exc).__name__)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
