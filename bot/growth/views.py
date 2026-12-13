from dataclasses import replace

import discord

from bot.access import Panel, private
from bot.extensions.core import card
from bot.seasons.views import Ranking
from .badge import attachment, style
from .model import CURVES, advance, gauge, number, xp_text


def cog(i):
    return i.client.get_cog("Growth")


def level_card(bot, profile):
    p, total, season, key = profile
    title, color = style(p.prestige)
    curve = CURVES[p.curve]
    if p.level == 100:
        local = "転生可能　・　超過 " + xp_text(p.progress-curve[-1]) + " XP"
        bar = gauge(1, 1)
    else:
        start, end = curve[p.level-1:p.level+1]
        local = f"次のレベルまで **{xp_text(end-p.progress)} XP**"
        bar = gauge(p.progress-start, end-start)
    embed = card(bot, f"Lv.{p.level}　{title}", f"{bar}\n{local}")
    embed.colour = discord.Colour(color)
    embed.set_thumbnail(url="attachment://badge.png")
    embed.add_field(name="累計 XP", value=xp_text(total))
    embed.add_field(name=f"シーズン {key}", value=xp_text(season))
    embed.add_field(name="転生回数", value=number(p.prestige))
    embed.add_field(name="現在の XP ・ 転生進捗", inline=False,
                    value=f"{gauge(p.progress, curve[-1])}　{xp_text(p.progress)} / {xp_text(curve[-1])} XP")
    return embed


async def prestige_screen(i):
    player = (await cog(i).store.profile(i.user.id))[0]
    cost = CURVES[player.curve][-1]
    ready = player.level == 100
    status = "転生可能" if ready else f"あと {xp_text(cost-player.progress)} XP"
    mode = "ON" if player.automatic else "OFF"
    body = (f"Lv.{player.level}　・　転生 {number(player.prestige)}回　・　自動 {mode}\n"
            f"Lv.100 で転生　{status}\n{gauge(player.progress, cost)}　"
            f"{xp_text(player.progress)} / {xp_text(cost)} XP")
    if ready:
        after = advance(player, manual=True)
        body += f"\n\n転生後　Lv.{after.level}　・　{xp_text(after.progress)} XP"
    await i.edit_original_response(embed=card(i.client, "転生", body), view=Prestige(i.user.id, player))


class Prestige(Panel):
    def __init__(self, owner, player):
        super().__init__(owner)
        self.player = player
        self.manual.disabled = player.automatic or player.level < 100
        self.toggle.label = "自動転生をOFF" if player.automatic else "自動転生をON"

    async def preview(self, i, manual):
        p = self.player
        new = advance(p, manual=True) if manual else advance(replace(p, automatic=not p.automatic))
        title = "手動転生の確認" if manual else self.toggle.label + "に変更"
        body = (f"転生 {number(p.prestige)} → **{number(new.prestige)}回**\n"
                f"Lv.{p.level} → **Lv.{new.level}**　・　残り {xp_text(new.progress)} XP\n"
                "累計・シーズンXPは維持されます。")
        await i.response.edit_message(embed=card(i.client, title, body),
                                      view=Confirm(self.owner, p.revision, manual))

    @discord.ui.button(label="手動転生", style=discord.ButtonStyle.primary)
    async def manual(self, i, button):
        await self.preview(i, True)

    @discord.ui.button(label="自動転生")
    async def toggle(self, i, button):
        await self.preview(i, False)

    @discord.ui.button(label="転生履歴")
    async def history(self, i, button):
        await i.response.defer()
        await History(self.owner).render(i)


class Confirm(Panel):
    def __init__(self, owner, revision, manual):
        super().__init__(owner)
        self.revision, self.manual = revision, manual

    @discord.ui.button(label="確定", style=discord.ButtonStyle.primary)
    async def apply(self, i, button):
        await i.response.defer()
        result = await cog(i).store.change(self.owner, self.revision, manual=self.manual)
        await prestige_screen(i)
        if not result:
            await private(i, "状態が更新されました。内容を再確認してください。")
        else:
            await cog(i).notify(self.owner, *result)

    @discord.ui.button(label="キャンセル")
    async def cancel(self, i, button):
        await i.response.defer()
        await prestige_screen(i)


class History(Panel):
    def __init__(self, owner):
        super().__init__(owner)
        self.page = 0

    async def render(self, i):
        rows = await cog(i).store.history(self.owner, self.page)
        lines = []
        for stamp, first, last, auto, rest in rows[:5]:
            cycles = number(int(first)) if first == last else f"{number(int(first))}〜{number(int(last))}"
            lines.append(f"<t:{stamp}:f>　{'自動' if auto else '手動'}　{cycles}回目　残り {xp_text(int(rest))} XP")
        self.prev.disabled = self.page == 0
        self.next.disabled = len(rows) <= 5
        await i.edit_original_response(embed=card(i.client, "転生履歴", "\n".join(lines) or "履歴なし"), view=self)

    @discord.ui.button(label="前へ")
    async def prev(self, i, button):
        await i.response.defer()
        self.page = max(0, self.page-1)
        await self.render(i)

    @discord.ui.button(label="次へ")
    async def next(self, i, button):
        await i.response.defer()
        self.page += 1
        await self.render(i)

    @discord.ui.button(label="戻る")
    async def back(self, i, button):
        await i.response.defer()
        await prestige_screen(i)
