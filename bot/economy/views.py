import asyncio

import discord
from bot.access import edit_image

from bot.access import Panel
from bot.extensions.core import card
from bot.growth.model import number
from .chart import graph
from .model import SOURCES as REWARDS

SOURCES = {**REWARDS,"shop":"ショップ","salvage":"アイテム分解","achievement":"実績"}


def bank(i):
    return i.client.get_cog("Currency").bank


def breakdown(values, sign):
    text = "\n".join(f"{discord.utils.escape_markdown(SOURCES.get(key, key))}  {sign}{number(value)}"
                     for key, value in values.most_common())
    return (text[:1000] + "…" if len(text) > 1000 else text) or "なし"


class WalletView(Panel):
    def __init__(self, owner):
        super().__init__(owner)
        self.page = 0

    async def render(self, i):
        data = await bank(i).report(self.owner)
        cfg, w = data["config"], data["wallet"]
        body = f"## {number(w.balance)} {cfg.unit}\nVC端数　{w.fraction}/60 {cfg.unit}"
        embed = card(i.client, f"{cfg.icon}　{cfg.name} ウォレット", body)
        for title, val in (("本日の獲得", data["today"]), ("今月の獲得", data["month"]),
                           ("累計獲得", w.earned), ("累計消費", w.spent)):
            embed.add_field(name=title, value=f"{number(val)} {cfg.unit}")
        embed.add_field(name="獲得元", value=breakdown(data["credits"], "＋"))
        embed.add_field(name="消費先", value=breakdown(data["debits"], "−"))
        embed.set_image(url="attachment://wallet.png")
        try:
            png = await asyncio.to_thread(graph, data)
        except (ValueError, OSError, RuntimeError):
            embed.set_image(url=None)
            return await i.edit_original_response(embed=embed,attachments=[],view=self)
        self.prev.disabled = self.next.disabled = True
        self.history.disabled = False
        await edit_image(i, embed=embed, view=self, attachments=[discord.File(png, filename="wallet.png")])

    async def transactions(self, i):
        rows = await bank(i).history(self.owner, self.page)
        cfg = await bank(i).config()
        self.prev.disabled = self.page == 0
        self.next.disabled = len(rows) <= 5
        self.history.disabled = True
        lines = []
        for stamp, kind, source, amount, after, remainder in rows[:5]:
            sign = "＋" if kind == "credit" else "−"
            label = discord.utils.escape_markdown(SOURCES.get(source, source))
            delta = f"{sign}{number(int(amount))} {cfg.unit}"
            if source == "valid_voice" and not int(amount):
                delta = f"端数 {remainder}/60"
            lines.append(f"<t:{stamp}:f>　{label}\n**{delta}**　残高 {number(int(after))} {cfg.unit}")
        embed = card(i.client, f"{cfg.icon}　取引履歴　{self.page+1}", "\n\n".join(lines) or "履歴なし")
        await i.edit_original_response(embed=embed, view=self, attachments=[])

    @discord.ui.button(label="ウォレット", style=discord.ButtonStyle.primary)
    async def home(self, i, button):
        await i.response.defer()
        await self.render(i)

    @discord.ui.button(label="取引履歴")
    async def history(self, i, button):
        await i.response.defer()
        self.page = 0
        await self.transactions(i)

    @discord.ui.button(label="前へ", disabled=True)
    async def prev(self, i, button):
        await i.response.defer()
        self.page = max(0, self.page-1)
        await self.transactions(i)

    @discord.ui.button(label="次へ", disabled=True)
    async def next(self, i, button):
        await i.response.defer()
        self.page += 1
        await self.transactions(i)


async def preferences(i, **changes):
    public, notify = await bank(i).preferences(i.user.id, **changes)
    if "public" in changes:
        i.client.get_cog("Profiles").renderer.invalidate(i.user.id)
    scope = "ランキング・公開プロフィールに表示" if public else "自分のみ"
    body = f"通貨情報　**{scope}**\n獲得通知（DM）　**{'ON' if notify else 'OFF'}**"
    if changes.get("public") and not public:
        body += "\n統計が非公開のため、通貨情報も非公開です。"
    await i.response.edit_message(embed=card(i.client, "通貨設定", body), view=Privacy(i.user.id))
    if "public" in changes:
        i.client.dispatch("rank_visibility_changed",i)


class Privacy(Panel):
    @discord.ui.select(placeholder="通貨情報の公開範囲", options=[
        discord.SelectOption(label="自分のみ", value="off"),
        discord.SelectOption(label="ランキング・公開プロフィールに表示", value="on")])
    async def scope(self, i, select):
        await preferences(i, public=select.values[0] == "on")

    @discord.ui.select(placeholder="通貨獲得通知（DM）", options=[
        discord.SelectOption(label="通知しない", value="off"),
        discord.SelectOption(label="通知する", value="on")])
    async def notice(self, i, select):
        await preferences(i, notify=select.values[0] == "on")

    @discord.ui.button(label="個人設定に戻る")
    async def back(self, i, button):
        from bot.extensions.core import Settings, preferences as profile
        compact = await i.client.db.compact(i.guild_id, self.owner)
        await i.response.edit_message(embed=await profile(i.client, compact, self.owner),
                                      view=Settings(self.owner))
