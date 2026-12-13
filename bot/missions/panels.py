import time
from copy import deepcopy

import discord

from bot.access import Panel, authorize, failure, private
from bot.extensions.core import card
from .model import NAMES
from .store import validate
from .views import cog, reward, unit

FLAGS = {"complete": "ミッション達成", "daily": "デイリー報酬", "available": "受取可能通知"}


async def notices(i, **kwargs):
    prefs = await cog(i).prefs(i.user.id, **kwargs)
    lines = [f"{label}　**{'ON' if prefs[key] else 'OFF'}**" for key, label in FLAGS.items()]
    dest = prefs["destination"]
    lines.append("通知先　" + ("DM" if dest == "dm" else f"<#{dest}>"))
    lines.append("チャンネル通知には統計の公開が必要です。")
    await i.response.edit_message(embed=card(i.client, "ミッション通知", "\n".join(lines)),
                                  view=Alerts(i.user.id))


class Alerts(Panel):
    @discord.ui.select(placeholder="通知のON / OFFを切り替え", options=[
        discord.SelectOption(label=v, value=k) for k, v in FLAGS.items()])
    async def toggle(self, i, select):
        key = select.values[0]
        current = await cog(i).prefs(self.owner)
        await notices(i, **{key: not current[key]})

    @discord.ui.select(cls=discord.ui.ChannelSelect, channel_types=[discord.ChannelType.text],
                       placeholder="通知先チャンネル")
    async def channel(self, i, select):
        ch = i.guild.get_channel(select.values[0].id)
        if not ch or not ch.permissions_for(i.user).send_messages or not ch.permissions_for(i.user).view_channel:
            return await private(i, "送信できるチャンネルを指定してください。")
        if not await i.client.get_cog("ActivityStats").ledger.visibility(self.owner):
            return await private(i, "非公開中はDMをご利用ください。")
        await notices(i, destination=str(ch.id))

    @discord.ui.button(label="DMに戻す")
    async def dm(self, i, button):
        await notices(i, destination="dm")

    @discord.ui.button(label="個人設定")
    async def back(self, i, button):
        from bot.extensions.core import Settings, preferences
        compact = await i.client.db.compact(i.guild_id, self.owner)
        await i.response.edit_message(embed=await preferences(i.client, compact, self.owner),
                                      view=Settings(self.owner))


def describe(cfg, symbol, kind):
    difficulty = ("低", "標準", "高")[cfg["difficulty"]-1]
    return (("ON" if cfg["enabled"] else "OFF") + "　" + reward(cfg["xp"], cfg["coins"], symbol)
            + (f"　難易度 {difficulty}" if kind != "check" else ""))


async def dashboard(i, kind="day", *, deferred=False):
    store = cog(i).store
    now = int(time.time())
    current, future, rev, end, rows = await store.settings(kind, now)
    issued, status, errors = await store.overview(kind, now)
    symbol = await unit(i)
    lines = ["現在　"+describe(current, symbol, kind), "次回　"+describe(future, symbol, kind),
             f"次回更新 <t:{end}:R>", "", f"期間内の発行　{issued[0]}件　{reward(issued[1], issued[2], symbol)}"]
    from bot.analytics.privacy import groups
    from .model import bounds
    start=bounds(kind,now)[0]
    shown=await groups(i,"SELECT member,1 FROM mission_rewards WHERE guild=? AND kind=? AND stamp>=?",(kind,start),True)
    if not shown:
        lines[-1]="期間内の発行　データ不足"
    if kind != "check":
        total, done, claimed = status
        lines.append(f"達成率 {done/max(1,total):.1%}（{done}/{total}）　受取 {claimed}/{done}件")
        if not shown or not total:
            lines[-1]="達成率・受取　データ不足"
        lines.append("次回のテンプレート基準値（0は停止）")
        lines.append(" ・ ".join(f"{title} {future['templates'].get(code, base)}"
                                for code, title, _, base in rows if not (kind == "day" and code == "days")))
    lines.append("\n直近のエラー" if errors else "\nエラーなし")
    for stamp, op, error in errors:
        lines.append(f"<t:{stamp}:f>　{op}　{error}")
    edit=i.edit_original_response if deferred else i.response.edit_message
    await edit(embed=card(i.client, NAMES[kind]+"管理", "\n".join(lines)),
                                  view=Admin(i.user.id, kind, future, rev, end, rows))


class Admin(Panel):
    def __init__(self, owner, kind, cfg, rev, end, rows):
        super().__init__(owner, admin="missions")
        self.kind, self.cfg, self.rev, self.end, self.rows = kind, cfg, rev, end, rows
        if kind == "check":
            self.remove_item(self.template)
        else:
            self.template.options = [discord.SelectOption(label=title, value=code)
                                     for code, title, _, _ in rows if not (kind == "day" and code == "days")]

    @discord.ui.select(placeholder="報酬の種類", options=[
        discord.SelectOption(label=v, value=k) for k, v in NAMES.items()])
    async def select_period(self, i, select):
        await dashboard(i, select.values[0])

    @discord.ui.select(placeholder="テンプレート・条件を変更")
    async def template(self, i, select):
        await i.response.send_modal(Edit(self, select.values[0]))

    @discord.ui.button(label="次回の設定", style=discord.ButtonStyle.primary)
    async def edit(self, i, button):
        await i.response.send_modal(Edit(self))

    @discord.ui.button(label="更新")
    async def refresh(self, i, button):
        await dashboard(i, self.kind)


class Edit(discord.ui.Modal):
    def __init__(self, parent, code=None):
        super().__init__(title="次回からの変更", timeout=180)
        self.panel, self.code = parent, code
        cfg = parent.cfg
        if code:
            _, title, _, base = next(r for r in parent.rows if r[0] == code)
            fields = [(f"{title}（0で停止・標準{base}）", cfg["templates"].get(code, base))]
        else:
            fields = [("有効 1 / 無効 0", int(cfg["enabled"])), ("XP総額", cfg["xp"]), ("通貨総額", cfg["coins"])]
            if parent.kind != "check":
                fields.append(("難易度 1 低 / 2 標準 / 3 高", cfg["difficulty"]))
        for label, val in fields:
            self.add_item(discord.ui.TextInput(label=label, default=str(val), max_length=6))

    async def interaction_check(self, i):
        return await authorize(i, owner=self.panel.owner, admin="missions")

    async def on_error(self, i, error):
        await failure(i, error)

    async def on_submit(self, i):
        p = self.panel
        cfg = deepcopy(p.cfg)
        note = ""
        try:
            values = [int(field.value) for field in self.children]
            if self.code:
                cfg["templates"][self.code] = values[0]
                note = f"\n{self.children[0].label} → {values[0]}"
            else:
                cfg.update(zip(("enabled", "xp", "coins", "difficulty"), values))
            validate(p.kind, cfg, p.rows)
        except ValueError:
            return await private(i, "数値範囲または有効テンプレート数を確認してください。")
        body = "現在の予定\n"+describe(p.cfg,await unit(i),p.kind)+"\n\n変更後\n"+describe(cfg, await unit(i), p.kind) + note + f"\n適用 <t:{p.end}:f>"
        await i.response.edit_message(embed=card(i.client, NAMES[p.kind]+"変更確認", body),
                                      view=Confirm(p, cfg))


class Confirm(Panel):
    def __init__(self, parent, cfg):
        super().__init__(parent.owner, admin="missions")
        self.panel, self.cfg = parent, cfg

    @discord.ui.button(label="次回から適用", style=discord.ButtonStyle.primary)
    async def apply(self, i, button):
        p = self.panel
        if not await cog(i).store.schedule(p.kind, self.cfg, self.owner, p.rev, int(time.time()), p.end):
            return await private(i, "設定または期間が更新されました。開き直してください。")
        await dashboard(i, p.kind)

    @discord.ui.button(label="キャンセル")
    async def cancel(self, i, button):
        await dashboard(i, self.panel.kind)
