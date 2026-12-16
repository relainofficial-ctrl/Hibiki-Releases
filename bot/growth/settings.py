from bot.growth import model as growth_model
import discord

from bot.access import Panel, authorize, failure, private
from bot.extensions.core import card
from .model import number, CURVES, UNIT
from .simulate import simulate
from .views import cog

MODES = {"off": "通知なし", "level": "レベルアップ", "prestige": "転生", "both": "レベルアップと転生"}


async def notices(i, **changes):
    mode, dest = await cog(i).store.settings(i.user.id, **changes)
    label = "DM" if dest == "dm" else f"<#{dest}>"
    embed = card(i.client, "育成通知", f"**{MODES[mode]}**　・　{label}\n"
                 "チャンネル通知には統計の公開が必要です。")
    await i.response.edit_message(embed=embed, view=Notifications(i.user.id))


class Notifications(Panel):
    @discord.ui.select(placeholder="通知する内容", options=[
        discord.SelectOption(label=label, value=value) for value, label in MODES.items()])
    async def mode(self, i, select):
        await notices(i, mode=select.values[0])

    @discord.ui.select(cls=discord.ui.ChannelSelect, channel_types=[discord.ChannelType.text],
                       placeholder="通知先テキストチャンネル")
    async def channel(self, i, select):
        channel = i.guild.get_channel(select.values[0].id)
        if not channel or not channel.permissions_for(i.user).view_channel or not channel.permissions_for(i.user).send_messages:
            return await private(i, "送信できるチャンネルを指定してください。")
        if not await i.client.get_cog("ActivityStats").ledger.visibility(i.user.id):
            return await private(i, "非公開中はDMを利用してください。")
        await notices(i, destination=str(channel.id))

    @discord.ui.button(label="通知先をDMにする")
    async def dm(self, i, button):
        await notices(i, destination="dm")

    @discord.ui.button(label="個人設定に戻る")
    async def back(self, i, button):
        from bot.extensions.core import Settings, preferences
        compact = await i.client.db.compact(i.guild_id, i.user.id)
        await i.response.edit_message(embed=await preferences(i.client, compact, i.user.id),
                                      view=Settings(i.user.id))


def rates(enabled, message, voice):
    daily = 30*message + 120*voice
    days = simulate(30, 120, False, message, voice)[2]
    estimate = f"{days}日" if days else "到達不可"
    return (f"育成 **{'ON' if enabled else 'OFF'}**　・　投稿 {message:,} XP　・　VC {voice:,} XP / 分\n"
            f"標準活動 30件＋120分　{daily:,} XP / 日\n"
            f"有効時の初回転生目安　{estimate}（{CURVES[growth_model.CURRENT][-1]//UNIT:,} XP）")


async def dashboard(i, *, deferred=False):
    cfg, counts, total, errors = await cog(i).store.overview()
    body = rates(*cfg[1:]) + (f"\n\n処理済 {counts.get('done', 0):,}件　・　待機 {counts.get('pending', 0):,}件"
                             f"　・　停止中の対象外 {counts.get('disabled', 0):,}件\n"
                             f"転生合計 {number(total)}回　・　エラー {counts.get('error', 0):,}件")
    from bot.reward_privacy import groups
    if not await groups(i,"SELECT member,1 FROM xp_players WHERE guild=? AND prestige!='0'"):
        body=body.replace(f"転生合計 {number(total)}回","転生合計 データ不足")
    for error, attempts, stamp in errors:
        body += f"\n<t:{stamp}:f>　{error}（試行{attempts}回）"
    edit=i.edit_original_response if deferred else i.response.edit_message
    await edit(embed=card(i.client, "育成システム", body),
                                  view=Admin(i.user.id, cfg))


class Admin(Panel):
    def __init__(self, owner, config):
        super().__init__(owner, admin="growth")
        self.config = config

    @discord.ui.button(label="報酬設定", style=discord.ButtonStyle.primary)
    async def edit(self, i, button):
        await i.response.send_modal(Rates(self.owner, self.config))

    @discord.ui.button(label="状態を更新")
    async def refresh(self, i, button):
        await dashboard(i)


class Rates(discord.ui.Modal):
    def __init__(self, owner, config):
        super().__init__(title="育成システム", timeout=180)
        self.owner, self.revision = owner, config[0]
        self.old = config[1:]
        for label, value in zip(("有効 1 / 無効 0", "有効投稿 1件のXP", "有効VC 1分のXP"), config[1:]):
            self.add_item(discord.ui.TextInput(label=label, default=str(value), max_length=6))

    async def interaction_check(self, i):
        return await authorize(i, owner=self.owner, admin="growth")

    async def on_error(self, i, error):
        await failure(i, error)

    async def on_submit(self, i):
        try:
            enabled, message, voice = (int(item.value) for item in self.children)
            if enabled not in (0, 1) or not (0 <= message <= 100000 and 0 <= voice <= 100000):
                raise ValueError
        except ValueError:
            return await private(i, "有効は0か1、報酬は0〜100,000の整数を指定してください。")
        cfg = (enabled, message, voice)
        body = "現在\n"+rates(*self.old)+"\n\n変更後\n"+rates(*cfg) + "\n\n変更後に確定する活動に適用します。停止中の活動には付与しません。"
        await i.response.edit_message(embed=card(i.client, "変更を確認", body),
                                      view=Apply(self.owner, self.revision, cfg))


class Apply(Panel):
    def __init__(self, owner, revision, cfg):
        super().__init__(owner, admin="growth")
        self.revision, self.cfg = revision, cfg

    @discord.ui.button(label="変更を適用", style=discord.ButtonStyle.primary)
    async def apply(self, i, button):
        await i.client.get_cog("ActivityStats").sample()
        if not await cog(i).store.configure(self.revision, *self.cfg):
            return await private(i, "設定が更新されました。開き直してください。")
        await dashboard(i)

    @discord.ui.button(label="キャンセル")
    async def cancel(self, i, button):
        await dashboard(i)
