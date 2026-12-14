from bot.content import DATA, UI
import math
import time
from datetime import timedelta

import discord
from discord import app_commands
from discord.ext import commands

from bot import VERSION
from bot.profile.model import LIST_MODES
from bot.access import Panel, requires, authorize
from bot.permissions import grants


def card(bot, title, body):
    embed = discord.Embed(title=title, description=body, colour=int(UI["embed"][1:],16))
    return embed


async def status(bot, title="稼働状態"):
    uptime = timedelta(seconds=int(time.monotonic() - bot.started))
    try:
        db = "正常" if await bot.db.healthy() else "異常"
    except Exception:
        db = "接続失敗"
    embed = card(bot, title, f"稼働時間　{uptime}")
    for label, value in (("バージョン", VERSION), ("SQLite", db),
                         ("Discord API・Gateway", "接続中" if bot.is_ready() else "接続待ち")):
        if title!="管理パネル" or label!="バージョン":
            embed.add_field(name=label, value=value)
    if title!="管理パネル":
        from bot.registry import PANEL_ONLY
        count=len(bot.tree.get_commands(guild=bot.target))
        embed.add_field(name="操作入口",value=f"コマンド {count}件 ・ パネル専用 {len(PANEL_ONLY)}件")
    fields={}
    app=bot.get_cog("AnalyticsSystem")
    if app and db=="正常":
        fields=await app.diagnostics.read(bot,title!="管理パネル")
        for key,value in fields.items():
            embed.add_field(name=key,value=value,inline=len(value)<55)
    if title=="管理パネル":
        panels=bot.get_cog("Panels")
        risky=await panels.risks() if panels and db=="正常" else []
        if risky:
            embed.insert_field_at(0,name="公開ランキングの反映待ち",value=f"{len(risky)}件 ・ 常設パネル管理で再照合してください。",inline=False)
        if db!="正常" or fields.get("エラー","診断24h 0 ・ 台帳 0")!="診断24h 0 ・ 台帳 0":
            state,color="エラー",0xF18B96
        elif not bot.is_ready():
            state,color="停止中",0x9EABC3
        elif risky or int(fields.get("未処理",0)):
            state,color="警告",0xFFCF7B
        else:
            state,color="正常",0x81DDB1
        embed.colour=color
        embed.description=f"**● {state}**　稼働 {uptime}"
        if state=="正常":
            embed.description += "　・　接続中"
        if fields.get("エラー"):
            embed.insert_field_at(0,name="エラー件数",value=fields["エラー"],inline=False)
            for n,field in enumerate(embed.fields):
                if field.name=="エラー":
                    embed.remove_field(n)
                    break
    return embed


async def home(i,group=None):
    if not await authorize(i,admin="hub"):
        return
    await i.response.defer(ephemeral=True)
    allowed=await grants(i)
    if not allowed:
        return await i.edit_original_response(content="管理権限がありません。",view=None,embed=None,attachments=[])
    if "system" in allowed:
        embed=await status(i.client,"管理パネル")
        for n in reversed(range(len(embed.fields))):
            field=embed.fields[n]
            if (field.name not in ("エラー件数","公開ランキングの反映待ち","未処理","SQLite","Discord API・Gateway")
                    or ("● 正常" in embed.description and field.name in ("エラー件数","Discord API・Gateway"))):
                embed.remove_field(n)
    else:
        embed=card(i.client,"管理パネル",None)
    await i.edit_original_response(content=None,attachments=[],view=AdminPanel(i.user.id,allowed,group),embed=embed)


class AdminPanel(Panel):
    def __init__(self, owner, allowed=None, group=None):
        super().__init__(owner, admin="hub")
        from .navigation import route
        self.navigation=False
        self.clear_items()
        from .navigation import ADMIN
        if allowed is None:
            allowed=set(ADMIN)
        if "moderation" in allowed:
            self.add_item(self.moderation)
        if "system" in allowed:
            self.add_item(self.diagnose)
        from .navigation import ADMIN_GROUPS
        groups={name:[k for k in items if k in allowed-{"moderation","system"}]
                for name,items in ADMIN_GROUPS.items()}
        groups={name:items for name,items in groups.items() if items}
        self.group=group if group in groups else next(iter(groups),None)
        if len(groups)>1:
            select=discord.ui.Select(placeholder="管理カテゴリを切替",row=1,options=[
                discord.SelectOption(label=name,value=name,default=name==self.group)
                for name in groups])
            async def choose(i):
                await home(i,select.values[0])
            select.callback=choose
            self.add_item(select)
        for key in groups.get(self.group,()):
            async def visit(i,k=key):
                await route(i,k)
            b=discord.ui.Button(label=ADMIN[key],row=2)
            b.callback=visit
            self.add_item(b)
        self.refresh.row=4
        self.add_item(self.refresh)

    @discord.ui.button(label="更新", style=discord.ButtonStyle.primary)
    async def refresh(self, interaction, button):
        await home(interaction,self.group)

    @discord.ui.button(label="詳細診断")
    async def diagnose(self,i,button):
        from .navigation import route
        await route(i,"system")

    @discord.ui.button(label="モデレーション", style=discord.ButtonStyle.secondary)
    async def moderation(self, interaction, button):
        from bot.moderation.panel import show
        if await authorize(interaction,admin="moderation"):
            await show(interaction)

    @discord.ui.button(label="活動統計", style=discord.ButtonStyle.secondary)
    async def activity(self, interaction, button):
        from bot.activity.panel import show
        await show(interaction)

    @discord.ui.button(label="育成システム", style=discord.ButtonStyle.secondary)
    async def growth(self, interaction, button):
        from bot.growth.settings import dashboard
        await dashboard(interaction)

    @discord.ui.button(label="経済システム")
    async def economy(self, interaction, button):
        from bot.economy.admin import dashboard
        await interaction.response.defer()
        await dashboard(interaction, True)

    @discord.ui.button(label="ミッション管理", row=1)
    async def missions(self, interaction, button):
        from bot.missions.panels import dashboard
        await dashboard(interaction)

    @discord.ui.button(label="ショップ・アイテム", row=1)
    async def shop(self, interaction, button):
        from bot.shop.admin import dashboard
        await interaction.response.defer()
        await dashboard(interaction)

    @discord.ui.button(label="プロフィール・実績", row=1)
    async def profiles(self, interaction, button):
        from bot.profile.admin import dashboard
        await interaction.response.defer()
        await dashboard(interaction)

    @discord.ui.button(label="シーズン管理", row=1)
    async def seasons(self, interaction, button):
        from bot.seasons.admin import dashboard
        await interaction.response.defer()
        await dashboard(interaction)


CATEGORIES={"privacy":"公開範囲","notice":"通知","profile":"プロフィール",
            "growth":"育成","season":"シーズン","display":"表示設定"}


async def preferences(bot,compact,user,category=None):
    public=await bot.get_cog("ActivityStats").ledger.visibility(user)
    coins,coin_notice=await bot.get_cog("Currency").bank.preferences(user)
    p=await bot.get_cog("Profiles").store.preferences(user)
    growth=bot.get_cog("Growth").store
    auto=(await growth.profile(user))[0].automatic
    mode,_=await growth.settings(user)
    season=await bot.get_cog("SeasonSystem").store.prefs(user)
    missions=await bot.get_cog("Missions").prefs(user)
    notices=[name for name,on in [
        ("育成",mode!="off"),("通貨",coin_notice),("実績・称号",p["notify"] or p["notify_title"]),
        ("ミッション",any(missions[k] for k in ("complete","daily","available"))),
        ("シーズン",any(season[k] for k in ("start_notice","end_notice","reward_notice")))] if on]
    def scope(v):
        return "公開" if v else "自分のみ"
    states={"privacy":f"統計 {scope(public)} ・ 通貨 {scope(coins)}",
            "notice":"、".join(notices) or "すべてOFF",
            "profile":scope(p["public"]),
            "growth":"自動転生 "+("ON" if auto else "OFF"),
            "season":"公開参加 "+("OFF" if not season["participating"] else "ON" if public else "ON（統計非公開）"),
            "display":LIST_MODES[p["list_mode"]]+" ・ ヘルプ "+("簡潔" if compact else "説明付き")}
    e=card(bot,"個人設定",None)
    for key,title in CATEGORIES.items():
        if not category or category==key:
            e.add_field(name=title,value=states[key],inline=False)
    if category in ("privacy","season"):
        e.set_footer(text="公開済みの画像は回収できません。通信障害時は古い順位が残る場合があります。")
    return e


class Settings(Panel):
    def __init__(self,owner,category=None):
        super().__init__(owner)
        self.clear_items()
        self.category=category
        select=discord.ui.Select(placeholder="設定カテゴリ",row=0,options=[
            discord.SelectOption(label=name,value=key,default=key==category) for key,name in CATEGORIES.items()])
        async def switch(i):
            await self.render(i,select.values[0])
        select.callback=switch
        self.add_item(select)
        groups={"privacy":[self.privacy,self.economy,self.preview],
                "notice":[self.growth,self.economy,self.missions,self.profiles,self.seasons,self.silence],
                "profile":[self.profiles,self.preview],"growth":[self.automatic,self.growth],
                "season":[self.seasons],"display":[self.layout_choice,self.choose]}
        for item in groups.get(category,[]):
            self.add_item(item)
        if not category:
            from bot.panels import open_private
            for key,title in (("menu","全機能"),("help","利用案内"),("ping","接続診断")):
                async def visit(i,k=key):
                    await open_private(i,k,parent="settings")
                b=discord.ui.Button(label=title,row=1)
                b.callback=visit
                self.add_item(b)
        if category:
            async def back(i):
                await self.render(i,None)
            b=discord.ui.Button(label="戻る",row=4)
            b.callback=back
            self.add_item(b)

    async def render(self,i,category):
        await i.response.defer()
        compact=await i.client.db.compact(i.guild_id,self.owner)
        await i.edit_original_response(content=None,attachments=[],embed=await preferences(
            i.client,compact,self.owner,category),view=Settings(self.owner,category))

    @discord.ui.select(placeholder="ショップ・所持品・図鑑",row=1,options=[
        discord.SelectOption(label=v,value=k) for k,v in LIST_MODES.items()])
    async def layout_choice(self,i,select):
        await i.response.defer()
        store=i.client.get_cog("Profiles").store
        await store.update(self.owner,await store.preferences(self.owner),{"list_mode":select.values[0]})
        compact=await i.client.db.compact(i.guild_id,self.owner)
        await i.edit_original_response(embed=await preferences(i.client,compact,self.owner,"display"))

    @discord.ui.select(placeholder="ヘルプの表示形式を選択", options=[
        discord.SelectOption(label="説明付き", value="full"),
        discord.SelectOption(label="簡潔", value="compact"),
    ])
    async def choose(self, interaction, select):
        await interaction.response.defer()
        bot = interaction.client
        compact = await bot.db.compact(interaction.guild_id, interaction.user.id,
                                       select.values[0] == "compact")
        await interaction.edit_original_response(embed=await preferences(bot, compact, self.owner, self.category))

    @discord.ui.select(placeholder="統計の公開範囲", options=[
        discord.SelectOption(label="自分のみ", value="private"),
        discord.SelectOption(label="全員に公開", value="public")])
    async def privacy(self, interaction, select):
        await interaction.response.defer()
        bot = interaction.client
        await bot.get_cog("ActivityStats").ledger.visibility(self.owner, select.values[0] == "public")
        bot.get_cog("Profiles").renderer.invalidate(self.owner)
        compact = await bot.db.compact(interaction.guild_id, self.owner)
        await interaction.edit_original_response(embed=await preferences(bot, compact, self.owner, self.category))

        bot.dispatch("rank_visibility_changed",interaction)

    @discord.ui.button(label="育成通知")
    async def growth(self, interaction, button):
        from bot.growth.settings import notices
        await notices(interaction)

    @discord.ui.button(label="通貨設定")
    async def economy(self, interaction, button):
        from bot.economy.views import preferences as currency_preferences
        await currency_preferences(interaction)

    @discord.ui.button(label="ミッション通知")
    async def missions(self, interaction, button):
        from bot.missions.panels import notices
        await notices(interaction)

    @discord.ui.button(label="プロフィール設定")
    async def profiles(self, interaction, button):
        from bot.profile.views import preferences
        await preferences(interaction)

    @discord.ui.button(label="シーズン設定")
    async def seasons(self, interaction, button):
        from bot.seasons.views import preferences
        await preferences(interaction)


    @discord.ui.button(label="自動転生",row=3)
    async def automatic(self,i,button):
        from bot.growth.views import prestige_screen
        await i.response.defer()
        await prestige_screen(i)

    @discord.ui.button(label="公開プレビュー",row=3)
    async def preview(self,i,button):
        from bot.profile.views import show
        await i.response.defer()
        await show(i,i.user,as_public=True)

    @discord.ui.button(label="通知を一括OFF",row=3)
    async def silence(self,i,button):
        from bot.shop.views import Controls
        from .navigation import disable_notifications
        view=Controls(self.owner)
        async def done(j,save=True):
            await j.response.defer()
            if save:
                await disable_notifications(j.client.get_cog("AnalyticsSystem").store,self.owner)
                j.client.get_cog("Profiles").renderer.invalidate(self.owner)
            compact=await j.client.db.compact(j.guild_id,self.owner)
            await j.edit_original_response(content="全通知をOFFにしました。" if save else None,
                embed=await preferences(j.client,compact,self.owner),view=Settings(self.owner))
        async def cancel(j):
            await done(j,False)
        view.button("キャンセル",cancel)
        view.button("一括OFFを確定",done,primary=True)
        await i.response.edit_message(embed=card(i.client,"通知設定の確認","育成・通貨・ミッション・実績・称号・シーズン通知をすべて停止します。"),view=view)


class Core(commands.Cog):
    @app_commands.command(name="menu",description="主要機能を開く")
    async def menu(self,interaction:discord.Interaction):
        from .navigation import menu
        await menu(interaction)

    @app_commands.command(name="help", description="パネルの使い方を表示")
    async def help_list(self, interaction: discord.Interaction):
        from .navigation import menu
        await menu(interaction,True)

    @app_commands.command(description="Discord との通信遅延を表示")
    async def ping(self, interaction: discord.Interaction):
        latency = interaction.client.latency
        value = f"{latency * 1000:.0f} ms" if math.isfinite(latency) else "計測中"
        await interaction.response.send_message(
            embed=card(interaction.client, "応答速度", f"Gateway　**{value}**"), ephemeral=True)

    @app_commands.command(name="status", description="稼働状態とバージョンを表示")
    @app_commands.check(requires("system"))
    async def show_status(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        await interaction.edit_original_response(embed=await status(interaction.client))

    @app_commands.command(description="管理パネルを開く（オーナー・委任ロール用）")
    @app_commands.guild_only()
    @app_commands.check(requires("hub"))
    async def admin(self, interaction: discord.Interaction):
        await home(interaction)

    @app_commands.command(description="ヘルプの表示形式・公開範囲・通貨・育成とミッションの通知を設定")
    async def settings(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        bot = interaction.client
        compact = await bot.db.compact(interaction.guild_id, interaction.user.id)
        await interaction.edit_original_response(embed=await preferences(bot, compact, interaction.user.id),
                                                 view=Settings(interaction.user.id))


async def setup(bot):
    await bot.add_cog(Core(), guild=bot.target)
