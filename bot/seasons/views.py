import discord

from bot.extensions.core import card
from bot.growth.model import gauge,xp_text
from bot.growth.store import score,season_at
from bot.shop.views import Controls
from bot.shop.store import stamp
from bot.content import DATA
from .model import METRICS,STATES,MONTHLY
from .ranking import board,scores,visibility,qualified
from .store import history,settings

MEDALS = {1:"🥇",2:"🥈",3:"🥉"}


def store(i):
    return i.client.get_cog("SeasonSystem").store


def embed(i,s,title,lines):
    result = card(i.client,title,"\n".join(lines))
    result.colour = int(s.color[1:],16)
    return result


def label(s):
    return f"S{s.number:02}　{s.key} {s.name}　｜　"+(STATES[s.state] if s.enabled else "休止")


def periods(view,rows,key,callback,offset=0):
    async def choose(j,value):
        await j.response.defer()
        if value=="older":
            await callback(j,key,offset+23)
        elif value=="newer":
            await callback(j,key,offset-23)
        else:
            await callback(j,value,offset)
    options = {s.key:label(s) for s in rows[offset:offset+23]}
    if offset:
        options["newer"] = "新しい履歴へ"
    if offset+23<len(rows):
        options["older"] = "古い履歴へ"
    view.select("シーズンを選択",options,choose,1,key)


class Ranking(Controls):
    def __init__(self,owner,key=None,metric="xp"):
        super().__init__(owner)
        self.plain=False
        self.page = self.offset = 0
        self.key = key
        self.metric = metric
        self.monthly = metric in MONTHLY

    async def render(self,i):
        if not hasattr(i.client.get_cog("SeasonSystem"),"store"):
            # The growth extension can also run alone in an offline environment.
            rows,_,_ = await i.client.get_cog("Growth").store.rank(self.owner)
            body = "\n".join(f"{pos}位　<@{uid}>　{xp_text(v)} XP" for uid,v,pos in rows)
            return await i.edit_original_response(embed=card(i.client,"累計XP",body or "対象外"))
        if self.key is None and (await store(i).seasons())[0].key!=season_at(stamp()):
            await store(i).tick()
        s,result = await store(i).rank(self.owner,self.metric,self.key,self.page)
        self.page = result.page
        for child in self.children[:]:
            if child.row==1:
                self.remove_item(child)
        async def change(j,key,offset):
            self.key,self.offset,self.page = key,offset,0
            await self.render(j)
        periods(self,await store(i).seasons(),s.key,change,self.offset)
        self.prev.disabled = not self.page
        self.next.disabled = self.page+1>=result.pages
        for b in (self.prev,self.next):
            if result.pages==1:
                self.remove_item(b)
            elif b not in self.children:
                self.add_item(b)
        self.toggle.label = "累計XPへ" if self.metric!="xp" else "今シーズンXPへ"
        for opt in self.metric_select.options:
            opt.default = opt.value==self.metric
        mine=f"{result.mine:,}位" if result.mine else "対象外"
        own=result.own or ""
        lines=[f"**自分の順位　{mine}**　{own}"]
        if result.gap:
            lines.append("直上との差　"+result.gap)
        if result.previous:
            lines.append(f"前回確定　{result.previous}位　（{result.previous-result.mine:+}）")
        lines.append(label(s))
        if result.pages>1:
            lines.append(f"{self.page+1} / {result.pages} ページ")
        if not result.rows:
            lines.append("公開中の記録はありません。")
        if self.metric=="xp_month":
            cfg=await store(i).read(lambda c:settings(c,store(i).g,s.revision))
            lines.append(f"入賞条件　公開参加・有効{cfg['days']}日・{cfg['minimum']:,} XP")
        leaders=[]
        full=[]
        guild=getattr(i,"guild",None)
        for uid,score_text,pos in result.rows:
            line=f"**{pos}位**　<@{uid}>　{score_text}"
            full.append(line)
            member=guild.get_member(int(uid)) if guild else None
            leaders.append((pos,member.display_name if member else f"メンバー …{str(uid)[-4:]}",score_text))

        name=("実績" if self.metric=="completion" else METRICS[self.metric])+"ランキング"
        fallback=embed(i,s,name,lines+full)
        self.rewards.disabled=not s.enabled
        if self.metric not in ("xp","xp_month"):
            self.remove_item(self.toggle)
        elif self.toggle not in self.children:
            self.add_item(self.toggle)
        self.text_mode.disabled=not leaders
        if leaders and not self.plain:
            from bot.studio import illustrate,podium
            extent=[f"{leaders[0][0]}位〜{leaders[-1][0]}位"] if leaders[0][0]!=leaders[-1][0] else []
            await illustrate(i,embed(i,s,name,lines+extent),self,podium,leaders,fallback=fallback)
        else:
            await i.edit_original_response(embed=fallback,view=self,attachments=[])

    @discord.ui.button(label="文字表示",row=3)
    async def text_mode(self,i,b):
        await i.response.defer()
        self.plain=not self.plain
        b.label="画像表示" if self.plain else "文字表示"
        await self.render(i)

    @discord.ui.button(label="シーズン・報酬",row=3)
    async def rewards(self,i,b):
        await i.response.defer()
        await season(i,self.key)

    @discord.ui.select(row=0,placeholder="ランキングを選択",options=[
        discord.SelectOption(label="実績数・達成率" if k=="completion" else METRICS[k],value=k,description=group)
        for group,keys in DATA["groups"].items() for k in keys if k!="achievements"])
    async def metric_select(self,i,menu):
        await i.response.defer()
        self.metric = menu.values[0]
        self.monthly = self.metric in MONTHLY
        self.page = 0
        await self.render(i)

    @discord.ui.button(label="前へ",row=2)
    async def prev(self,i,b):
        await i.response.defer()
        self.page -= 1
        await self.render(i)

    @discord.ui.button(label="次へ",row=2)
    async def next(self,i,b):
        await i.response.defer()
        self.page += 1
        await self.render(i)

    @discord.ui.button(label="今シーズンXPへ",row=2,style=discord.ButtonStyle.primary)
    async def toggle(self,i,b):
        await i.response.defer()
        self.monthly = self.metric=="xp"
        self.metric = "xp_month" if self.monthly else "xp"
        self.key,self.page,self.offset = None,0,0
        await self.render(i)


async def season(i,key=None,offset=0):
    service = store(i)
    g,m = service.g,str(i.user.id)
    def read(c):
        rows = history(c,g)
        s = next((r for r in rows if r.key==key),rows[0])
        cfg = settings(c,g,s.revision)
        result = board(c,g,s,"xp_month",m,0,stamp())
        final = c.execute("SELECT units,days,prize_place FROM season_eligibility WHERE guild=? AND season=? AND member=?",
                          (g,s.key,m)).fetchone()
        if s.state=="final":
            units,days,place = final or (0,0,None)
            units = int(units)
        else:
            data = scores(c,g,s,stamp(),["xp_month","days"])
            units,days = score(c,g,m,s.key),data["days"][0].get(m,0)
            place = qualified(data,visibility(c,g),cfg).get(m)
        gifts = c.execute("""SELECT r.tier,r.threshold,r.label,d.stamp FROM season_rewards r
            LEFT JOIN season_deliveries d ON r.guild=d.guild AND r.season=d.season AND r.tier=d.tier AND d.member=?
            WHERE r.guild=? AND r.season=? ORDER BY r.rowid""",(m,g,s.key)).fetchall()
        return rows,s,cfg,result,units,days,place,gifts
    rows,s,cfg,rank,units,days,place,gifts = await service.read(read)
    view = Controls(i.user.id)
    periods(view,rows,s.key,season,offset)
    async def ranking(j):
        await j.response.defer()
        await Ranking(i.user.id,s.key,"xp_month").render(j)
    async def refresh(j):
        await j.response.defer()
        await season(j,s.key,offset)
    view.button("XP順位",ranking,primary=True)
    view.button("更新",refresh)
    view.button("公開・通知設定",preferences)
    lines = [f"<t:{s.start}:d> 〜 <t:{s.end-1}:d>（日本時間）"]
    if s.state=="open":
        lines.append(f"終了 <t:{s.end}:R>")
    elif s.state=="closing":
        lines.append(f"確定は <t:{s.deadline}:f> 以降")
    if s.enabled:
        lines.extend([f"**{xp_text(units)} XP**　有効 {days} 日　公開順位 {str(rank.mine)+'位' if rank.mine else '対象外'}",
                      f"入賞判定　{str(place)+'位' if place else '対象外'}",
                      f"確定時に統計公開・参加ON・有効{cfg['days']}日以上・{cfg['minimum']:,} XP以上",
                      "\n**順位報酬**"])
        for tier,n,name,received in gifts:
            if tier.startswith("p"):
                lines.append(("✓ " if received else "")+(f"{n}位　称号＋" if n<4 else "4〜10位　")+name)
        lines.extend(["\n**到達報酬**　非公開でも対象",gauge(units,cfg["goals"][-1]*60)])
        for tier,n,name,received in gifts:
            if tier.startswith("a"):
                status = "配布済" if received else "到達" if units>=n*60 else "未達"
                lines.append(f"{status}　{n:,} XP　{name}")
    closing = [r.key for r in rows if r.state=="closing"]
    if closing:
        lines.append("\n集計中　"+" / ".join(closing[:10]))
    await i.edit_original_response(embed=embed(i,s,label(s),lines),view=view,attachments=[])


async def preferences(i):
    await i.response.defer()
    uid = i.user.id
    p = await store(i).prefs(uid)
    view = Controls(uid)
    def switch(key):
        async def press(j):
            await store(j).prefs(uid,**{key:not p[key]})
            j.client.get_cog("Profiles").renderer.invalidate(uid)
            await preferences(j)
            if key=="participating":
                j.client.dispatch("rank_visibility_changed",j)
        return press
    for key,name in (("participating","公開参加"),("start_notice","開始DM"),("end_notice","終了DM"),("reward_notice","報酬DM")):
        view.button(name+(" ON" if p[key] else " OFF"),switch(key))
    text = ("統計公開と公開参加ONの両方が必要です。通貨は通貨公開も必要です。\n"
            "入賞条件は「シーズン」に表示され、順位確定時の設定で判定します。非公開でも到達報酬は受け取れます。\n"
            "参加OFFで過去の表示も隠れます。確定順位・配布済み報酬は維持されます。")
    await i.edit_original_response(embed=card(i.client,"ランキング参加・シーズン通知",text),view=view)
