from dataclasses import replace
from datetime import datetime
import re

import discord
from bot.choices import guild_field, value as input_value

from bot.access import authorize, failure, private
from bot.activity.model import JST, local
from bot.extensions.core import card
from .model import CATEGORIES, RARITIES, SHOPS, Item, ShopError, require, validate_config
from .roles import safe_role
from .views import Controls, system


def probability(value):
    require(re.fullmatch(r"[0-9]{1,3}(\.[0-9]{1,2})?",value),"確率は百分率で小数第2位まで指定してください。")
    whole,_,fraction = value.partition(".")
    return int(whole)*100+int(fraction.ljust(2,"0"))


def when(value):
    return int(datetime.strptime(value,"%Y-%m-%d %H:%M").replace(tzinfo=JST).timestamp()) if value else 0


def date(ts):
    return local(ts).strftime("%Y-%m-%d %H:%M") if ts else ""


class Form(discord.ui.Modal):
    def __init__(self,owner,title,fields,submit,scope="shop"):
        self.scope=scope
        super().__init__(title=title,timeout=300)
        self.owner,self.submit = owner,submit
        for label,value in fields:
            if label=="チャンネルID":
                self.add_item(guild_field("配信先チャンネル",[value]))
            elif label.startswith("装飾ロールID"):
                self.add_item(guild_field("装飾ロール（任意）",[value],role=True))
            else:
                self.add_item(discord.ui.TextInput(label=label,default=str(value),required=False,max_length=180))

    async def interaction_check(self,i):
        return await authorize(i,owner=self.owner,admin=self.scope)

    async def on_submit(self,i):
        if not await self.interaction_check(i):
            return
        await i.response.defer()
        try:
            await self.submit(i,*(input_value(field) for field in self.children))
        except ShopError as error:
            await private(i,str(error))
        except (ValueError,OverflowError,OSError):
            await private(i,"数値・日付・分類の入力形式を確認してください。")

    async def on_error(self,i,error):
        await failure(i,error)


def modal(scope,owner,title,fields,submit):
    async def open_form(i):
        if not await authorize(i,owner=owner,admin=scope):
            return
        await i.response.send_modal(Form(owner,title,fields,submit,scope))
    return open_form


async def dashboard(i,page=0):
    store = system(i).store
    owner = i.user.id
    view = Controls(owner,admin="shop")
    view.section="shop"
    view.nested=False
    items,_,_,rev,cfg,unit = await store.data(owner)
    orders,paid,count,issued,drops,errors,roles = await store.overview()
    from bot.analytics.privacy import groups
    allowed=await groups(i,'SELECT member,-1 FROM shop_orders WHERE guild=? UNION ALL SELECT member,-2 FROM salvage_history WHERE guild=? UNION ALL SELECT member,rarity FROM drop_history WHERE guild=?',
                         (str(i.guild_id),str(i.guild_id)),money=True)
    pages = (len(items)+19)//20
    body = [f"販売　**{'ON' if cfg['enabled'] else 'OFF'}**　・　商品 {len(items)} 種",
            f"購入 {orders:,} 件　−{paid:,} {unit}\n分解 {count:,} 個　+{issued:,} {unit}\n純消費　{paid-issued:+,} {unit}" if {-1,-2}<=allowed else "購入・分解　データ不足",
            f"投稿 {cfg['message']/100:g}%　VC {cfg['voice']/100:g}%　上限 {cfg['cap']} 個 / 日",
            "\n".join(f"{r}　{w/100:g}%　・　"+(f"{drops[n]:,} 個" if n in allowed else "データ不足") for n,(r,w) in
                      enumerate(zip(RARITIES,cfg["weights"]))),
            f"抽選エラー {errors}　同期保留 {roles}"]
    async def select(j,code):
        await j.response.defer()
        await edit(j,rev,items[code],False)
    view.select(f"商品を編集　{page+1}/{pages}",
                {x.code:f"{x.code} ｜ {x.name}" for x in list(items.values())[page*20:page*20+20]},select,0)
    async def turn(j):
        await j.response.defer()
        await dashboard(j,(page+1)%pages)
    view.button("次の20件",turn,1,disabled=pages==1)

    async def create(j,code,name,category,asset,role):
        key = {v:k for k,v in CATEGORIES.items()}.get(category,category)
        require(key in CATEGORIES and code not in items and bool(name),"種別・新規ID・名称を確認してください。")
        x = Item(code,name,name,"◇",asset,key,0,6000 if key=="role" else 1500,20,role=role or None,
                 prestige=int(key=="prestige"))
        await edit(j,rev,x,True)
    view.button("新規登録",modal("shop",owner,"アイテム登録",[
        ("固有ID",""),("名称",""),("種別（日本語）","背景"),("画像ID","background_1"),("装飾ロールID（該当時）","")],create),1)

    async def configure(j,enabled,msg,vc,cap,weights):
        require(enabled in ("ON","OFF"),"ON または OFF を指定してください。")
        draft = dict(enabled=enabled=="ON",message=probability(msg),voice=probability(vc),cap=int(cap),
                     weights=[probability(w.strip()) for w in weights.split(",")])
        validate_config(draft)
        confirm = Controls(owner,admin="shop")
        confirm.section="shop"
        confirm.nested=True
        async def save(k):
            await k.response.defer()
            await store.save(owner,rev,cfg=draft)
            await dashboard(k)
        confirm.button("戻る",back)
        confirm.button("設定を反映",save,primary=True)
        previous=f"現在　販売 {'ON' if cfg['enabled'] else 'OFF'}　投稿 {cfg['message']/100:g}%　VC {cfg['voice']/100:g}%　上限 {cfg['cap']} 個"
        text = previous+"\n変更後　"+f"販売 {enabled}　投稿 {msg}%　VC {vc}%　上限 {cap} 個\nレアリティ順（%）　{weights}"
        await j.edit_original_response(embed=card(j.client,"設定変更の確認",text),view=confirm)
    view.button("販売・抽選設定",modal("shop",owner,"ショップ設定",[
        ("販売 ON / OFF","ON" if cfg["enabled"] else "OFF"),("投稿 %",cfg["message"]/100),("VC %",cfg["voice"]/100),
        ("1日の上限",cfg["cap"]),("COMMON → MYTHIC（%）",",".join(f"{w/100:g}" for w in cfg["weights"]))],configure),1)
    await i.edit_original_response(embed=card(i.client,"ショップ管理","\n\n".join(body)),view=view)


async def back(i):
    await i.response.defer()
    await dashboard(i)


async def edit(i,rev,x,create):
    owner = i.user.id
    view = Controls(owner,admin="shop")
    view.section="shop"
    view.nested=True
    async def update(j,**changes):
        await edit(j,rev,replace(x,**changes),create)
    async def rarity(j,value):
        await j.response.defer()
        await update(j,rarity=int(value))
    async def shop(j,value):
        await j.response.defer()
        await update(j,shop=value,starts=x.starts if value=="limited" else 0,ends=x.ends if value=="limited" else 0)
    view.select("レアリティ",dict(enumerate(RARITIES)),rarity,0,x.rarity)
    view.select("店舗",SHOPS,shop,1,x.shop)
    async def identity(j,name,desc,icon,asset):
        await update(j,name=name,description=desc,icon=icon,asset=asset)
    view.button("名称・素材",modal("shop",owner,"表示設定",[
        ("名称",x.name),("説明",x.description),("アイコン",x.icon),("画像ID",x.asset)],identity),2)
    async def price(j,cost,discount,salvage,level,prestige):
        await update(j,price=int(cost),discount=int(discount),salvage=int(salvage),level=int(level),prestige=int(prestige))
    view.button("価格・条件",modal("shop",owner,"価格・条件",[
        ("価格",x.price),("割引率 %",x.discount),("分解額",x.salvage),("最低レベル",x.level),("最低転生回数",x.prestige)],price),2)
    async def period(j,start,end,season):
        await update(j,starts=when(start),ends=when(end),season=season)
    view.button("販売期間",modal("shop",owner,"日本時間 YYYY-MM-DD HH:MM",[
        ("開始",date(x.starts)),("終了",date(x.ends)),("シーズン YYYY-MM",x.season)],period),2)
    def toggle(key):
        async def change(j):
            await j.response.defer()
            await update(j,**{key:not getattr(x,key)})
        return change
    for key,label in (("selling","販売"),("recyclable","分解"),("droppable","抽選"),("retired","論理削除")):
        view.button(label+(" ON" if getattr(x,key) else " OFF"),toggle(key),3)
    async def save(j):
        await j.response.defer()
        await system(j).store.save(owner,rev,item=x,create=create,role_check=lambda rid:safe_role(j.guild,rid))
        await dashboard(j)
    view.button("破棄",back)
    view.button("内容を確認して保存",save,primary=True)
    text = (f"{x.icon} {x.name}　{CATEGORIES[x.category]}　画像 {x.asset}\n{x.description}\n\n"
            f"{x.price:,}（−{x.discount}%）→ **{x.cost:,}**　分解 {x.salvage:,}\n"
            f"Lv.{x.level}　転生 {x.prestige} 回　ロール {x.role or 'なし'}\n"
            f"{date(x.starts)} 〜 {date(x.ends)}　{x.season}\n\n"
            "種別　背景・フレーム・テーマ・装飾ロール・コレクション・転生限定・シーズン限定")
    await i.edit_original_response(embed=card(i.client,"変更内容の確認 ｜ "+x.code,text),view=view)
