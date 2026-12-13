from bot.extensions.core import card
from bot.shop.admin import modal
from bot.shop.model import require
from bot.shop.views import Controls
from .model import condition
from .views import cog


async def dashboard(i,page=0,achievements=False):
    scope="achievements" if achievements else "profiles"
    store = cog(i).store
    rev,cfg = await store.settings()
    uid = i.user.id
    book = await store.library(uid)
    view = Controls(uid,admin=scope)
    view.nested=False
    view.section='achievements' if achievements else 'profiles'
    def overview(c):
        def count(table):
            return c.execute(f"SELECT count(*) FROM {table} WHERE guild=?",(store.g,)).fetchone()[0]
        errors,last = c.execute("SELECT errors,last_error FROM profile_config WHERE guild=?",(store.g,)).fetchone()
        failed = c.execute("SELECT count(*) FROM achievement_queue WHERE guild=? AND error IS NOT NULL",(store.g,)).fetchone()[0]
        return count("achievement_members"),count("achievement_history"),count("equipped_title"),errors,last,failed
    total,done,equipped,errors,last,failed = await store.read(overview)
    keys = list(book["rules"])
    async def back(j):
        await j.response.defer()
        await dashboard(j,page,achievements)
    async def turn(j):
        await j.response.defer()
        await dashboard(j,1-page,achievements)
    async def confirm(j,text,**kwargs):
        panel = Controls(uid,admin=scope)
        panel.section=scope
        panel.nested=True
        async def save(k):
            await k.response.defer()
            await store.configure(rev,**kwargs)
            await dashboard(k,achievements=achievements)
        panel.button("破棄",back)
        panel.button("保存",save,primary=True)
        await j.edit_original_response(view=panel,embed=card(j.client,"変更の確認",text))
    async def edit(j,key):
        metric,goal,r = book["rules"][key]
        async def submit(k,target,xp,coins,title,item):
            reward = dict(xp=int(xp),coins=int(coins),title=title,item=item)
            text = (f"{key}　{condition(metric,int(target))}\n{xp} XP・{coins} 通貨\n"
                    f"称号 {title or 'なし'}　アイテム {item or 'なし'}\n達成済みの履歴は維持します。")
            await confirm(k,text,rule=(key,int(target),reward))
        await modal(scope,uid,"条件・追加報酬",[
            ("条件値（VCは時間・全種は1）",goal),("XP 0〜100",r["xp"]),("通貨 0〜50",r["coins"]),
            ("称号ID",r["title"]),("アイテムID",r["item"])],submit)(j)
    if achievements: view.select("実績を編集",{k:k+" ｜ "+condition(*book["rules"][k][:2]) for k in keys[page*25:page*25+25]},edit,0)
    if achievements: view.button("次の25件",turn,1)
    async def design(j,color,bg,frame,theme):
        await confirm(j,f"{color}　背景 {bg}　フレーム {frame}　テーマ {theme}",
                      cfg=dict(cfg,color=color,background=bg,frame=frame,theme=theme))
    if not achievements: view.button("デザイン・素材",modal(scope,uid,"未装備時の素材ID（空欄で解除）",[
        ("アクセント #RRGGBB",cfg["color"]),("背景",cfg["background"]),
        ("フレーム",cfg["frame"]),("テーマ",cfg["theme"])],design),1)
    async def register(j,key,names,desc,style,route):
        en,ja = names.split("|")
        r,color = style.split()
        source,req = route.split()
        require(source in ("achievement","purchase","prestige","found","orders","season"),"条件の種類が不正です。")
        await confirm(j,f"{key}　{names}\n{desc}\n{style}　{route}",title=(key,en,ja,desc,int(r),color,source,req))
    if achievements: view.button("称号登録",modal(scope,uid,"新規称号",[
        ("ID",""),("英語名|日本語名",""),("説明",""),("レアリティ0〜5 色","1 #8BE4D1"),
        ("条件種別 値","prestige 1")],register),1)
    def flip(key,name):
        async def change(j):
            await j.response.defer()
            await confirm(j,name+("を停止" if cfg[key] else "を有効化"),cfg={**cfg,key:not cfg[key]})
        return change
    for key,name in (("profile","プロフィール"),("achievements","実績"),("titles","称号")):
        if (key=="profile")==achievements:
            continue
        view.button(name+(" ON" if cfg[key] else " OFF"),flip(key,name),2)
    from bot.analytics.privacy import groups
    allowed=await groups(i,"SELECT member,1 FROM achievement_history WHERE guild=? UNION ALL SELECT member,2 FROM equipped_title WHERE guild=?",(store.g,))
    body = (f"対象 {total:,} 人　実績達成率 {done/max(1,total*len(keys)):.1%}　称号装備率 {equipped/max(1,total):.1%}\n"
            f"描画エラー {errors} 件　直近 {last or 'なし'}　実績保留 {failed} 件\n\n"
            "称号条件　achievement 実績ID / purchase 商品ID / prestige 転生数 / found 発見数 / orders 購入数\n"
            "素材はショップの登録済み画像IDを利用します。")
    if not {1,2}<=allowed:
        body="実績達成率・称号装備率　データ不足\n"+body.split("\n",1)[1]
    if not achievements:
        body=f"描画エラー {errors} 件　直近 {last or 'なし'}"
    await i.edit_original_response(view=view,embed=card(i.client,"実績・称号管理" if achievements else "プロフィール管理",body))
