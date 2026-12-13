import discord
from bot.choices import guild_field, value as input_value

from bot.access import Panel, authorize, failure, private
from bot.extensions.core import card


def summary(cfg):
    def switch(key):
        return "ON" if cfg[key] else "OFF"
    return (f"メッセージ **{switch('messages')}**　・　VC **{switch('voice')}**\n"
            f"クールダウン {cfg['cooldown']}秒　・　類似判定 {cfg['repeat']}秒\n"
            f"記号などの短文 {cfg['short']}件 / 30秒\n"
            f"VC {cfg['minimum']}人以上　・　入室待機 {cfg['warmup']}秒\n"
            f"除外チャンネル {len(cfg['channels'])}　・　除外ロール {len(cfg['roles'])}\n"
            f"明細保持 {cfg['days']}日　・　集計値は維持")


async def show(i, *, deferred=False):
    cog = i.client.get_cog("ActivityStats")
    ledger = cog.ledger
    embed = card(i.client, "活動統計設定", summary(ledger.cfg))
    status = "接続中" if cog.connected else "接続待ち"
    from bot.analytics.store import Analytics
    analytics=getattr(i.client.get_cog("AnalyticsSystem"),"store",None)
    minimum=(await analytics.config())[1] if isinstance(analytics,Analytics) else float("inf")
    count=f"{len(ledger.sessions)}人" if len(ledger.sessions)>=minimum else "データ不足"
    embed.add_field(name="収集状態", value=f"{status}　・　VC集計対象 {count}")
    if ledger.cursor is not None:
        embed.add_field(name="VC最終確認", value=f"<t:{ledger.cursor}:R>")
    edit=i.edit_original_response if deferred else i.response.edit_message
    await edit(embed=embed, view=Dashboard(i.user.id))


class Dashboard(Panel):
    def __init__(self, owner):
        super().__init__(owner, admin="activity")

    @discord.ui.select(placeholder="設定を編集", options=[
        discord.SelectOption(label="集計の切替・明細保持", value="main"),
        discord.SelectOption(label="有効判定・不正対策", value="limits"),
        discord.SelectOption(label="チャンネル・ロール除外", value="exclude")])
    async def choose(self, i, select):
        await i.response.send_modal(Edit(self.owner, i.client.get_cog("ActivityStats").ledger, select.values[0]))

    @discord.ui.button(label="更新")
    async def refresh(self, i, button):
        await show(i)


FIELDS = {
    "main": [("messages", "メッセージ集計", 0, 1), ("voice", "VC集計", 0, 1),
             ("days", "明細保存日数", 31, 3650)],
    "limits": [("cooldown", "投稿クールダウン秒", 0, 3600), ("repeat", "重複・類似判定秒", 1, 600),
               ("short", "記号などの短文回数", 2, 20), ("minimum", "VC最低人数", 1, 99),
               ("warmup", "VC入室待機秒", 1, 600)],
    "exclude": [("channels", "除外チャンネルID", 0, 0), ("roles", "除外ロールID", 0, 0)]}


class Edit(discord.ui.Modal):
    def __init__(self, owner, ledger, group):
        super().__init__(title="活動統計設定", timeout=180)
        self.owner, self.ledger, self.rev = owner, ledger, ledger.revision
        self.fields = FIELDS[group]
        for key, name, low, high in self.fields:
            value = ledger.cfg[key]
            if not high:
                self.add_item(guild_field(name.removesuffix("ID"),value,role=key=="roles",multiple=True))
                continue
            hint = "0 OFF / 1 ON" if high == 1 else f"{low}〜{high}" if high else "半角カンマ区切り"
            default = str(int(value)) if high else ",".join(map(str, value))
            self.add_item(discord.ui.TextInput(label=f"{name}（{hint}）", default=default,
                                               required=bool(high), max_length=5 if high else 500))

    async def interaction_check(self, i):
        return await authorize(i, owner=self.owner, admin="activity")

    async def on_error(self, i, error):
        await failure(i, error)

    async def on_submit(self, i):
        cfg = self.ledger.cfg.copy()
        try:
            for item, (key, _, low, high) in zip(self.children, self.fields):
                if high:
                    number = int(item.value)
                    if not low <= number <= high:
                        raise ValueError
                    cfg[key] = bool(number) if high == 1 else number
                else:
                    ids = list(dict.fromkeys(int(x.strip()) for x in input_value(item).split(",") if x.strip()))
                    lookup = i.guild.get_role if key == "roles" else i.guild.get_channel_or_thread
                    if any(not lookup(x) for x in ids):
                        raise ValueError
                    cfg[key] = ids
        except ValueError:
            return await private(i, "数値の範囲とサーバー内のIDを確認してください。")
        info = "現在\n"+summary(self.ledger.cfg)+"\n\n変更後\n"+summary(cfg) + "\n\n保持期間を短縮すると古い明細が削除されます。"
        for key, name in (("channels", "チャンネル"), ("roles", "ロール")):
            if cfg[key]:
                info += f"\n{name}　" + ", ".join(map(str, cfg[key]))
        await i.response.edit_message(embed=card(i.client, "変更内容の確認", info),
                                      view=Confirm(self.owner, self.rev, cfg))


class Confirm(Panel):
    def __init__(self, owner, rev, cfg):
        super().__init__(owner, admin="activity")
        self.rev, self.cfg = rev, cfg

    @discord.ui.button(label="変更を適用", style=discord.ButtonStyle.primary)
    async def apply(self, i, button):
        import time
        cog = i.client.get_cog("ActivityStats")
        await cog.sample()
        if not await cog.ledger.save(self.rev, self.cfg):
            return await private(i, "設定が更新されました。開き直してください。")
        await cog.sample()
        await cog.ledger.prune(int(time.time()))
        await show(i)

    @discord.ui.button(label="キャンセル")
    async def cancel(self, i, button):
        await show(i)
