"""Keep panel actions independent of Discord's guild command list."""
import logging
from types import MappingProxyType

import discord

from .config import ConfigError

SLASH = frozenset("admin menu help ping".split())
PANEL_ONLY = frozenset("status settings stats level prestige wallet daily mission shop "
                       "inventory collection profile achievement title season rank analytics".split())
ACTIONS = SLASH | PANEL_ONLY


def chat(command):
    return (isinstance(command, discord.app_commands.Command)
            or getattr(command, "type", None) == discord.AppCommandType.chat_input)


def command_set(commands):
    items = list(commands)
    return len(items) == len(SLASH) and all(map(chat, items)) and {c.name for c in items} == SLASH


def bind_actions(bot):
    tree = bot.tree
    items = tree.get_commands(guild=bot.target)
    actions = {c.name: c for c in items}
    if (tree.get_commands() or len(items) != len(ACTIONS) or actions.keys() != ACTIONS
            or not all(isinstance(c, discord.app_commands.Command) for c in items)):
        raise ConfigError("パネルの機能構成が一致しません。")
    for name in PANEL_ONLY:
        tree.remove_command(name, guild=bot.target)
    if not command_set(tree.get_commands(guild=bot.target)):
        raise ConfigError("ローカルコマンドの構成が一致しません。")
    return MappingProxyType(actions)


async def synchronize(bot):
    tree, guild = bot.tree, bot.target
    if not command_set(tree.get_commands(guild=guild)) or bot.actions.keys() != ACTIONS:
        raise ConfigError("同期前の機能検査に失敗しました。")
    existing = await tree.fetch_commands(guild=guild)
    if any(c.name not in ACTIONS or not chat(c) for c in existing):
        raise ConfigError("対象外のコマンドがあるため同期を中止しました。")
    # Hibiki registers guild commands only. Never overwrite a global list.
    if any(chat(c) and c.name in ACTIONS for c in await tree.fetch_commands()):
        raise ConfigError("同名のグローバルコマンドがあります。アプリの登録範囲を確認してください。")
    result = await tree.sync(guild=guild)
    if not command_set(result) or not command_set(await tree.fetch_commands(guild=guild)):
        raise ConfigError("Discord側のコマンド照合に失敗しました。")
    logging.info("コマンド登録 %d件 ・ パネル専用 %d件 ・ 再照合済み", len(result), len(PANEL_ONLY))
