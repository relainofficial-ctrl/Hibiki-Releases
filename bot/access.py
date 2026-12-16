import logging
import time
from contextvars import ContextVar

import discord
from discord import app_commands
from bot.permissions import can, requires

screen_path=ContextVar('screen_path',default=None)


async def private(interaction, text):
    try:
        if interaction.response.is_done():
            await interaction.followup.send(text, ephemeral=True)
        else:
            await interaction.response.send_message(text, ephemeral=True)
    except discord.HTTPException:
        logging.warning("応答を送信できませんでした。")


async def authorize(interaction, *, admin=False, owner=None):
    if getattr(getattr(interaction.client, "db", None), "paused", False) is True:
        await private(interaction, "メンテナンス中です。再開後にお試しください。")
        return False
    if interaction.guild_id != interaction.client.config.guild_id:
        await private(interaction, "このサーバーでは利用できません。")
    elif owner is not None and interaction.user.id != owner:
        await private(interaction, "操作できるのは実行者だけです。")
    elif admin and not await can(interaction,admin):
        await private(interaction, "管理者権限が必要です。")
    else:
        return True
    return False


async def failure(interaction, error):
    logging.error("操作失敗 %s", type(getattr(error, "original", error)).__name__)
    await private(interaction, "処理に失敗しました。時間をおいて再度お試しください。")


async def edit_image(i, *, fallback=None, **kwargs):
    """Retry only the message edit, never the command or the transaction."""
    try:
        return await i.edit_original_response(**kwargs)
    except discord.HTTPException as exc:
        if exc.status not in (400, 403, 413) or exc.code in (10062,10015):
            raise
        embed=fallback if fallback is not None else kwargs.get("embed")
        if embed is not None:
            embed=embed.copy()
            embed.set_image(url=None)
            embed.set_thumbnail(url=None)
        kwargs.update(attachments=[],embed=embed,content="画像を送信できません。添付権限とサイズをご確認ください。")
        if embed is None:
            # A profile draft must never be saved without showing the actual preview.
            kwargs["view"]=None
        return await i.edit_original_response(**kwargs)


class Tree(app_commands.CommandTree):
    async def interaction_check(self, interaction):
        return await authorize(interaction)

    async def on_error(self, interaction, error):
        if isinstance(error, app_commands.CheckFailure):
            await private(interaction, "この操作に必要な権限がありません。")
        else:
            await failure(interaction, error)


class Panel(discord.ui.View):
    def __init__(self, owner, *, admin=False):
        super().__init__(timeout=180)
        self.owner = owner
        self.path = None if admin else screen_path.get()
        self.admin = admin
        self.navigation = admin
        self.deadline = int(time.time())+180

    def to_components(self):
        if self.path and not self.admin:
            from bot.panels import user_navigation
            user_navigation(self,*self.path)
        if self.navigation:
            from bot.extensions.navigation import navigation
            self.navigation=False
            navigation(self)
        for item in self.children:
            value=getattr(item,"custom_id",None)
            if value and len(value)<=75 and not value.startswith("panel."):
                item.custom_id=f"panel.{int(self.deadline)}.{value}"
        rows=super().to_components()
        order={"ホーム":1,"戻る":2,"更新":3}
        # Discord allows five buttons per row. Keep navigation together at the bottom.
        nav=[b for row in rows for b in row["components"] if b.get("label") in order]
        if nav:
            other=[dict(row,components=[b for b in row["components"] if b not in nav]) for row in rows]
            other=[row for row in other if row["components"]]
            nav.sort(key=lambda b:order[b["label"]])
            if len(other)<5 and len(nav)<=5:
                rows=other+[dict(type=1,components=nav)]
            elif other and all(b["type"]==2 for b in other[-1]["components"]) and len(other[-1]["components"])+len(nav)<=5:
                other[-1]["components"].extend(nav)
                rows=other
            else:
                for row in rows:
                    row["components"].sort(key=lambda b:order.get(b.get("label"),0))
        from bot.content import UI
        for row in rows:
            for component in row["components"]:
                for attr in ("label","placeholder"):
                    if attr in component:
                        component[attr]=UI["controls"].get(component[attr],component[attr])
        return rows

    async def interaction_check(self, interaction):
        if time.time()>=self.deadline:
            if not getattr(interaction,"data",None):
                await private(interaction,"操作期限が切れました。常設パネルから開き直してください。")
            return False
        valid=await authorize(interaction, owner=self.owner, admin=self.admin)
        if valid:
            screen_path.set(self.path)
        return valid

    async def on_error(self, interaction, error, item):
        await failure(interaction, error)
