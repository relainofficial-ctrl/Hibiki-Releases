import discord
from bot.access import private,authorize
from bot.permissions import grants
from bot.analytics.diagnostics import flags
from bot.shop.views import Controls
from .core import card

GROUPS={"プロフィール":("profile","stats"),"レベル・ランキング":("level","prestige","rank"),
        "デイリー・ミッション":("daily","mission"),"ショップ":("shop","wallet"),
        "インベントリ":("inventory",),"コレクション":("collection",),"実績・称号":("achievement","title"),
        "シーズン":("season",),"個人設定":("settings","ping")}
ADMIN_GROUPS={
    "管理":{"access":"権限設定","members":"メンバー管理","backup":"バックアップ"},
    "運用":{"system":"システム","operations":"運用・更新","logs":"ログ・履歴","panels":"常設パネル管理"},
    "安全・分析":{"moderation":"モデレーション","analytics":"活動分析","activity":"活動統計"},
    "育成・報酬":{"growth":"レベル・転生","missions":"ミッション","seasons":"シーズン","achievements":"実績・称号"},
    "経済・装飾":{"economy":"経済","shop":"ショップ・アイテム","profiles":"プロフィール"},
}
ADMIN={k:v for group in ADMIN_GROUPS.values() for k,v in group.items()}


async def available(bot):
    store=bot.get_cog("AnalyticsSystem").store
    enabled=await store.read_snapshot(lambda c:flags(c,store.guild))
    commands={c.name:c for c in bot.tree.get_commands(guild=bot.target) if enabled.get(c.name,True)}
    if "profile" in commands:
        commands["mypage"]=commands["profile"]
    return commands


async def menu(i,help_mode=False):
    await i.response.defer(ephemeral=True)
    bot=i.client
    commands=await available(bot)
    compact=await bot.db.compact(i.guild_id,i.user.id)
    from bot.panels import MAIN,NAMES,open_private
    lines=[]
    options={}
    for title,group in GROUPS.items():
        names=[n for n in group if n in commands]
        if not names:
            continue
        for n in names:
            options[n]=NAMES.get(n,"接続診断")
        if help_mode and compact:
            lines.append(" ".join(f"`/{n}`" for n in names))
    if help_mode:
        if not compact:
            lines.extend(["常設パネルから選択し、詳細は「機能一覧」へ。",
                          "ホームで最初の画面へ。戻るで前の画面へ。",
                          "ヘルプの表示形式は個人設定から変更できます。"])
        lines.append("`/menu` メニュー　`/help` 案内　`/ping` 接続診断")
        allowed=await grants(i)
        if allowed:
            lines.append("管理　/admin"+("　/analytics" if "analytics" in allowed else "")+("　/status" if "system" in allowed else ""))
    async def open_command(j,name):
        if name not in options:
            return await private(j,"メニューを開き直してください。")
        if name not in await available(j.client):
            return await private(j,"現在利用できません。メニューを開き直してください。")
        cmd=commands[name]
        if not await cmd._check_can_run(j):
            return await private(j,"利用できません。")
        from bot.panels import open_private
        await open_private(j,name,parent="menu")
    view=Controls(i.user.id)
    view.select("機能一覧",options,open_command,0)
    for n,key in enumerate(MAIN):
        if key not in commands:
            continue
        async def visit(j,k=key):
            await open_private(j,k,parent="menu")
        view.button(NAMES[key],visit,1+n//3,primary=n==0)
    for key,name in (("profile","公開プロフィール"),("stats","公開統計")):
        if key not in commands:
            continue
        async def lookup(j,k=key):
            picker=discord.ui.UserSelect(placeholder="メンバーを選択",row=0)
            panel=Controls(j.user.id)
            async def selected(l):
                member=picker.values[0]
                cmd=(await available(l.client)).get(k)
                if not cmd or not isinstance(member,discord.Member) or member.guild.id!=l.guild_id:
                    return await private(l,"現在利用できません。")
                from bot.panels import Personal
                await l.response.defer()
                await cmd.callback(cmd.binding,Personal(l,k,parent="menu"),member)
            picker.callback=selected
            panel.add_item(picker)
            async def back(l):
                await open_private(l,"menu")
            panel.button("戻る",back)
            await j.response.edit_message(embed=None,attachments=[],content="公開情報を確認",view=panel)
        view.button(name,lookup,3)
    await i.edit_original_response(embed=card(bot,"利用案内" if help_mode else "ホーム",
        "\n".join(lines) if help_mode else None),view=view)


async def disable_notifications(store,owner):
    args=store.guild,str(owner)
    def change(c):
        for table,assign in [("xp_notifications","mode='off'"),("coin_preferences","notify=0"),
                ("mission_preferences","complete=0,daily=0,available=0"),
                ("profiles","revision=revision+1,data=json_set(data,'$.notify',json('false'),'$.notify_title',json('false'))"),
                ("season_preferences","start_notice=0,end_notice=0,reward_notice=0")]:
            c.execute(f"UPDATE {table} SET {assign} WHERE guild=? AND member=?",args)
        c.execute("DELETE FROM season_notifications WHERE guild=? AND member=?",args)
    await store.tx(change)


async def logs(i):
    s=i.client.get_cog("AnalyticsSystem").store
    def read(c):
        events=list(c.execute("SELECT stamp,kind,detail FROM diagnostic_history WHERE guild=? ORDER BY stamp DESC LIMIT 6",(s.guild,)))
        changes=list(c.execute("SELECT stamp,admin,kind FROM analytics_changes WHERE guild=? ORDER BY stamp DESC LIMIT 5",(s.guild,)))
        return events,changes
    await i.response.defer()
    events,changes=await s.read_snapshot(read)
    view=Controls(i.user.id,admin="logs")
    view.section="logs"
    async def history(j):
        if not await authorize(j,admin="moderation"):
            return
        from bot.moderation.panel import History
        await History(j.user.id,j.client.get_cog("Moderation"),False).render(j)
    view.button("検知履歴",history,0)
    lines=[f"<t:{t}:R>　{k}　{v}" for t,k,v in events]
    lines+=[f"<t:{t}:R>　分析設定 {k} ・ 管理者 {m}" for t,m,k in changes]
    await i.edit_original_response(embed=card(i.client,"ログ・履歴","\n".join(lines) or "記録なし"),view=view)


async def route(i,key):
    if key not in ADMIN or not await authorize(i,admin=key):
        return
    if key in ("members","access","backup"):
        from .delegation import display
        return await display(i,key)
    from .core import AdminPanel,status
    if key=="panels":
        from bot.panels import dashboard
        return await dashboard(i)
    if key=="operations":
        from bot.operations import dashboard
        await i.response.defer()
        return await dashboard(i)
    if key in ("activity","growth","missions"):
        from bot.activity.panel import show as activity
        from bot.growth.settings import dashboard as growth
        from bot.missions.panels import dashboard as missions
        await i.response.defer()
        return await {"activity":activity,"growth":growth,"missions":missions}[key](i,deferred=True)
    if key=="analytics":
        from bot.analytics.views import update_overview
        return await update_overview(i)
    if key=="logs":
        return await logs(i)
    if key=="system":
        await i.response.defer()
        view=Controls(i.user.id,admin="system")
        view.section="system"
        return await i.edit_original_response(embed=await status(i.client),view=view)
    if key=="achievements":
        from bot.profile.admin import dashboard
        await i.response.defer()
        return await dashboard(i,achievements=True)
    await getattr(AdminPanel(i.user.id),key).callback(i)


def navigation(view):
    from .core import home
    key=getattr(view,"section",None) or view.admin
    if not key:
        key=type(view).__module__.split(".")[1]
        if key=="profile":
            key="profiles"
    async def refresh(i):
        await route(i,key)
    if key not in ADMIN:
        return
    async def back(i):
        group=next((name for name,items in ADMIN_GROUPS.items() if key in items),None)
        await home(i,group)
    for label,callback in (("ホーム",home),("戻る",refresh if type(view).__name__ in ("Confirm","History","Apply") or
            getattr(view,"nested",False) else back),("更新",refresh)):
        if any(getattr(b,"label",None)==label or (label=="更新" and getattr(b,"label",None) in ("更新","状態を更新")) for b in view.children):
            continue
        for row in (4,3,2,1,0):
            button=discord.ui.Button(label=label,row=row)
            button.callback=callback
            try:
                view.add_item(button)
                break
            except ValueError:
                continue
