import io

import discord
from bot.access import edit_image

from bot.access import authorize, private
from bot.extensions.core import card
from bot.growth.model import gauge
from bot.shop.model import RARITY_JA as RARITIES, ShopError, require
from bot.shop.views import Controls
from .model import CATEGORIES, FIELDS, META, condition
from .present import card_data, milestone, requirement, reward_text

CUSTOM = dict(background="背景",frame="フレーム",theme="テーマ",title="称号",
              favorite="お気に入り実績",jewel="お気に入りコレクション")


def cog(i):
    return i.client.get_cog("Profiles")


async def show(i,target,detail=False,draft=None,base=None,as_public=False):
    app = cog(i)
    owner = i.user.id==target.id and not as_public
    args = app.store,target.id,owner,detail,target.display_name,i.client.config.name,draft
    try:
        data = await card_data(*args)
    except ShopError as exc:
        return await i.edit_original_response(content=str(exc),embed=None,view=None,attachments=[])
    view = Controls(i.user.id)
    preview = draft is not None
    async def switch(j):
        await j.response.defer()
        await show(j,target,not detail,draft,base,as_public)
    view.button("基本カード" if detail else "詳細カード",switch,row=0)
    if preview:
        async def confirm(j):
            await j.response.defer()
            await app.store.update(target.id,base,{k:v for k,v in draft.items() if base[k]!=v})
            app.renderer.invalidate(target.id)
            await show(j,target,detail)
        view.button("変更を保存",confirm,primary=True)
        view.button("キャンセル",home)
    elif owner:
        view.button("プロフィール編集",customize,0,primary=True)
        view.button("公開・通知設定",preferences,0)
    extra=[discord.utils.escape_markdown(data.get("bio","")),data.get("honors","")]
    if not detail:
        extra.extend(f"{k}　{v}" for k,v in data.get("summary",[]) if "順位" in k and len(data["summary"])>2)
        if "prestige" in data:
            extra.append(f"転生 {data['prestige']:,}回")
    caption="\n".join(filter(None,extra))
    lines=[str(data["name"]),caption]
    if "level" in data:
        lines.append(f"Lv.{data['level']}　{data['remaining']}")
    lines.extend(f"{k}　{v}" for k,v in data.get("summary",[])+data["metrics"] if f"{k}　{v}" not in extra)
    fallback=card(i.client,"プロフィール","\n".join(lines)[:4000])
    try:
        png = await app.renderer.image(target.id,owner,data,getattr(target,"display_avatar",None))
    except Exception as error:
        await app.store.error(error)
        return await i.edit_original_response(content="画像を生成できませんでした。再表示してください。",
            embed=fallback if owner and not preview else card(i.client,"プロフィール",target.display_name),attachments=[],view=None if preview else view)
    if not owner:
        try:
            require(data==await card_data(*args),"情報が変わりました。再表示してください。")
        except ShopError as error:
            app.renderer.invalidate(target.id)
            return await i.edit_original_response(content=str(error),attachments=[],view=None,embed=None)
    await edit_image(i, fallback=fallback if owner and not preview else None,content="他のユーザーからの見え方" if as_public else ("プレビュー　・　未保存\n"+caption) if preview else None,
        embed=discord.Embed(description=caption).set_image(url="attachment://profile.png") if caption and not preview else None,
        view=view,attachments=[discord.File(io.BytesIO(png),filename="profile.png")])


async def home(i):
    await i.response.defer()
    await show(i,i.user)


async def preview(i,key,value,base=None):
    if not i.response.is_done():
        await i.response.defer()
    base = base or await cog(i).store.preferences(i.user.id)
    await show(i,i.user,key=="favorite" or (key=="fields" and not set(value)&{"growth","balance","rank"}),
               {**base,key:value},base)


class Bio(discord.ui.Modal,title="自己紹介"):
    def __init__(self,owner,base):
        super().__init__(timeout=180)
        self.owner,self.base = owner,base
        self.text = discord.ui.TextInput(label="自己紹介",default=base["bio"],required=False,max_length=90)
        self.add_item(self.text)

    async def interaction_check(self,i):
        return await authorize(i,owner=self.owner)

    async def on_submit(self,i):
        await preview(i,"bio",self.text.value.strip(),self.base)


async def customize(i):
    await i.response.defer()
    book = await cog(i).store.library(i.user.id)
    base = book["prefs"]
    view = Controls(i.user.id)
    async def pick(j,key,page=0):
        await j.response.defer()
        if key=="title":
            options = {k:book["titles"][k]["en"] for k in book["unlocked"]}
        elif key=="favorite":
            options = {k:condition(*milestone(book,k)) for k in book["done"]}
        else:
            options = {k:book["items"][k].name for k,v in book["owned"].items()
                       if v[0] and book["items"][k].category==("collection" if key=="jewel" else key)}
        chooser = Controls(i.user.id)
        async def choose(k,value):
            await preview(k,key,"" if value=="-" else value,base)
        chooser.select(CUSTOM[key],{"-":"解除",**dict(list(options.items())[page*24:page*24+24])},choose,0)
        if len(options)>24:
            chooser.button("次のページ",lambda k:pick(k,key,(page+1)%((len(options)+23)//24)))
        chooser.button("戻る",customize)
        await j.edit_original_response(embed=card(i.client,CUSTOM[key],"選択してプレビュー"),view=chooser)
    view.select("カスタマイズ項目",CUSTOM,pick,0)
    async def bio(j):
        await j.response.send_modal(Bio(i.user.id,base))
    view.button("自己紹介",bio)
    view.button("称号を日本語に" if base["language"]=="en" else "称号を英語に",
                lambda j:preview(j,"language","ja" if base["language"]=="en" else "en",base))
    view.button("統計の表示設定",preferences)
    view.button("戻る",home)
    await i.edit_original_response(content=None,attachments=[],view=view,
        embed=card(i.client,"カスタマイズ","所持品や達成済みの実績を選び、カードを確認してから保存します。"))


async def preferences(i):
    await i.response.defer()
    await settings_view(i)


async def settings_view(i):
    app = cog(i)
    uid = i.user.id
    p = await app.store.preferences(uid)
    view = Controls(uid)
    async def change(j,changes):
        await j.response.defer()
        await app.store.update(uid,p,changes)
        app.renderer.invalidate(uid)
        await settings_view(j)
    def flip(key):
        return lambda j:change(j,{key:not p[key]})
    view.button("非公開にする" if p["public"] else "公開する",flip("public"))
    view.button("実績通知 "+("ON" if p["notify"] else "OFF"),flip("notify"))
    view.button("称号通知 "+("ON" if p["notify_title"] else "OFF"),flip("notify_title"))
    view.button("DMに戻す",lambda j:change(j,{"destination":"dm"}))
    view.button("プロフィール",home)
    fields = discord.ui.Select(placeholder="表示統計を選択",min_values=0,max_values=len(FIELDS),row=0,
        options=[discord.SelectOption(label=v,value=k,default=k in p["fields"]) for k,v in FIELDS.items()])
    async def select(j):
        await preview(j,"fields",list(fields.values),p)
    fields.callback = select
    view.add_item(fields)
    channel = discord.ui.ChannelSelect(channel_types=[discord.ChannelType.text],row=1,placeholder="通知先チャンネル")
    async def select_channel(j):
        dest = j.guild.get_channel(channel.values[0].id)
        require(dest and dest.permissions_for(j.user).send_messages and dest.permissions_for(j.user).view_channel,
                "投稿可能なチャンネルを選択してください。")
        await change(j,{"destination":str(dest.id)})
    channel.callback = select_channel
    view.add_item(channel)
    dest = "DM" if p["destination"]=="dm" else f"<#{p['destination']}>"
    text = ("公開範囲　**"+("全員" if p["public"] else "自分のみ")+"**　・　通知先　"+dest+
            "\n統計・通貨の非公開設定が優先されます。チャンネル通知は公開時のみです。"
            "\n\n既にDiscordへ投稿された公開画像は、設定変更後も完全には回収できません。")
    await i.edit_original_response(embed=card(i.client,"プロフィール設定",text),view=view,content=None,attachments=[])


async def browse(i,kind,category="*",status="*",page=0):
    book = await cog(i).store.library(i.user.id)
    achievements = kind=="achievements"
    require(book["cfg"][kind],"この機能は停止中です。")
    view = Controls(i.user.id)
    master = book["rules"] if achievements else book["titles"]
    earned = book["done"] if achievements else book["unlocked"]
    groups = {v:v for v in CATEGORIES} if achievements else {str(n):v for n,v in enumerate(RARITIES)}
    def group(k):
        return META[master[k][0]][0] if achievements else str(master[k]["rarity"])
    keys = [k for k in master if category in ("*",group(k)) and status in ("*",str(int(k in earned)))]
    pages = max(1,(len(keys)+4)//5)
    page = min(page,pages-1)
    async def move(j,cat=category,state=status,n=0):
        await j.response.defer()
        await browse(j,kind,cat,state,n)
    view.select("カテゴリ" if achievements else "レアリティ",{"*":"すべて",**groups},
                lambda j,v:move(j,cat=v),0,category)
    view.select("状態",{"*":"全件","1":"達成済み" if achievements else "所持","0":"未達成" if achievements else "未獲得"},
                lambda j,v:move(j,state=v),1,status)
    slot = "favorite" if achievements else "title"
    lines,options = [],{}
    for k in keys[page*5:page*5+5]:
        mark = "◆" if k==book["prefs"][slot] else "✓" if k in earned else "○"
        stamp = f"　<t:{earned[k]}:d>" if k in earned else ""
        if achievements:
            metric,goal,reward = master[k]
            title = condition(*milestone(book,k))
            if k in earned and title!=condition(metric,goal):
                title += "（現在 "+condition(metric,goal)+"）"
            amount,target = book["progress"].get(k,(0,goal))
            progress = "達成済み" if k in earned else f"{gauge(amount,max(1,target))}　{amount:,}/{target:,}"+(" 秒" if metric=="voice" else "")
            lines.append(f"{mark} **{title}**{stamp}\n{progress}　報酬　{reward_text(book['received'].get(k,reward),book)}")
        else:
            t = master[k]
            title = t["en"]+" ・ "+t["ja"]
            lines.append(f"{mark} **{title}**　{RARITIES[t['rarity']]}{stamp}\n{t['description']}　／　{requirement(k,book)}")
        if k in earned:
            options[k] = title
    if options:
        view.select("お気に入りに登録" if achievements else "装備",options,
                    lambda j,v:preview(j,slot,v,book["prefs"]),2)
    if book["prefs"][slot]:
        view.button("解除",lambda j:preview(j,slot,"",book["prefs"]))
    view.button("前へ",lambda j:move(j,n=page-1),disabled=page==0)
    view.button("次へ",lambda j:move(j,n=page+1),disabled=page+1>=pages)
    name = "実績" if achievements else "称号"
    title = f"{name}　{len(earned)}/{len(master)}　{len(earned)/len(master):.1%}　・　{page+1}/{pages}"
    await i.edit_original_response(view=view,embed=card(i.client,title,"\n\n".join(lines) or "該当なし"))
