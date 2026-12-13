"""Opt-in Discord test sessions. No user tokens, production paths or updater."""
import argparse
import asyncio
import logging
import os
import sqlite3
from contextlib import closing
from pathlib import Path
from urllib.parse import urlencode

import discord
from dotenv import dotenv_values

from bot.client import Bot
from bot.config import Config, ConfigError
from bot.db import Database
from bot.logs import configure
from ops.common import lock

ROOT = Path(__file__).resolve().parents[1]
MINIMUM = ("view_channel", "send_messages", "embed_links", "attach_files", "read_message_history")
EXPECTED = frozenset("help menu ping status settings admin stats level prestige wallet daily mission shop "
                     "inventory collection profile achievement title season rank analytics".split())


def snowflake(value):
    if not (value.isascii() and value.isdigit() and 0 < len(value) <= 20 and 0 < int(value) < 2**64):
        raise ConfigError("IDの形式を確認してください。")
    return int(value)


def settings(root=ROOT):
    path=root/".env.live"
    if path.is_symlink():
        raise ConfigError("検証設定のリンクは使用できません。")
    values=dotenv_values(path,encoding="utf-8-sig",interpolate=False) if path.is_file() else {}
    def get(key):
        return (values.get(key,os.environ.get(key,"")) or "").strip()
    token=get("DISCORD_TOKEN")
    guild=get("GUILD_ID")
    app=get("DISCORD_APPLICATION_ID")
    return token,snowflake(guild) if guild else None,snowflake(app) if app else None


def invite(app,guild):
    permissions=discord.Permissions(**{name:True for name in MINIMUM})
    return "https://discord.com/oauth2/authorize?"+urlencode(dict(
        client_id=app,scope="bot applications.commands",permissions=permissions.value,
        guild_id=guild,disable_guild_select="true",integration_type=0))


def directories(root):
    data,logs=root/"data/live-test",root/"logs/live-test"
    for path in (data,logs):
        if path.resolve()!=path:
            raise ConfigError("検証用フォルダが別の場所を参照しています。")
        path.mkdir(exist_ok=True,parents=True)
        if any(p.is_symlink() or (p.is_file() and p.stat().st_nlink>1) for p in path.iterdir()):
            raise ConfigError("検証用ファイルのリンクを解消してください。")
    return data,logs


async def prepare(data,guild=None):
    path=data/"bot.sqlite3"
    db=Database(path)
    if path.exists():
        with closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True)) as c:
            ids={m for m, in c.execute("SELECT guild_id FROM guild_settings")}
        if guild and ids and ids!={str(guild)}:
            raise ConfigError("異なるサーバーの検証DBです。起動を中止しました。")
    await db.initialize(guild)
    with closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True)) as c:
        if c.execute("PRAGMA integrity_check").fetchall()!=[("ok",)] or c.execute("PRAGMA foreign_key_check").fetchone():
            raise ConfigError("検証用DBの整合性を確認してください。")
        if c.execute("PRAGMA journal_mode").fetchone()[0]!="wal":
            raise ConfigError("検証用DBをWALモードにできませんでした。")


def check_flags(flags):
    for name in ("gateway_guild_members","gateway_message_content"):
        if not (getattr(flags,name,False) or getattr(flags,name+"_limited",False)):
            raise ConfigError("Developer PortalでServer MembersとMessage Contentの両Intentを確認してください。")


def command_set(commands):
    items=list(commands)
    return len(items)==len(EXPECTED) and {c.name for c in items}==EXPECTED


class LiveBot(Bot):
    def __init__(self,config,expected_app):
        super().__init__(config)
        self.moderation_verified=False
        self.expected_app=expected_app

    async def setup_hook(self):
        if not self.user.bot or self.expected_app and self.application_id!=self.expected_app:
            raise ConfigError("検証アプリと認証先が一致しません。")
        if self.application.interactions_endpoint_url:
            raise ConfigError("Gateway検証用アプリのInteractions Endpoint URLを空にしてください。")
        check_flags(self.application.flags)
        guild=await self.fetch_guild(self.target.id)
        me=await guild.fetch_member(self.user.id)
        if me.guild_permissions.administrator:
            raise ConfigError("検証BotのAdministrator権限を外してください。")
        missing=[name for name in MINIMUM if not getattr(me.guild_permissions,name)]
        logging.info("サーバー権限不足候補 %s",", ".join(missing) or "なし")
        if not me.guild_permissions.view_audit_log:
            logging.info("監査ログの実機検査には追加権限が必要です。")
        if not me.guild_permissions.manage_roles:
            logging.info("装飾ロール同期には追加権限が必要です。")
        existing=await self.tree.fetch_commands(guild=self.target)
        if any(c.name not in EXPECTED or c.type!=discord.AppCommandType.chat_input for c in existing):
            raise ConfigError("同じアプリに検証対象外のコマンドがあるため同期を中止しました。")
        await self.load_modules()
        if not self.get_cog("Moderation").store.config["test"]:
            raise ConfigError("テストモードの確認に失敗しました。")
        if not command_set(self.tree.get_commands(guild=self.target)):
            raise ConfigError("ローカルコマンドの構成が一致しません。")
        result=await self.tree.sync(guild=self.target)
        if not command_set(result) or not command_set(await self.tree.fetch_commands(guild=self.target)):
            raise ConfigError("Discord側のコマンド照合に失敗しました。")
        logging.info("対象ギルドの21コマンドを同期・再照合しました。")

    async def on_ready(self):
        if not self.get_guild(self.target.id):
            logging.error("Gatewayで対象サーバーを認識できません。")
            await self.close()
            return
        await super().on_ready()
        logging.info("Gatewayで対象を認識 ・ 検知のみ ・ 自動更新なし")

    async def on_disconnect(self):
        logging.info("Gateway切断")

    async def on_resumed(self):
        logging.info("Gateway再開")

    async def on_app_command_completion(self,interaction,command):
        if interaction.guild_id==self.target.id and command.name in EXPECTED:
            logging.info("コマンド処理終了 /%s",command.name)


async def session(args,root=ROOT):
    token,guild,app=settings(root)
    data,logs=directories(root)
    os.environ.pop("BOT_OPERATIONS",None)
    os.environ["LIVE_MODERATION_VERIFIED"]="0"
    with lock(data/"session.lock"):
        if args.connect and (data/"handoff.lock").exists():
            raise ConfigError("移行用に起動を停止しています。移行計画を確認してください。")
        await prepare(data,guild)
        print("検証DB WAL・整合性 OK")
        print(" / ".join(key+(" 設定済み" if value else " 未設定") for key,value in
              (("DISCORD_TOKEN",token),("GUILD_ID",guild),("DISCORD_APPLICATION_ID",app))))
        if not (args.invite or args.connect):
            return 0
        if not guild:
            raise ConfigError("検証サーバーのGUILD_IDを指定してください。")
        if args.invite and app:
            print(invite(app,guild))
            return 0
        if not token:
            raise ConfigError("検証BotのDISCORD_TOKENが必要です。")
        config=Config(token,guild,"Hibiki ・ 検証",data,logs)
        configure(config)
        async with LiveBot(config,app) as client:
            if args.invite:
                # Resolve the application ID via bot authentication only, without a gateway or sync.
                async with discord.Client(intents=discord.Intents.none()) as lookup:
                    await lookup.login(token)
                    print(invite(lookup.application_id,guild))
                return 0
            await client.start(token,reconnect=True)
    return 0


def main():
    parser=argparse.ArgumentParser()
    mode=parser.add_mutually_exclusive_group()
    mode.add_argument("--invite",action="store_true")
    mode.add_argument("--connect",action="store_true")
    args=parser.parse_args()
    try:
        return asyncio.run(session(args))
    except (KeyboardInterrupt,asyncio.CancelledError):
        return 0
    except ConfigError as exc:
        print(exc)
    except discord.LoginFailure:
        print("検証Botの認証に失敗しました。")
    except discord.PrivilegedIntentsRequired:
        print("特権Intentが許可されていません。")
    except discord.Forbidden:
        print("招待状況と権限を確認してください。")
    except Exception as exc:
        print("検証中止",type(exc).__name__)
    return 2


if __name__=="__main__":
    raise SystemExit(main())
