import io
import time
import discord
from bot.access import edit_image
from bot.access import private,authorize
from bot.extensions.core import card
from bot.shop.views import Controls
from bot.shop.model import require
from bot.shop.admin import modal
from .charts import image,UNITS
from .metrics import CHARTS,DEFAULT,fmt
from .periods import CATEGORIES,PERIODS,window
from .reports import KINDS,secure


def store(i):
    return i.client.get_cog("AnalyticsSystem").store


async def dashboard(i,category="overview",key="7",values=None,chart=None,unit="day",page=0):
    s=store(i)
    owner=i.user.id
    period=window(key,int(time.time()),values)
    report=await s.analyze(period,unit)
    chart=chart or DEFAULT[category]
    names={}
    if chart in ("channels","vc_channels"):
        for channel in next(iter(report.charts[chart].values())):
            obj=i.client.get_channel(int(channel)) if str(channel).isdecimal() else None
            if obj:
                names[channel]=obj.name
    png=await image(s,("admin",owner),report,chart,names)
    if not await authorize(i,admin="analytics",owner=owner):
        return
    view=Controls(owner,admin="analytics")
    view.navigation=False
    async def category_change(j,v):
        await j.response.defer()
        await dashboard(j,v,key,values,unit=unit)
    async def period_change(j,v):
        async def submit(k,a,b):
            await dashboard(k,category,v,(a,b),chart,unit)
        if v=="custom":
            return await modal("analytics",owner,"集計期間（日本時間）",[("開始 YYYY-MM-DD",""),("終了 YYYY-MM-DD","")],submit)(j)
        await j.response.defer()
        if v=="past":
            past=[x for x in await j.client.get_cog("SeasonSystem").store.seasons() if x.end<=time.time()]
            if not past:
                return await private(j,"終了したシーズンがありません。")
            async def choose(k,n):
                await k.response.defer()
                await submit(k,past[int(n)].start,past[int(n)].end)
            async def listing(k,n):
                sub=Controls(owner,admin="analytics")
                sub.navigation=False
                sub.select("過去シーズン",{idx:f"{x.key}　{x.name}" for idx,x in enumerate(past) if n<=idx<n+25},choose,0)
                def move(offset):
                    async def cb(l):
                        await l.response.defer()
                        await listing(l,n+offset)
                    return cb
                sub.button("前へ",move(-25),disabled=n==0)
                sub.button("次へ",move(25),disabled=n+25>=len(past))
                sub.button("戻る",refresh)
                await k.edit_original_response(embed=card(k.client,"過去シーズン","集計期間を選択"),view=sub,attachments=[])
            return await listing(j,0)
        await dashboard(j,category,v,None,chart,unit)
    async def chart_change(j,v):
        await j.response.defer()
        await dashboard(j,category,key,values,v,unit,page)
    view.select("カテゴリ",CATEGORIES,category_change,0,category)
    view.select("期間",PERIODS,period_change,1,key)
    view.select("グラフ",CHARTS,chart_change,2,chart)
    fields=list(report.sections[category].items())
    last=max(0,(len(fields)-1)//9)
    page=min(last,max(0,page))
    def update(new_page,grain=unit):
        async def run(j):
            await j.response.defer()
            await dashboard(j,category,key,values,chart,grain,new_page)
        return run
    for k,label in UNITS.items():
        view.button(label,update(0,k),3,primary=k==unit)
    view.button("前へ",update(page-1),3,disabled=page==0)
    view.button("次へ",update(page+1),3,disabled=page==last)
    refresh=update(page)
    from bot.extensions.core import home
    view.button("ホーム",home)
    view.button("概要へ",update_overview)
    view.button("更新",refresh)
    view.button("定期レポート・設定",configure)
    lines=[]
    for name,pair in fields[page*9:page*9+9]:
        prior=report.previous.get((category,name))
        suffix=f"　前 {fmt(prior,pair[1])}　{report.changes[category,name]}" if prior is not None else ""
        lines.append(f"{name}　**{fmt(*pair)}**{suffix}")
    if category=="economy":
        lines+=["",*report.tips]
    embed=card(i.client,f"活動分析　/　{CATEGORIES[category]}　{page+1} / {last+1}",
               period.label+("　・　前期間比" if not period.total else "")+"\n\n"+"\n".join(lines))
    embed.set_image(url="attachment://chart.png")
    await edit_image(i, content=None,embed=embed,view=view,attachments=[discord.File(io.BytesIO(png),filename="chart.png")])


async def update_overview(i):
    await i.response.defer()
    await dashboard(i)


def describe(values):
    if len(values)==1:
        return f"{values[0]}人"
    on,ch,minute=values
    return f"{'ON' if on else 'OFF'}　{f'<#{ch}>' if ch else '未設定'}　{minute//60:02}:{minute%60:02}"


async def configure(i):
    await i.response.defer()
    await settings(i)


async def settings(i,note=""):
    s=store(i)
    rev,k,config=await s.config()
    view=Controls(i.user.id,admin="analytics")
    view.navigation=False
    lines=[note,"管理者限定チャンネルのみ ・ 日本時間","週次は月曜、月次は1日に前期間分を配信",""]
    def form(kind,name,old,revision):
        async def submit(j,*args):
            if kind=="privacy":
                values=[int(args[0])]
                require(5<=values[0]<=100,"最低人数は5〜100人です。")
            else:
                on,ch,t=args
                h,m=map(int,t.split(":"))
                require(on in ("0","1") and 0<=h<24 and 0<=m<60,"時刻・状態を確認してください。")
                values=[int(on),ch,h*60+m]
                if int(on):
                    require(secure(j.guild.get_channel(int(ch)),j.guild),"管理者専用の送信先とBot権限を確認してください。")
            confirm=Controls(j.user.id,admin="analytics")
            confirm.navigation=False
            async def save(l):
                await l.response.defer()
                if kind!="privacy" and values[0]:
                    require(secure(l.guild.get_channel(int(values[1])),l.guild),"送信先の権限が変わりました。")
                await s.configure(l.user.id,kind,revision,values,int(time.time()))
                await settings(l,"**保存しました**")
            confirm.button("キャンセル",configure)
            confirm.button("変更を確定",save,primary=True)
            await j.edit_original_response(view=confirm,embed=card(j.client,name+"の確認",
                describe(old)+"\n↓\n"+describe(values)+"\n配信設定変更時は旧設定の未送信分を停止します。"))
        fields=[("集計最低人数 5〜100",k)] if kind=="privacy" else [
                ("有効 1 / 無効 0",old[0]),("チャンネルID",old[1] or ""),("時刻 HH:MM",describe(old)[-5:])]
        lines.append(name+"　"+describe(old))
        view.button(name,modal("analytics",i.user.id,name,fields,submit),0)
    for kind,name in KINDS.items():
        form(kind,name,config[kind][:3],config[kind][3])
    form("privacy","少人数保護",[k],rev)
    from bot.extensions.core import home
    view.button("ホーム",home)
    view.button("戻る",update_overview)
    view.button("更新",configure)
    history=await s.read_snapshot(lambda c:list(c.execute("""SELECT due,kind,state,error FROM report_history
        WHERE guild=? ORDER BY due DESC LIMIT 5""",(s.guild,))))
    lines+=["",*[f"<t:{t}:d>　{KINDS[kind]}　{state} {err or ''}" for t,kind,state,err in history]]
    await i.edit_original_response(embed=card(i.client,"配信・集計設定","\n".join(lines)),view=view,attachments=[])
