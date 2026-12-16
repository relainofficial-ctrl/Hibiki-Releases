import calendar
import time

import discord

from bot.access import Panel, private
from bot.activity.model import local
from bot.extensions.core import card
from bot.growth.model import gauge
from .model import GRACE, KINDS, NAMES, bounds
from .store import Paused, Award


def cog(i):
    return i.client.get_cog("Missions")


async def unit(i):
    return (await i.client.get_cog("Currency").bank.config()).unit


def reward(xp, coins, symbol):
    return f"{xp:,} XP ・ {coins:,} {symbol}"


class Daily(Panel):
    async def render(self, i):
        now = int(time.time())
        date = local(now).date()
        self.day = date.isoformat()
        cfg, days, streak, best, count = await cog(i).store.daily(self.owner, now)
        end = bounds("check", now)[1]
        self.receive.disabled = not cfg["enabled"] or date.day in days
        self.receive.label = "停止中" if not cfg["enabled"] else "受取済み" if date.day in days else "受け取る"
        rows = ["月 火 水 木 金 土 日"]
        for week in calendar.Calendar().monthdayscalendar(date.year, date.month):
            rows.append(" ".join("  " if not n else "✓ " if n in days else f"{n:2}" for n in week))
        text = reward(cfg["xp"], cfg["coins"], await unit(i))
        body = (f"**{text}**　・　{self.receive.label}\n連続 {streak}日　最長 {best}日　累計 {count}日\n"
                f"次回更新 <t:{end}:R>　<t:{end}:f>\n"
                f"\n{date:%Y年%m月}　✓ 受取済み\n```\n" + "\n".join(rows) + "\n```")
        await i.edit_original_response(embed=card(i.client, "デイリー報酬", body), view=self, attachments=[])

    @discord.ui.button(label="受け取る", style=discord.ButtonStyle.primary)
    async def receive(self, i, button):
        await i.response.defer()
        try:
            award, completed = await cog(i).store.checkin(self.owner, None, self.day)
        except Paused:
            return await private(i, "XPまたは通貨が停止中です。受取申請を保存し、再開後に再試行します。")
        await self.render(i)
        await cog(i).after(self.owner, award, completed)


class Missions(Panel):
    def __init__(self, owner):
        super().__init__(owner)
        self.kind = "day"
        self.plain=False
        self.page = None
        self.pid = None

    async def render(self, i, award=None):
        now = int(time.time())
        data = await cog(i).store.board(self.owner, self.kind, now, self.page)
        symbol = await unit(i)
        title = NAMES[self.kind] + "ミッション"
        self.pid = None
        self.today = None
        choices,lines,graph,details=[],[],[],[]
        xp=coins=0
        if self.kind=="day" and self.page is None:
            cfg,days,streak,_,_=await cog(i).store.daily(self.owner,now)
            date=local(now).date()
            if cfg["enabled"]:
                self.today=date.isoformat() if date.day not in days else None
                status="受取可能" if self.today else "受取済み"
                if self.today:
                    xp,coins=cfg["xp"],cfg["coins"]
                lines.append(f"デイリー {status} ・ 連続{streak}日")
        self.calendar.disabled=self.kind!="day" or self.page is not None
        self.older.disabled = self.newer.disabled = True
        self.past.label = "履歴" if self.page is None else "今期に戻る"
        for choice in self.period.options:
            choice.default=choice.value==self.kind
        if not data:
            lines.append("履歴なし" if self.page is not None else "現在は割当がありません。")
        else:
            self.pid,start,end,rows,more=data
            self.older.disabled=self.page is None or not more
            self.newer.disabled=not self.page
            expired=now>=end+GRACE
            if self.page is not None:
                lines.append(f"{local(start):%Y/%m/%d} 〜 {local(end-1):%m/%d}")
            rows=sorted(rows,key=lambda r:0 if r[3] and not r[4] else 2 if r[4] else 1)
            claimed_count=sum(1 for r in rows if r[4])
            if claimed_count:
                lines.append(f"受取済み {claimed_count} / {len(rows)}")
            for slot,goal,value,done,claimed in rows:
                status="受取済み" if claimed else "期限終了" if expired else "受取可能" if done else "進行中"
                name=goal.label()
                details.append(f"**{name}**　{value}/{goal.target}\n{status}　{reward(goal.xp,goal.coins,symbol)}")
                short=f"投稿・VCの選択課題（{goal.target}pt）" if goal.metric=="mixed" else name
                if not claimed:
                    graph.append((short,value,goal.target,status,reward(goal.xp,goal.coins,symbol)))
                if done and not claimed and not expired:
                    xp+=goal.xp
                    coins+=goal.coins
                    choices.append(discord.SelectOption(label=name[:100],value=str(slot)))
            if not expired:
                lines.append(f"受取期限 <t:{end+GRACE}:R>" if self.page is not None else f"更新 <t:{end}:R>")
        for b,visible in ((self.one,bool(choices)),(self.newer,self.page is not None),
                          (self.older,self.page is not None),(self.calendar,not self.calendar.disabled)):
            if visible and b not in self.children:
                self.add_item(b)
            elif not visible and b in self.children:
                self.remove_item(b)
        self.one.options=choices or [discord.SelectOption(label="個別受取なし",value="none")]
        self.one.disabled=not choices
        if not choices:
            self.remove_item(self.one)
        elif self.one not in self.children:
            self.add_item(self.one)
        self.all_rewards.disabled=not (choices or self.today)
        self.all_rewards.label=f"一括受取（{len(choices)+bool(self.today)}）"
        if choices or self.today:
            lines.insert(0,f"**受取可能　{reward(xp,coins,symbol)}**")
        if award:
            lines.insert(0,f"受取完了　{reward(award.xp,award.coins,symbol)}" if award.count else "受取可能な報酬はありません。")
        e=card(i.client,title,"\n".join(lines))
        self.switch_display.disabled=not graph
        if details:
            from bot.studio import illustrate,progress
            if any("選択課題" in row[0] for row in graph):
                e.set_footer(text="選択条件は「文字表示」へ")
            fallback=e.copy()
            fallback.remove_footer()
            fallback.description="\n".join(lines+details)
            if self.plain or not graph:
                await i.edit_original_response(content=None,embed=fallback,attachments=[],view=self)
            else:
                await illustrate(i,e,self,progress,graph,fallback=fallback)
        else:
            await i.edit_original_response(content=None,embed=e,view=self,attachments=[])

    @discord.ui.button(label="文字表示",row=3)
    async def switch_display(self,i,b):
        await i.response.defer()
        self.plain=not self.plain
        b.label="画像表示" if self.plain else "文字表示"
        await self.render(i)

    @discord.ui.button(label="カレンダー",row=3)
    async def calendar(self,i,b):
        await i.response.defer()
        view=Daily(self.owner)
        async def back(j):
            await j.response.defer()
            await self.render(j)
        button=discord.ui.Button(label="戻る")
        button.callback=back
        view.add_item(button)
        await view.render(i)

    @discord.ui.select(row=1,placeholder="期間を切替", options=[
        discord.SelectOption(label=NAMES[k], value=k) for k in KINDS])
    async def period(self, i, select):
        await i.response.defer()
        self.kind, self.page = select.values[0], None
        await self.render(i)

    async def collect(self, i, index=None):
        pid,day = self.pid,self.today
        await i.response.defer()
        daily, result, hits = Award(), Award(), []
        paused = False
        if index is None and day:
            try:
                daily,hits=await cog(i).store.checkin(self.owner,None,day)
            except Paused:
                paused = True
        # A paused daily claim must not skip recording the other requested slots.
        if pid:
            try:
                result=await cog(i).store.claim(self.owner,pid,slot=index)
            except Paused:
                paused = True
        if paused:
            await private(i, "停止中の報酬は申請済みです。再開後に再試行します。")
        if not paused or daily.count or result.count:
            await self.render(i,Award(result.xp+daily.xp,result.coins+daily.coins,result.count+daily.count))
        if daily.count or hits:
            await cog(i).after(self.owner,daily,hits)
        if result.count:
            await cog(i).after(self.owner,result,[])

    @discord.ui.select(row=2,placeholder="個別に受け取る")
    async def one(self, i, select):
        await self.collect(i, int(select.values[0]))

    @discord.ui.button(row=0,label="一括受取", style=discord.ButtonStyle.primary)
    async def all_rewards(self, i, button):
        await self.collect(i)

    @discord.ui.button(row=0,label="履歴")
    async def past(self, i, button):
        await i.response.defer()
        self.page = 0 if self.page is None else None
        await self.render(i)

    @discord.ui.button(label="新しい期間",row=3)
    async def newer(self, i, button):
        await i.response.defer()
        self.page = max(0, self.page-1)
        await self.render(i)

    @discord.ui.button(label="古い期間",row=3)
    async def older(self, i, button):
        await i.response.defer()
        self.page += 1
        await self.render(i)

    @discord.ui.button(row=4,label="更新")
    async def refresh(self, i, button):
        await i.response.defer()
        await cog(i).drain()
        await self.render(i)
