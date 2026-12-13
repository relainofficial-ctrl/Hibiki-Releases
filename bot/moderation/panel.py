import json
import re
from copy import deepcopy

import discord
from bot.choices import guild_field, value as input_value

from bot.access import Panel, authorize, failure, private
from bot.extensions.core import card
from .rules import ACTIONS, AUDIT, INVITE, LABEL, RULES, Detector

GROUPS = {"policy": "処罰と時間", "lists": "禁止ワード・許可リンク", "exclude": "除外設定",
          "logs": "通知先・保存期間"}


def fields(cfg, key):
    if key in RULES:
        enabled, limit, seconds, level = cfg["rules"][key]
        return [("有効 1 / 無効 0", str(int(enabled))), ("閾値 1〜100", str(limit)),
                ("重大度 1〜3", str(level))] + ([("秒数 1〜300", str(seconds))] if seconds else [])
    if key == "policy":
        return [("記録 / 削除 / 警告 / タイムアウト / キック / BAN", ",".join(LABEL[a] for a in cfg["steps"])),
                ("重大度3の即時処理", LABEL[cfg["severe"]]), ("タイムアウト分数 1〜40320", str(cfg["minutes"]))]
    if key == "lists":
        return [("禁止ワード（カンマ区切り）", ",".join(cfg["words"])),
                ("許可する招待コードまたはURL（カンマ区切り）", ",".join(cfg["allowed"]))]
    if key == "exclude":
        return [("除外ロールID（カンマ区切り）", ",".join(map(str, cfg["roles"]))),
                ("除外チャンネルID（カンマ区切り）", ",".join(map(str, cfg["channels"])))]
    return [("通知先テキストチャンネルID（空欄で解除）", str(cfg["channel"] or "")),
            ("履歴保存日数 1〜365", str(cfg["days"]))]


def number(value, maximum, minimum=1):
    if not value.isdecimal() or not minimum <= int(value) <= maximum:
        raise ValueError
    return int(value)


def split(value):
    return list(dict.fromkeys(x.strip() for x in value.split(",") if x.strip()))


def update(current, key, values, guild):
    cfg = deepcopy(current)
    if key in RULES:
        flag, count, level, *window = values
        cfg["rules"][key] = [bool(number(flag, 1, 0)), number(count, 100),
                            number(window[0], 300) if window else 0, number(level, 3)]
    elif key == "policy":
        steps = [ACTIONS[x.strip()] for x in values[0].split(",")]
        if not 1 <= len(steps) <= 6:
            raise ValueError
        cfg.update(steps=steps, severe=ACTIONS[values[1]], minutes=number(values[2], 40320))
    elif key == "lists":
        codes = []
        for value in split(values[1]):
            match = INVITE.fullmatch(re.sub("^https?://", "", value, flags=re.I).rstrip("/"))
            code = match[1] if match else value
            if not re.fullmatch(r"[a-zA-Z0-9_-]{1,100}", code):
                raise ValueError
            codes.append(code)
        cfg.update(words=split(values[0]), allowed=codes)
    elif key == "exclude":
        for name, raw, lookup in (("roles", values[0], guild.get_role),
                                  ("channels", values[1], guild.get_channel_or_thread)):
            ids = [number(x, 2**64 - 1) for x in split(raw)]
            if any(not lookup(i) for i in ids):
                raise ValueError
            cfg[name] = ids
    elif key == "logs":
        channel = number(values[0], 2**64 - 1) if values[0] else 0
        if channel and not isinstance(guild.get_channel(channel), discord.TextChannel):
            raise ValueError
        cfg.update(channel=channel, days=number(values[1], 365))
    return cfg


def summary(cfg):
    lines = ["**テスト中・処罰なし**" if cfg["test"] else "**本運用**",
             " → ".join(LABEL[a] for a in cfg["steps"]) + f"　重大時 {LABEL[cfg['severe']]}",
             f"時間 {cfg['minutes']}分 ｜ 保存 {cfg['days']}日 ｜ 通知 " +
             (f"<#{cfg['channel']}>" if cfg["channel"] else "未設定"),
             f"禁止語 {len(cfg['words'])} ・ 許可招待 {len(cfg['allowed'])} ・ "
             f"除外ロール {len(cfg['roles'])} ・ 除外ch {len(cfg['channels'])}", ""]
    for key, (enabled, limit, seconds, level) in cfg["rules"].items():
        span = f" / {seconds}秒" if seconds else ""
        note = "　通知専用" if key in AUDIT or key == "join" else ""
        lines.append(f"{'ON' if enabled else 'OFF'}　{RULES[key][0]}　{limit}件{span}　重大度{level}{note}")
    return "\n".join(lines)


async def show(i):
    mod = i.client.get_cog("Moderation")
    embed = card(i.client, "モデレーション", summary(mod.store.config))
    me=getattr(getattr(i,"guild",None),"me",None)
    if me:
        perms=me.guild_permissions
        missing=[label for key,label in (("view_audit_log","監査ログ"),("manage_messages","投稿削除"),
                 ("moderate_members","タイムアウト"),("read_message_history","編集検査"),
                 ("kick_members","キック"),("ban_members","BAN")) if not getattr(perms,key)]
        embed.add_field(name="権限診断（サーバー）",value="不足　"+"・".join(missing) if missing else "正常")
    view=Dashboard(i.user.id, mod)
    if not getattr(i.client,"moderation_verified",True):
        view.toggle.disabled=True
        view.toggle.label="検証中・処罰ロック"
    await i.response.edit_message(embed=embed, view=view)


class AdminView(Panel):
    def __init__(self, owner, mod):
        super().__init__(owner, admin="moderation")
        self.mod = mod
        self.revision = mod.store.revision


class Dashboard(AdminView):
    def __init__(self, owner, mod):
        super().__init__(owner, mod)
        self.choose.options = [discord.SelectOption(label=data[0], value=k) for k, data in RULES.items()]
        self.choose.options.extend(discord.SelectOption(label=v, value=k) for k, v in GROUPS.items())
        self.toggle.label = "本運用に切替" if mod.store.config["test"] else "テストに戻す"

    @discord.ui.select(placeholder="検知条件・設定を編集")
    async def choose(self, i, select):
        await i.response.send_modal(Editor(self.owner, self.mod, select.values[0]))

    @discord.ui.button(style=discord.ButtonStyle.danger, label="モード変更")
    async def toggle(self, i, button):
        if self.revision != self.mod.store.revision:
            return await show(i)
        cfg = deepcopy(self.mod.store.config)
        if cfg["test"] and not getattr(i.client,"moderation_verified",True):
            return await private(i,"実機検証が完了するまで本運用に切り替えられません。")
        cfg["test"] = not cfg["test"]
        await preview(i, self.mod, cfg, "モードを変更")

    @discord.ui.button(label="違反履歴")
    async def violations(self, i, button):
        await History(self.owner, self.mod, False).render(i)

    @discord.ui.button(label="設定変更履歴")
    async def changes(self, i, button):
        await History(self.owner, self.mod, True).render(i)


class Editor(discord.ui.Modal):
    def __init__(self, owner, mod, key):
        super().__init__(title=GROUPS.get(key) or RULES[key][0], timeout=180)
        self.owner, self.mod, self.key = owner, mod, key
        self.revision = mod.store.revision
        for index, (label, value) in enumerate(fields(mod.store.config, key)):
            if key=="exclude":
                self.add_item(guild_field("除外チャンネル" if index else "除外ロール",value.split(","),role=not index,multiple=True))
                continue
            if key=="logs" and not index:
                self.add_item(guild_field("通知先（空欄で解除）",[value]))
                continue
            optional = key in ("lists", "exclude") or (key == "logs" and index == 0)
            self.add_item(discord.ui.TextInput(label=label, default=value, required=not optional,
                                               max_length=500 if optional else 80))

    async def interaction_check(self, i):
        return await authorize(i, owner=self.owner, admin="moderation")

    async def on_error(self, i, error):
        await failure(i, error)

    async def on_submit(self, i):
        if self.revision != self.mod.store.revision:
            return await private(i, "設定が更新されました。管理パネルを開き直してください。")
        try:
            cfg = update(self.mod.store.config, self.key, [input_value(x) for x in self.children], i.guild)
        except (ValueError, KeyError):
            return await private(i, "入力範囲・ID・処罰名をご確認ください。段階は半角カンマで区切ります。")
        detail = " / ".join(f"{label} → {value or 'なし'}" for label, value in fields(cfg, self.key))
        await preview(i, self.mod, cfg, discord.utils.escape_markdown(detail))


async def preview(i, mod, cfg, detail):
    note = "本運用では処罰が有効になります。保存期間を短縮すると古い履歴は削除されます。"
    if {"kick", "ban"}.intersection([*cfg["steps"], cfg["severe"]]):
        note += "\n**注意　自動キックまたはBANが設定されています。**"
    if not cfg["channel"]:
        note += "\n通知先が未設定です。履歴は管理パネルで確認できます。"
    embed = card(i.client, "変更を確認", f"{detail}\n{note}\n\n**現在**\n{summary(mod.store.config)}\n\n**変更後**\n{summary(cfg)}")
    await i.response.edit_message(embed=embed, view=Confirm(i.user.id, mod, cfg))


class Confirm(AdminView):
    def __init__(self, owner, mod, cfg):
        super().__init__(owner, mod)
        self.cfg = cfg

    @discord.ui.button(label="変更を適用", style=discord.ButtonStyle.danger)
    async def apply(self, i, button):
        if not await self.mod.store.save(self.revision, self.cfg, i.user.id):
            return await private(i, "別の変更がありました。再度設定してください。")
        self.mod.detector = Detector()
        await show(i)

    @discord.ui.button(label="キャンセル")
    async def cancel(self, i, button):
        await show(i)


class History(AdminView):
    def __init__(self, owner, mod, changes):
        super().__init__(owner, mod)
        self.changes_only = changes
        self.kind = "all"
        if not changes:
            choices={"all":"全検知","edit":"編集後","test":"テスト",**{k:v[0] for k,v in RULES.items()}}
            menu=discord.ui.Select(row=1,placeholder="検知履歴の絞り込み",options=[
                discord.SelectOption(label=v,value=k) for k,v in choices.items()])
            async def select(i):
                self.kind=menu.values[0]
                self.offset=0
                menu.placeholder=choices[self.kind]
                await self.render(i)
            menu.callback=select
            self.add_item(menu)
        self.offset = 0

    async def render(self, i):
        rows = (await self.mod.store.history(True,self.offset) if self.changes_only else
                await self.mod.store.investigate(self.kind,self.offset))
        lines = []
        for stamp, actor, *data in rows[:5]:
            if self.changes_only:
                rev, old, new = data
                a, b = json.loads(old), json.loads(new)
                keys = {"test": "テスト", "days": "保存日数", "minutes": "時間", "channel": "通知先",
                        "steps": "段階", "severe": "重大時", "roles": "除外ロール", "channels": "除外ch",
                        "allowed": "許可招待", "words": "禁止語"}
                changed = [label for k, label in keys.items() if a[k] != b[k]]
                changed += [RULES[k][0] for k in RULES if a["rules"][k] != b["rules"][k]]
                text = f"設定 #{rev}　" + "・".join(changed)
            else:
                level, reason, planned, executed, result, rev, event, channel, edited = data
                text = (f"重大度{level}　{reason}\n予定 {LABEL[planned]} / 実行 "
                        f"{LABEL.get(executed, 'なし')}　{result}　設定 #{rev}\n{event}　{channel or '-'}　{'編集後' if edited else ''}")
            lines.append(f"<t:{stamp}:f>　ID {actor}\n{text}")
        self.prev.disabled = self.offset == 0
        self.next_page.disabled = len(rows) <= 5
        title = "設定変更履歴" if self.changes_only else "違反履歴"
        await i.response.edit_message(embed=card(i.client, title, "\n\n".join(lines) or "履歴なし"), view=self)

    @discord.ui.button(label="前へ")
    async def prev(self, i, button):
        self.offset = max(0, self.offset - 5)
        await self.render(i)

    @discord.ui.button(label="次へ")
    async def next_page(self, i, button):
        self.offset += 5
        await self.render(i)

    @discord.ui.button(label="設定へ")
    async def back(self, i, button):
        await show(i)
