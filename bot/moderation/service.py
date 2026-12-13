import asyncio
import logging
import time
from datetime import timedelta

import discord
from discord.ext import commands, tasks

from .rules import Activity, AUDIT, Detector, LABEL
from .store import Store


def excluded(cfg, member, channel=None):
    return (member.bot or any(r.id in cfg["roles"] for r in member.roles)
            or (channel is not None and (channel.id in cfg["channels"]
                or getattr(channel, "parent_id", None) in cfg["channels"])))


async def enforce(message, action, cfg):
    guild = message.guild
    member = guild.get_member(message.author.id)
    me = guild.me
    if not me or not member or excluded(cfg, member, message.channel):
        return "対象外・情報不足"
    if (not guild.owner_id or member.id == guild.owner_id or member.guild_permissions.administrator
            or member.top_role >= me.top_role):
        return "保護対象・階層不足"
    perms = me.guild_permissions
    try:
        if action == "delete":
            if not message.channel.permissions_for(me).manage_messages:
                return "権限不足"
            await message.delete()
        elif action == "warn":
            await member.send(f"「{guild.name}」で投稿ルール違反を検知しました。投稿内容をご確認ください。",
                              allowed_mentions=discord.AllowedMentions.none())
        elif action == "timeout":
            if not perms.moderate_members:
                return "権限不足"
            if member.is_timed_out():
                return "既にタイムアウト中"
            await member.timeout(timedelta(minutes=cfg["minutes"]), reason="自動モデレーション")
        elif action == "kick":
            if not perms.kick_members:
                return "権限不足"
            await member.kick(reason="自動モデレーション")
        elif action == "ban":
            if not perms.ban_members:
                return "権限不足"
            await member.ban(reason="自動モデレーション", delete_message_seconds=0)
        else:
            return "通知のみ"
        return "成功"
    except discord.Forbidden:
        return "拒否・権限不足"
    except discord.NotFound:
        return "対象なし"
    except (discord.HTTPException, discord.RateLimited, OSError, asyncio.TimeoutError):
        return "通信失敗・再実行なし"


class Moderation(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.store = Store(bot.db, bot.target.id)
        self.detector = Detector()
        self.edits = asyncio.Semaphore(3)
        self.next_alert = 0
        self.suppressed = 0
        self.slots = asyncio.Semaphore(3)
        self.busy = set()

    async def cog_load(self):
        await self.store.load()
        if not getattr(self.bot,"moderation_verified",True):
            self.store.config["test"]=True
        self.cleanup.start()
        self.expire.start()

    def cog_unload(self):
        self.cleanup.cancel()
        self.expire.cancel()

    @tasks.loop(seconds=60)
    async def expire(self):
        self.detector.expire(time.time())

    @tasks.loop(hours=1)
    async def cleanup(self):
        try:
            await self.store.prune()
        except Exception as exc:
            logging.error("履歴整理失敗 %s", type(exc).__name__)

    def accepts(self, guild):
        return guild is not None and guild.id == self.bot.target.id

    @commands.Cog.listener()
    async def on_message(self, message):
        if (not self.accepts(message.guild) or message.webhook_id or message.author.bot
                or message.author.id == self.bot.user.id
                or message.type not in (discord.MessageType.default, discord.MessageType.reply)):
            return
        member = message.guild.get_member(message.author.id)
        if not member or excluded(self.store.config, member, message.channel):
            return
        # Backlogged Gateway events must not turn into a fresh burst on reconnect.
        age = (discord.utils.utcnow() - message.created_at).total_seconds()
        if abs(age) > 30:
            return
        hits = self.detector.message(self.store.config, member.id, message.id,
                                     message.created_at.timestamp(), message.content)
        activity = Activity(message.guild.id, member.id, message.id, hits, message.channel.id,
                            int(message.created_at.timestamp()), tuple(r.id for r in member.roles),
                            getattr(message.channel, "parent_id", None), message.content)
        self.bot.dispatch("activity_classified", activity)
        if hits:
            await self.process(message.guild, f"msg:{message.id}", member.id, hits, message)

    @commands.Cog.listener()
    async def on_raw_message_edit(self, payload):
        if payload.guild_id!=self.bot.target.id or "content" not in payload.data or not payload.data.get("edited_timestamp"):
            return
        channel=self.bot.get_channel(payload.channel_id)
        if not channel or not self.accepts(channel.guild):
            return
        try:
            async with self.edits:
                message=await asyncio.wait_for(channel.fetch_message(payload.message_id),8)
        except (discord.HTTPException,discord.RateLimited,OSError,asyncio.TimeoutError) as exc:
            logging.warning("編集検査を保留 %s",type(exc).__name__)
            return
        await self.inspect_edit(message)

    async def inspect_edit(self,message):
        if (not self.accepts(message.guild) or message.webhook_id or message.author.bot
                or message.author.id==self.bot.user.id or not message.edited_at
                or message.type not in (discord.MessageType.default,discord.MessageType.reply)):
            return
        member=message.guild.get_member(message.author.id)
        if not member or excluded(self.store.config,member,message.channel):
            return
        hits=self.detector.message(self.store.config,member.id,message.id,
                                   message.edited_at.timestamp(),message.content,edited=True)
        if hits:
            await self.process(message.guild,f"msg:{message.id}",member.id,hits,message,edited=True)

    @commands.Cog.listener()
    async def on_member_join(self, member):
        if not self.accepts(member.guild) or excluded(self.store.config, member):
            return
        stamp = int(member.joined_at.timestamp() * 1000) if member.joined_at else 0
        event = f"join:{member.id}:{stamp}"
        hit = self.detector.burst(self.store.config, "join", 0, event, time.time())
        if hit:
            await self.process(member.guild, event, member.id, (hit,))

    @commands.Cog.listener()
    async def on_audit_log_entry_create(self, entry):
        if not self.accepts(entry.guild) or entry.action.name not in AUDIT:
            return
        try:
            await self.inspect_audit(entry)
        except (discord.HTTPException,discord.RateLimited,OSError,AttributeError,TypeError) as exc:
            logging.warning("監査情報不足・処罰なし %s",type(exc).__name__)
            app=self.bot.get_cog("AnalyticsSystem")
            if app:
                await app.store.log("audit",type(exc).__name__)

    async def inspect_audit(self,entry):
        actor = entry.user_id
        member = entry.guild.get_member(actor) if actor else None
        if (actor == self.bot.user.id or (entry.user and entry.user.bot)
                or (member and excluded(self.store.config, member))):
            return
        if entry.action.name.startswith("channel_") and getattr(entry.target, "id", None) in self.store.config["channels"]:
            return
        delayed = abs((discord.utils.utcnow() - entry.created_at).total_seconds()) > 10
        detail = "実行者不明" if not actor else "監査遅延" if delayed else "要確認"
        hit = self.detector.burst(self.store.config, entry.action.name, actor, entry.id,
                                  time.time(), detail)
        if hit:
            await self.process(entry.guild, f"audit:{entry.id}", actor or "不明", (hit,))

    async def process(self, guild, event, actor, hits, message=None, edited=False):
        revision = self.store.revision
        cfg = self.store.config
        claimed = await self.store.claim(event, actor, hits, revision, int(time.time()),
                                         message.channel.id if message else None, edited)
        if not claimed:
            return
        hit, action, result, reason = claimed
        if result == "処理中":
            if actor in self.busy or self.slots.locked():
                result = "処理集中・抑制"
            elif (not message or not hit.certain or cfg["test"] or not getattr(self.bot,"moderation_verified",True) or revision != self.store.revision
                  or abs((discord.utils.utcnow() - (message.edited_at if edited else message.created_at)).total_seconds()) > 30):
                result = "設定変更・根拠不足"
            else:
                self.busy.add(actor)
                try:
                    async with self.slots:
                        result = await enforce(message, action, cfg)
                except Exception as exc:
                    logging.error("処罰処理失敗 %s", type(exc).__name__)
                    result = "失敗・再実行なし"
                finally:
                    self.busy.discard(actor)
            await self.store.finish(event, action if result == "成功" else "none", result)
        if not cfg["test"] and self.store.revision == revision:
            await self.notify(guild, f"対象 {actor} ｜ 重大度 {hit.level} ｜ {reason}\n"
                                     f"予定 {LABEL[action]} ｜ {result}")

    async def notify(self, guild, text):
        channel = guild.get_channel(self.store.config["channel"])
        if not channel:
            logging.warning("モデレーション通知先未設定・取得不可")
            return
        now = time.monotonic()
        if now < self.next_alert:
            self.suppressed += 1
            return
        self.next_alert = now + 5
        if self.suppressed:
            text += f"\n直前の通知省略 {self.suppressed}件"
            self.suppressed = 0
        try:
            await channel.send(embed=discord.Embed(title="モデレーション", description=text,
                                                   colour=0x5266CF),
                               allowed_mentions=discord.AllowedMentions.none())
        except (discord.HTTPException, discord.RateLimited, OSError, AttributeError):
            logging.warning("モデレーション通知失敗")


async def setup(bot):
    await bot.add_cog(Moderation(bot))
