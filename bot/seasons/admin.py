from bot.extensions.core import card
from bot.shop.admin import modal
from bot.shop.views import Controls
from .model import validate,TYPES
from .store import settings,history
from .views import store,label


async def dashboard(i):
    app = store(i)
    g = app.g
    def read(c):
        rows = history(c,g)
        revision,effective = c.execute("SELECT revision,effective FROM season_versions WHERE guild=? ORDER BY revision DESC LIMIT 1",(g,)).fetchone()
        cfg = settings(c,g,revision)
        if effective<rows[0].end:
            cfg.update(name="",color="")
        queued,failed,error = c.execute("SELECT count(*),count(error),max(error) FROM season_queue WHERE guild=?",(g,)).fetchone()
        sent = c.execute("SELECT count(*) FROM season_deliveries WHERE guild=?",(g,)).fetchone()[0]
        return rows,revision,cfg,queued,failed,error,sent
    rows,rev,cfg,pending,failed,error,sent = await app.read(read)
    uid = i.user.id
    view = Controls(uid,admin="seasons")
    view.section="seasons"
    view.nested=False
    async def back(j):
        await j.response.defer()
        await dashboard(j)
    def summary(v):
        return (f"{'開催' if v['enabled'] else '休止'}　{v['name'] or '自動命名'}　{v['color'] or '自動配色'}\n"
                f"入賞　有効 {v['days']} 日 ・ {v['minimum']:,} XP以上\n"
                +"\n".join(f"{n:,} XP　{TYPES.get(t,'称号')}" for n,t in zip(v["goals"],v["items"]))
                +f"\n上位10位　{TYPES[v['top']]}\n月替わり価格　"+ " / ".join(map(str,v["prices"])))
    async def confirm(j,**values):
        draft = {**cfg,**values}
        validate(draft)
        panel = Controls(uid,admin="seasons")
        panel.section="seasons"
        panel.nested=True
        async def save(k):
            await k.response.defer()
            await app.schedule(rev,draft,uid,expected=rows[0].end)
            await dashboard(k)
        panel.button("戻る",back)
        panel.button("次回から適用",save,primary=True)
        await j.edit_original_response(view=panel,embed=card(j.client,"次回シーズンの確認","現在の予定\n"+summary(cfg)+"\n\n変更後\n"+summary(draft)))
    async def toggle(j):
        await j.response.defer()
        await confirm(j,enabled=not cfg["enabled"])
    async def basic(j,name,color,days,minimum):
        await confirm(j,name=name,color=color,days=int(days),minimum=int(minimum))
    async def gifts(j,goals,items,top,prices):
        await confirm(j,goals=list(map(int,goals.split(","))),items=[x.strip() for x in items.split(",")],
                      top=top,prices=list(map(int,prices.split(","))))
    view.button("次回の開催切替",toggle)
    view.button("名称・参加条件",modal("seasons",uid,"次回シーズン",[
        ("名称・空欄は自動",cfg["name"]),("テーマ #RRGGBB",cfg["color"]),
        ("有効活動日数",cfg["days"]),("最低XP",cfg["minimum"])],basic))
    view.button("報酬・販売",modal("seasons",uid,"カンマ区切りで入力",[
        ("到達XP 6段階",",".join(map(str,cfg["goals"]))),("種類・5番目はtitle",",".join(cfg["items"])),
        ("4〜10位の種類",cfg["top"]),("背景・テーマ・フレーム価格",",".join(map(str,cfg["prices"])))],gifts))
    view.button("更新",back)
    lines = [label(rows[0]),f"確定 {sum(r.enabled and r.state=='final' for r in rows)}期　配布済 {sent} 件　待ち {pending} 件",
             f"失敗 {failed} 件　{error or i.client.get_cog('SeasonSystem').error or 'エラーなし'}"]
    for r in [r for r in rows if r.state=="closing"][:8]:
        lines.append(f"{r.key}　<t:{r.deadline}:f>以降　{r.reason}")
    lines.extend(["\n**次回設定**",summary(cfg),"種類　collection / frame / theme / background"])
    await i.edit_original_response(embed=card(i.client,"シーズン管理","\n".join(lines)),view=view)
