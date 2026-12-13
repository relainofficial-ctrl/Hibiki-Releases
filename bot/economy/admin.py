import discord
from dataclasses import replace

from bot.access import Panel, authorize, failure, private
from bot.extensions.core import card
from bot.growth.model import number
from .views import bank, breakdown


def describe(cfg):
    return (f"{cfg.icon}　**{cfg.name}（{cfg.unit}）**　・　{'ON' if cfg.enabled else 'OFF'}\n"
            f"投稿 {cfg.message_rate:,} / 件　・　VC {cfg.voice_rate:,} / 分")


async def dashboard(i, deferred=False):
    data = await bank(i).overview()
    cfg, w, counts = data["config"], data["wallet"], data["counts"]
    embed = card(i.client, "経済システム", describe(cfg))
    from bot.analytics.privacy import cash_groups
    allowed=await cash_groups(i)
    for key,(label,value) in zip(("balance","credit","debit",data["day"],data["day"][:7]),(("流通量", w.balance), ("累計発行", w.earned), ("累計消費", w.spent),
                         ("本日の発行", data["today"]), ("今月の発行", data["month"]))):
        embed.add_field(name=label, value=f"{number(value)} {cfg.unit}" if key in allowed else "データ不足")
    embed.add_field(name="処理状況", value=f"待機 {counts.get('pending', 0):,}　失敗 {counts.get('error', 0):,}")
    embed.add_field(name="獲得元", value=breakdown(data["credits"], "＋") if data["credits"] and all("credit"+k in allowed for k in data["credits"]) else "データ不足")
    embed.add_field(name="消費先", value=breakdown(data["debits"], "−") if data["debits"] and all("debit"+k in allowed for k in data["debits"]) else "データ不足")
    if data["errors"]:
        text = "\n".join(f"<t:{stamp}:f>　{error}（{n}回）" for stamp, error, n in data["errors"])
        embed.add_field(name="直近の処理エラー", value=text, inline=False)
    edit = i.edit_original_response if deferred else i.response.edit_message
    await edit(embed=embed, view=Admin(i.user.id, cfg))


class Admin(Panel):
    def __init__(self, owner, cfg):
        super().__init__(owner, admin="economy")
        self.cfg = cfg

    @discord.ui.button(label="報酬設定", style=discord.ButtonStyle.primary)
    async def rewards(self, i, button):
        await i.response.send_modal(Editor(self.owner, self.cfg, False))

    @discord.ui.button(label="名称・単位・アイコン")
    async def labels(self, i, button):
        await i.response.send_modal(Editor(self.owner, self.cfg, True))

    @discord.ui.button(label="台帳検査")
    async def check(self, i, button):
        await i.response.defer(ephemeral=True, thinking=True)
        valid = await bank(i).audit()
        await i.edit_original_response(content="台帳・残高・集計は一致しています。" if valid else "不一致を検出しました。")

    @discord.ui.button(label="更新")
    async def refresh(self, i, button):
        await i.response.defer()
        await dashboard(i, True)

    @discord.ui.select(placeholder="発行推移", options=[
        discord.SelectOption(label="日別", value="daily"), discord.SelectOption(label="月別", value="monthly")])
    async def trend(self, i, select):
        await i.response.defer(ephemeral=True, thinking=True)
        data = await bank(i).overview()
        values = data[select.values[0]]
        from bot.analytics.privacy import cash_groups
        allowed=await cash_groups(i)
        lines = [f"{day}　＋{number(values[day])} {data['config'].unit}" for day in sorted(values, reverse=True)[:30] if day in allowed]
        await i.edit_original_response(embed=card(i.client, "発行推移 ・ 直近30件", "\n".join(lines) or "データ不足"))


class Editor(discord.ui.Modal):
    def __init__(self, owner, cfg, labels):
        super().__init__(title="通貨設定" if labels else "活動報酬設定", timeout=180)
        self.owner, self.cfg, self.labels = owner, cfg, labels
        fields = (("通貨名称", cfg.name, 24), ("単位", cfg.unit, 8), ("アイコン", cfg.icon, 16)) if labels else (
            ("有効 1 / 無効 0", int(cfg.enabled), 1), ("投稿1件あたり", cfg.message_rate, 6),
            ("VC 1分あたり", cfg.voice_rate, 6))
        for name, val, limit in fields:
            self.add_item(discord.ui.TextInput(label=name, default=str(val), max_length=limit))

    async def interaction_check(self, i):
        return await authorize(i, owner=self.owner, admin="economy")

    async def on_error(self, i, error):
        await failure(i, error)

    async def on_submit(self, i):
        a, b, c = [field.value.strip() for field in self.children]
        try:
            if self.labels:
                cfg = replace(self.cfg, name=a, unit=b, icon=c)
            else:
                cfg = replace(self.cfg, enabled=int(a), message_rate=int(b), voice_rate=int(c))
            cfg.validate()
        except ValueError:
            return await private(i, "表示名・アイコン、有効値（0/1）、単価（0〜100,000）をご確認ください。")
        body = "現在\n"+describe(self.cfg)+"\n\n変更後\n"+describe(cfg) + "\n\n新たに確定する活動に適用します。停止中の活動に後から付与は行いません。"
        await i.response.edit_message(embed=card(i.client, "変更内容の確認", body),
                                      view=Confirm(self.owner, cfg))


class Confirm(Panel):
    def __init__(self, owner, cfg):
        super().__init__(owner, admin="economy")
        self.cfg = cfg

    @discord.ui.button(label="変更を適用", style=discord.ButtonStyle.primary)
    async def apply(self, i, button):
        await i.response.defer()
        await i.client.get_cog("ActivityStats").sample()
        if not await bank(i).configure(self.cfg):
            return await private(i, "別の変更がありました。再度設定してください。")
        await dashboard(i, True)

    @discord.ui.button(label="キャンセル")
    async def cancel(self, i, button):
        await dashboard(i)
