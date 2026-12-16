from uuid import uuid4
import io

import discord
from bot.access import edit_image
from bot.profile.model import LIST_MODES
from bot.growth.store import load
from bot.economy.store import config as economy
from .model import RARITY_JA

from bot.access import Panel, private
from bot.activity.model import local
from bot.economy.model import InsufficientFunds
from bot.extensions.core import card
from .model import ASSETS, CATEGORIES, COLORS, RARITIES, SHOPS, ShopError, require
from .ranking import rates
from .roles import can_wear
from .store import stamp

TITLES = {"shop":"ショップ", "inventory":"所持品", "collection":"図鑑"}
METHODS = {**SHOPS, "drop":"無料ドロップ","achievement":"実績","season":"シーズン報酬"}


def system(i):
    return i.client.get_cog("Items")


class Controls(Panel):
    def button(self, label, callback, row=4, *, primary=False, disabled=False):
        b = discord.ui.Button(label=label, row=row, disabled=disabled,
                              style=discord.ButtonStyle.primary if primary else discord.ButtonStyle.secondary)
        b.callback = callback
        self.add_item(b)

    def select(self, label, options, callback, row, selected=None):
        menu = discord.ui.Select(placeholder=label, row=row, options=[
            discord.SelectOption(label=text[:100],value=str(key),default=key==selected)
            for key,text in options.items()])
        async def choose(i):
            await callback(i,menu.values[0])
        menu.callback = choose
        self.add_item(menu)

    async def on_error(self, i, error, item):
        if isinstance(error, InsufficientFunds):
            return await private(i,"残高が不足しています。")
        if isinstance(error, ShopError):
            return await private(i,str(error))
        await super().on_error(i,error,item)


def buying_state(x,player,balance,enabled,role_ok=True):
    if not enabled:
        return "販売停止"
    if player.level<x.level or player.prestige<x.prestige or not role_ok:
        return "条件未達成"
    if balance<x.cost:
        return "残高不足"
    return "購入可能"


async def buyer(store,user):
    return await store.read(lambda c:(load(c,store.g,str(user)),economy(c,store.g).enabled))


class Browser(Controls):
    def __init__(self, owner, mode):
        super().__init__(owner)
        self.mode = mode
        self.page = 0
        self.category = self.rarity = self.season = "*"
        self.shop = "regular"
        self.recent = True


    async def show(self,i,note=""):
        self.clear_items()
        store = system(i).store
        from bot.profile.store import prefs as read_preferences
        prefs=await store.read(lambda c:read_preferences(c,store.g,str(self.owner)))
        layout=prefs["list_mode"]
        items, owned, daily, _, cfg, unit = await store.data(self.owner)
        now = stamp()
        self.day = local(now).date().isoformat()
        lines = [note] if note else []
        if self.mode == "shop":
            self.select("店舗を切替", {k:v for k,v in SHOPS.items() if k!="none"}, self.filter("shop"),0,self.shop)
            candidates = [x for x in items.values() if x.shop==self.shop and x.on_sale(now)
                          and (x.shop!="daily" or x.code in daily)]
            balance = await store.bank.balance(self.owner)
            player,bank_on=await buyer(store,self.owner)
            lines.append(f"所持金　**{balance:,} {unit}**　・　{SHOPS[self.shop]}")
            if not cfg["enabled"]:
                lines.append("販売停止中")
            if self.shop=="daily":
                lines.append("0時更新（日本時間）")
        else:
            candidates = list(items.values())
            if self.mode=="inventory":
                candidates = sorted((x for x in candidates if x.code in owned and owned[x.code][0]),
                                    key=lambda x: owned[x.code][2],reverse=self.recent)
                self.button("古い順へ" if self.recent else "新しい順へ",self.sort,2)
                self.button("重複を一括分解",self.preview,2)
            else:
                counts = rates(items,owned)
                lines.append("　".join(f"{k} {a}/{b} ({a/b:.1%})" for k,(a,b) in counts.items()
                                       if k=="全体"))
                if self.season in counts:
                    a,b = counts[self.season]
                    lines.append(f"シーズン収集率　{a}/{b}　{a/b:.1%}")

        async def filters(j):
            await j.response.defer()
            await self.filters(j)
        self.button("絞り込み",filters,3 if self.mode=="shop" else 2)
        active=[v for v in (CATEGORIES.get(self.category),
                RARITY_JA[int(self.rarity)] if self.rarity!="*" else None,
                self.season if self.season!="*" else None) if v]
        if active:
            lines.append("条件　"+" ・ ".join(active))
        candidates = [x for x in candidates if self.category in ("*",x.category)
                      and self.rarity in ("*",str(x.rarity)) and self.season in ("*",x.season)]
        size=3 if layout=="detail" else 6
        pages = max(1,(len(candidates)+size-1)//size)
        self.page = max(0,min(self.page,pages-1))
        shown = candidates[self.page*size:(self.page+1)*size]
        enabled={"inventory","collection"}
        if self.mode!="shop" and cfg["enabled"] and await store.read(lambda c:economy(c,store.g).enabled):
            enabled.add("shop")
        for key,title in TITLES.items():
            if key!=self.mode and key in enabled:
                async def visit(j,k=key):
                    from bot.panels import open_private
                    await open_private(j,k,parent=self.mode,origin=getattr(i,"origin",None))
                self.button(title,visit,3 if self.mode=="shop" else 0)
        states={}
        fallback_lines=[]
        for x in shown:
            qty,locked,_,_,active = owned.get(x.code,(0,0,0,"",0))
            state = f"所持 ×{qty}" if qty else ("発見済・未所持" if x.code in owned else "未発見")
            cost=""
            if self.mode=="shop":
                state=buying_state(x,player,balance,cfg["enabled"] and bank_on,
                                   not x.role or can_wear(i.guild,i.user,x.role))
                if qty:
                    state=f"所持済み ×{qty} ・ "+state
                cost=f"{x.cost:,} {unit}　"
            states[x.code]=state+("　装備" if active else "")+("　保護" if locked else "")
            fallback_lines.append(f"\n**{x.name}** ・ {RARITY_JA[x.rarity]}\n{cost}{states[x.code]}")
        async def switch(j,value):
            await j.response.defer()
            await j.client.get_cog("Profiles").store.update(self.owner,prefs,{"list_mode":value})
            self.page=0
            await self.show(j)

        if self.mode=="shop":
            self.select("表示を切替",LIST_MODES,switch,2,layout)
            if shown:
                self.select("商品を見る",{x.code:f"{x.name}　{RARITY_JA[x.rarity]}　{x.cost:,} {unit}" for x in shown},self.detail,1)
        else:
            # Keep the final row available for paging and navigation.
            options={"item:"+x.code:x.name for x in shown}
            options.update({"mode:"+k:"表示 ・ "+v for k,v in LIST_MODES.items()})
            if self.mode=="collection":
                self.button("収集率",self.summary,2)
            async def action(j,value):
                prefix,key=value.split(":",1)
                if prefix=="mode":
                    return await switch(j,key)
                await self.detail(j,key)
            self.select("詳細を見る・表示を切替",options,action,3)
        if not shown:
            lines.append("該当するアイテムはありません。")
        if self.page:
            self.button("前へ",self.turn(-1),row=3 if self.mode=="shop" else 4)
        if self.page+1<pages:
            self.button("次へ",self.turn(1),row=3 if self.mode=="shop" else 4)
        embed = card(i.client,TITLES[self.mode]+(f"　{self.page+1} / {pages}" if pages>1 else ""),"\n\n".join(lines))
        if shown:
            from bot.studio import illustrate,products
            def read(c):
                return dict(c.execute("SELECT code,png FROM season_assets WHERE guild=? AND code IN ("+
                    ",".join("?" for x in shown)+")",(str(i.guild_id),*(x.code for x in shown))))
            fallback=embed.copy()
            fallback.description="\n".join(lines+fallback_lines)
            if layout=="text":
                return await i.edit_original_response(content=None,embed=fallback,attachments=[],view=self)
            await illustrate(i,embed,self,products,shown,unit if self.mode=="shop" else "",
                             await store.read(read),states,1 if layout=='detail' else 2,fallback=fallback)
        else:
            await i.edit_original_response(embed=embed,view=self,attachments=[])

    async def filters(self,i,page=0):
        view=Controls(self.owner)
        view.path=self.path
        def choose(field):
            async def apply(j,value):
                await j.response.defer()
                setattr(self,field,value)
                self.page=0
                await self.filters(j,page)
            return apply
        view.select("種別",{"*":"すべての種別",**CATEGORIES},choose("category"),0,self.category)
        view.select("レアリティ",{"*":"全レアリティ",**{str(n):v for n,v in enumerate(RARITY_JA)}},
                    choose("rarity"),1,self.rarity)
        if self.mode=="collection":
            items=(await system(i).store.data(self.owner))[0]
            seasons=sorted({x.season for x in items.values() if x.season},reverse=True)
            if seasons:
                page=min(page,(len(seasons)-1)//24)
                shown=seasons[24*page:24*(page+1)]
                view.select("シーズン",{"*":"全期間",**{s:s for s in shown}},choose("season"),2,self.season)
                if len(seasons)>24:
                    def turn(delta):
                        async def move(j):
                            await j.response.defer()
                            await self.filters(j,page+delta)
                        return move
                    view.button("前の期間",turn(-1),3,disabled=not page)
                    view.button("次の期間",turn(1),3,disabled=24*(page+1)>=len(seasons))
        async def reset(j):
            await j.response.defer()
            self.category=self.rarity=self.season="*"
            self.page=0
            await self.show(j)
        view.button("条件を解除",reset,3)
        view.button("戻る",self.back,4,primary=True)
        label=TITLES[self.mode]+" ｜ 絞り込み"
        await i.edit_original_response(content=None,embed=card(i.client,label,"条件を選び、戻ると一覧に反映されます。"),
                                       attachments=[],view=view)

    def filter(self,name):
        async def choose(i,value):
            await i.response.defer()
            setattr(self,name,value)
            self.page = 0
            await self.show(i)
        return choose

    def turn(self,delta):
        async def go(i):
            await i.response.defer()
            self.page += delta
            await self.show(i)
        return go

    async def sort(self,i):
        await self.filter("recent")(i,not self.recent)

    async def back(self,i):
        await i.response.defer()
        await self.show(i)

    async def summary(self,i):
        await i.response.defer()
        items,owned,*_ = await system(i).store.data(self.owner)
        groups = rates(items,owned)
        lines = [f"{key}　**{a}/{b}**　{a/b:.1%}" for key,(a,b) in groups.items()
                 if key in (*CATEGORIES.values(),*RARITIES,"常設","限定","全体")]
        view = Controls(self.owner)
        view.button("戻る",self.back)
        await i.edit_original_response(embed=card(i.client,"発見済みの割合","\n".join(lines)),view=view,attachments=[])

    async def detail(self,i,code):
        await i.response.defer()
        items,owned,_,_,cfg,unit = await system(i).store.data(self.owner)
        x = items[code]
        qty,locked,first,method,active = owned.get(code,(0,0,None,None,0))
        text = [f"{RARITY_JA[x.rarity]}　・　{CATEGORIES[x.category]}　・　所持 ×{qty}",x.description,
                SHOPS[x.shop]+(" / 無料ドロップ" if x.droppable and not x.retired else "")
                +("　販売外" if not x.on_sale(stamp()) else f"　**{x.cost:,} {unit}**")
                +(f"（{x.discount}%引）" if x.discount else ""),
                f"購入条件　Lv.{x.level} 以上　転生 {x.prestige} 回以上",
                f"分解　{x.salvage:,} {unit}" if x.recyclable and x.salvage else "分解不可"]
        if x.level<=1 and not x.prestige:
            text.pop(3)
        if x.starts:
            text.append(f"<t:{x.starts}:f> 〜 <t:{x.ends}:f>　{x.season}")
        if first is not None:
            text.append(f"初回　<t:{first}:f>　{METHODS[method]}"+("　装備中" if active else "")+("　ロック中" if locked else ""))
        view = Controls(self.owner)
        view.button("戻る",self.back)
        if self.mode=="shop":
            day = self.day
            balance=await system(i).store.bank.balance(self.owner)
            text.insert(0,f"所持金　**{balance:,} {unit}**")
            player,bank_on=await buyer(system(i).store,self.owner)
            state=buying_state(x,player,balance,cfg["enabled"] and bank_on and x.on_sale(stamp()),
                               not x.role or can_wear(i.guild,i.user,x.role))
            ref=uuid4().hex
            async def purchase(j):
                await j.response.defer()
                current=await system(j).store.bank.balance(self.owner)
                async def commit(k):
                    await k.response.defer()
                    bill = await system(k).store.buy(self.owner,x,ref,day=day,
                        role_check=lambda rid:can_wear(k.guild,k.user,rid))
                    await self.show(k,f"購入完了　{x.name}　−{bill.amount:,} {unit}")
                await self.confirm(j,"購入確認",f"**{x.name}**　−{x.cost:,} {unit}\n所持金　{current:,} → {current-x.cost:,} {unit}",commit)
            view.button(state if state!="購入可能" else f"{x.cost:,} {unit} で購入",purchase,primary=True,disabled=state!="購入可能")
        if self.mode=="inventory":
            async def lock(j):
                await j.response.defer()
                await system(j).store.lock(self.owner,code,not locked)
                await self.show(j)
            async def equip(j):
                await j.response.defer()
                cog = system(j)
                role = await cog.store.equip(self.owner,code,not active,
                                            role_check=lambda rid:can_wear(j.guild,j.user,rid))
                note = "装備情報を更新しました。"
                if role and not await cog.roles.sync(j.guild,self.owner):
                    note = "装備を保存しました。ロール同期は保留中です。"
                await self.show(j,note)
            if x.category!="collection":
                view.button("外す" if active else "装備",equip,disabled=bool(x.role and x.retired and not active))
            view.button("保護解除" if locked else "ロック",lock)
            view.button("1個分解",lambda j:self.preview(j,code),disabled=bool(locked or active or qty<2 or not x.recyclable or not x.salvage))
        embed = card(i.client,x.icon+" "+x.name,"\n\n".join(text))
        embed.colour = COLORS[x.rarity]
        embed.set_image(url="attachment://item.png")
        stored = await system(i).store.read(lambda c:c.execute(
            "SELECT png,purpose FROM season_assets WHERE guild=? AND code=?",(str(i.guild_id),code)).fetchone())
        if stored and stored[1]!="sale":
            embed.description += "\nシーズン報酬　"+x.season
        src = io.BytesIO(stored[0]) if stored else ASSETS/(x.asset+".png")
        try:
            image=discord.File(src,filename="item.png")
        except OSError:
            embed.set_image(url=None)
            return await i.edit_original_response(embed=embed,view=view,attachments=[])
        await edit_image(i, embed=embed,view=view,attachments=[image])

    async def confirm(self,i,title,body,commit):
        view = Controls(self.owner)
        view.button("キャンセル",self.back)
        view.button(title.removesuffix("確認")+"を確定",commit,primary=True)
        await i.edit_original_response(embed=card(i.client,title,body),view=view,attachments=[])

    async def preview(self,i,code=None):
        await i.response.defer()
        store = system(i).store
        items,*_,unit = await store.data(self.owner)
        plan = await store.plan(self.owner,code)
        require(plan,"分解できる重複アイテムがありません。")
        ref = uuid4().hex
        total = sum(q*v for _,q,v,_ in plan)
        lines = [f"{items[k].name} ×{q}　+{q*v:,} {unit}" for k,q,v,_ in plan]
        async def commit(j):
            await j.response.defer()
            bill = await store.dismantle(self.owner,plan,ref,code)
            await self.show(j,f"分解完了　+{bill.amount:,} {unit}")
        body = "\n".join(lines[:40])+(f"\nほか {len(lines)-40} 種" if len(lines)>40 else "")
        await self.confirm(i,"分解確認",body+f"\n\n合計 {len(lines)} 種　**+{total:,} {unit}**",commit)
