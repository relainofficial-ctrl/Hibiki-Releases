"""Persistent Discord entry points and owner-scoped navigation."""
import asyncio
from dataclasses import dataclass,replace
import hashlib
import json
import logging
import time
from uuid import uuid4

import discord
from discord.ext import commands,tasks
from bot.access import authorize,private,failure
from bot.extensions.navigation import available
from bot.images import png
from bot.seasons.model import METRICS
from bot.seasons.views import label
from bot.shop.views import Controls
from bot.studio import banner

NAMES=dict(mypage="マイページ",profile="プロフィール",level="レベル",prestige="転生",stats="活動統計",
           daily="デイリー",mission="ミッション",wallet="ウォレット",shop="ショップ",
           inventory="所持品",collection="コレクション",achievement="実績",title="称号",
           rank="ランキング",season="シーズン",settings="個人設定",menu="メニュー",
           admin="管理パネル",status="稼働状態",analytics="活動分析")
PUBLIC=tuple(NAMES)[:-3]
OLD_MAIN=("mypage","mission","shop","rank","settings")
MAIN=(*OLD_MAIN[:3],"collection",*OLD_MAIN[3:])
KINDS={
    "all":("全機能統合",MAIN),
    "growth":("プロフィール・育成",("profile","level","prestige","settings")),
    "activity":("活動統計",("stats",)),
    "missions":("デイリー・ミッション",("daily","mission")),
    "wallet":("ウォレット",("wallet",)),
    "shop":("ショップ",("shop",)),
    "items":("インベントリ・図鑑",("inventory","collection")),
    "awards":("実績・称号",("achievement","title")),
    "rank":("ランキング",("rank",)),
    "season":("シーズン",("season",)),
    "admin":("管理者専用",("admin","status","analytics")),
}


@dataclass(frozen=True)
class Spec:
    id:str
    kind:str
    features:tuple
    title:str
    channel:int=0
    message:int=0
    description:str="ボタンを選ぶと、あなた専用の画面が開きます。"
    color:int=0x789AB6
    pinned:bool=False
    public:bool=False
    metric:str="xp_month"
    minutes:int=15
    revision:int=0
    state:str="新規"
    digest:str=""
    checked:int=0

    @classmethod
    def new(cls,kind):
        title,keys=KINDS[kind]
        return cls(uuid4().hex,kind,("admin",) if kind=="admin" else keys,title)

    def validate(self):
        allowed=KINDS["admin"][1] if self.kind=="admin" else PUBLIC
        if (not self.features or len(set(self.features))!=len(self.features)
                or not set(self.features)<=set(allowed) or not self.title.strip()
                or len(self.title)>80 or len(self.description)>600
                or not 0<=self.color<=0xffffff or self.metric not in METRICS
                or not 1<=self.minutes<=1440 or self.kind not in KINDS
                or self.public and self.kind not in ("rank","season")):
            raise ValueError("表示項目・カラー・更新間隔を確認してください。")


def legacy_default(p):
    return (p.kind=="all" and ((p.revision==1 and p.features==PUBLIC[1:] and p.color==0x7288EF)
            or (p.revision in (1,2) and p.features==OLD_MAIN and p.color==0x789AB6))
            and p.title==KINDS["all"][0] and p.description==Spec.description
            and not p.pinned and not p.public
            and p.minutes==15 and p.metric=="xp_month")


class Records:
    def __init__(self,bot):
        self.db,self.guild=bot.db,str(bot.target.id)

    async def tx(self,fn):
        return await asyncio.to_thread(self.db._transaction,fn)

    async def rows(self):
        def read(c):
            rows=c.execute("""SELECT id,kind,features,design,channel,message,pinned,public,
                metric,minutes,revision,state,digest,checked FROM permanent_panels
                WHERE guild=? ORDER BY created,id""",(self.guild,))
            return {k:Spec(k,t,tuple(json.loads(f)),**json.loads(d),channel=int(ch),message=int(m or 0),
                           pinned=bool(pin),public=bool(pub),metric=metric,minutes=n,revision=r,
                           state=state,digest=h,checked=checked)
                    for k,t,f,d,ch,m,pin,pub,metric,n,r,state,h,checked in rows}
        return await self.db.read_snapshot(read)

    async def put(self,p):
        p.validate()
        design=json.dumps(dict(title=p.title,description=p.description,color=p.color))
        now=int(time.time())
        def write(c):
            c.execute("""INSERT INTO permanent_panels
                (id,guild,channel,message,kind,features,design,pinned,public,metric,minutes,
                 revision,state,digest,created,updated,checked) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(id) DO UPDATE SET channel=excluded.channel,message=excluded.message,
                features=excluded.features,design=excluded.design,pinned=excluded.pinned,
                public=excluded.public,metric=excluded.metric,minutes=excluded.minutes,
                revision=excluded.revision,state=excluded.state,digest=excluded.digest,
                updated=excluded.updated,checked=excluded.checked WHERE guild=excluded.guild""",
                (p.id,self.guild,str(p.channel),str(p.message) if p.message else None,p.kind,
                 json.dumps(p.features),design,p.pinned,p.public,p.metric,p.minutes,p.revision,
                 p.state,p.digest,now,now,p.checked))
        await self.tx(write)

    async def remove(self,p):
        await self.tx(lambda c:c.execute("DELETE FROM permanent_panels WHERE guild=? AND id=?",(self.guild,p.id)))


def header(p):
    return discord.File(png(banner(p.color)),filename="panel.png")


def user_navigation(view,key,origin,parent):
    if view.admin:
        return
    view.path=(key,origin,parent)
    async def navigate(j,target):
        if not await authorize(j,owner=view.owner):
            return
        if target=="home":
            return await shortcuts(j,None)
        if target=="back":
            if parent:
                return await open_private(j,parent,origin=origin)
            return await shortcuts(j,origin)
        await open_private(j,key,origin=origin,parent=parent)
    for text,target in (("ホーム","home"),("戻る","back"),("更新","refresh")):
        if any(getattr(b,"label",None)==text for b in view.children):
            continue
        async def run(j,k=target):
            await navigate(j,k)
        for row in (4,3,2,1,0):
            b=discord.ui.Button(label=text,row=row)
            b.callback=run
            try:
                view.add_item(b)
                break
            except ValueError:
                continue


class Personal:
    def __init__(self,i,key,origin=None,parent=None):
        self.interaction=i
        self.key,self.origin,self.parent=key,origin,parent
        self.response=self

    def __getattr__(self,key):
        return getattr(self.interaction,key)

    def is_done(self):
        return True

    async def defer(self,**kwargs):
        pass

    async def edit_original_response(self,**kwargs):
        if self.key not in ("admin","analytics"):
            view=kwargs.get("view") or Controls(self.user.id)
            user_navigation(view,self.key,self.origin,self.parent)
            kwargs["view"]=view
        kwargs.setdefault("attachments",[])
        kwargs.setdefault("content",None)
        return await self.interaction.edit_original_response(**kwargs)


async def shortcuts(i,origin):
    if not await authorize(i,admin="hub" if origin and origin.kind=="admin" else False):
        return
    await i.response.defer()
    p=(await i.client.get_cog("Panels").records.rows()).get(origin.id) if origin else Spec.new("all")
    if not p:
        return await i.edit_original_response(content="このパネルは削除されました。",embed=None,attachments=[],view=None)
    enabled=await available(i.client)
    view=Controls(i.user.id,admin="hub" if p.kind=="admin" else False)
    view.navigation=False
    view.path=None
    for key in p.features:
        if key in enabled:
            async def visit(j,k=key):
                await open_private(j,k,origin=origin)
            view.button(NAMES[key],visit,len(view.children)//(3 if p.features==MAIN else 4))
    await i.edit_original_response(content=p.title if origin else "ホーム",view=view,embed=None,attachments=[])


async def open_private(i,key,panel=None,origin=None,parent=None):
    if not await authorize(i,admin={"status":"system","analytics":"analytics","admin":"hub"}.get(key,False)):
        return
    if panel:
        await i.response.defer(ephemeral=True,thinking=True)
        current=(await i.client.get_cog("Panels").records.rows()).get(panel.id)
        if (not current or current.message!=i.message.id or current.channel!=i.channel_id
                or key not in current.features or current.kind!=panel.kind):
            return await i.edit_original_response(content="最新のパネルを開いてください。")
    else:
        if isinstance(i,discord.Interaction) and not (i.message and i.message.flags.ephemeral):
            return await private(i,"常設パネルから開き直してください。")
        await i.response.defer()
    cmd=(await available(i.client)).get("profile" if key=="edit" else key)
    if not cmd or not await cmd._check_can_run(i):
        return await i.edit_original_response(content="現在利用できません。",embed=None,attachments=[],view=None)
    wrapped=Personal(i,key,panel or origin,parent)
    if key=="ping":
        import math
        from bot.extensions.core import card
        ms=i.client.latency*1000
        value=f"{ms:.0f} ms" if math.isfinite(ms) else "計測中"
        return await wrapped.edit_original_response(embed=card(i.client,"接続診断",value))
    if key=="mypage":
        from bot.mypage import show
        await show(wrapped)
    elif key=="edit":
        from bot.profile.views import customize
        await customize(wrapped)
    else:
        await cmd.callback(cmd.binding,wrapped)
    logging.info("常設パネル処理終了 /%s",key)


class Entry(discord.ui.View):
    def __init__(self,p,keys):
        super().__init__(timeout=None)
        for n,key in enumerate(keys):
            b=discord.ui.Button(label=NAMES[key],custom_id=f"hub:1:{p.id}:{key}",row=n//(3 if p.features==MAIN else 4),
                style=discord.ButtonStyle.primary if n==0 else discord.ButtonStyle.secondary)
            async def click(i,k=key):
                await open_private(i,k,p)
            b.callback=click
            self.add_item(b)

    async def on_error(self,i,error,item):
        await failure(i,error)


async def render(bot,p):
    enabled=await available(bot)
    keys=[k for k in p.features if k in enabled]
    body=p.description
    if p.kind=="admin" and body==Spec.description:
        body=None
    if not keys:
        body=body or ""
        body+="\n現在利用できる機能はありません。"
    if p.public and p.kind in enabled:
        store=bot.get_cog("SeasonSystem").store
        if p.kind=="rank":
            _,result=await store.rank(0,p.metric)
            body+="\n\n**"+METRICS[p.metric]+"**\n"
            body+="\n".join(f"**{pos}位**　<@{uid}>　{score[:100]}" for uid,score,pos in result.rows) or "公開中の記録はありません。"
        elif p.kind=="season":
            s=(await store.seasons())[0]
            body+=f"\n\n**{label(s)}**\n<t:{s.start}:d> 〜 <t:{s.end}:d>　終了 <t:{s.end}:R>"
    embed=discord.Embed(title=p.title,description=body,colour=p.color)
    if p.kind=="all" and p.title==KINDS["all"][0]:
        embed.title=None
        if body==Spec.description:
            embed.description=None if p.features==MAIN else body
    embed.set_image(url="attachment://panel.png")
    digest=hashlib.sha256(repr((embed.to_dict(),keys)).encode()).hexdigest()
    return embed,Entry(p,keys),digest



class Panels(commands.Cog):
    def __init__(self,bot):
        self.bot=bot
        self.records=Records(bot)
        self.lock=asyncio.Lock()
        self.views={}
        self.messages={}
        self.audit=0

    def register(self,p,view):
        self.messages[p.id]=p.message
        old=self.views.pop(p.id,None)
        if old and old is not view:
            old.stop()
        if view.children:
            self.bot.add_view(view,message_id=p.message)
            self.views[p.id]=view

    async def cog_load(self):
        for p in (await self.records.rows()).values():
            if legacy_default(p):
                p=replace(p,features=MAIN,color=0x789AB6,revision=p.revision+1,digest="",checked=0)
                await self.records.put(p)
            if p.message:
                self.register(p,Entry(p,p.features))
        self.worker.start()

    def cog_unload(self):
        self.worker.cancel()
        for v in self.views.values():
            v.stop()

    def channel(self,p,write=True):
        ch=self.bot.get_channel(p.channel)
        if not ch or ch.guild.id!=self.bot.target.id or not isinstance(ch,discord.TextChannel):
            raise ValueError("チャンネルなし")
        perms=ch.permissions_for(ch.guild.me)
        if not perms.view_channel or not perms.read_message_history:
            raise ValueError("閲覧・履歴権限不足")
        if write and not (perms.send_messages and perms.embed_links and perms.attach_files):
            raise ValueError("送信・埋め込み・添付権限不足")
        if write and p.pinned and not perms.pin_messages:
            raise ValueError("固定権限不足")
        return ch

    async def fetch(self,p):
        msg=await self.channel(p,False).fetch_message(p.message)
        if msg.author.id!=self.bot.user.id:
            raise ValueError("投稿者不一致")
        return msg

    async def erase(self,p):
        if p.message and self.bot.get_channel(p.channel):
            try:
                await (await self.fetch(p)).delete()
            except discord.NotFound:
                pass
        self.messages.pop(p.id,None)
        if p.id in self.views:
            self.views.pop(p.id).stop()

    async def apply(self,p,*,delete=False,automatic=False,audit=False,edit_only=False):
        async with self.lock:
            old=(await self.records.rows()).get(p.id)
            if (old.revision if old else 0)!=p.revision:
                raise ValueError("変更済みです。一覧から開き直してください。")
            if edit_only and (not old or not old.message or old.channel!=p.channel or old.public or p.public
                              or old.pinned!=p.pinned or old.state!="稼働中"):
                raise ValueError("配置・修復の確認から操作してください。")
            if delete:
                if not old:
                    raise ValueError("削除済みです。")
                await self.erase(old)
                await self.records.remove(old)
                return
            p.validate()
            if old and automatic:
                p=old
            if automatic and (not old or not old.message):
                return
            if old and not old.message and old.state=="送信確認待ち":
                raise ValueError("投稿の有無を確認してから登録を削除してください。")
            try:
                ch=self.channel(p)
                embed,view,digest=await render(self.bot,p)
                moved=old and old.channel!=p.channel
                msg=None
                if old and old.message and not moved:
                    if automatic and not audit and digest==old.digest and old.state=="稼働中":
                        await self.records.put(replace(old,checked=int(time.time())))
                        return
                    try:
                        msg=await self.fetch(old)
                    except discord.NotFound:
                        if automatic or edit_only:
                            raise ValueError("投稿削除")
                if automatic and not msg:
                    return
                if moved:
                    await self.erase(old)
                p=replace(p,revision=p.revision+int(not automatic),checked=int(time.time()))
                if msg is None:
                    p=replace(p,state="送信確認待ち",message=0)
                    await self.records.put(p)
                    old=p
                    msg=await ch.send(embed=embed,view=view,file=await asyncio.to_thread(header,p),
                                      allowed_mentions=discord.AllowedMentions.none())
                    p=replace(p,message=msg.id,digest=digest,state="固定確認待ち")
                    await self.records.put(p)
                    old=p
                elif not automatic or digest!=old.digest or (p.public and old.state!="稼働中") or not (
                        msg.attachments or (msg.embeds and msg.embeds[0].image.url)):
                    msg=await msg.edit(embed=embed,view=view,attachments=[await asyncio.to_thread(header,p)],
                                       allowed_mentions=discord.AllowedMentions.none())
                p=replace(p,digest=digest,state="稼働中")
                self.register(p,view)
                await self.records.put(p)
                old=p
                if p.pinned!=msg.pinned:
                    await (msg.pin() if p.pinned else msg.unpin())
                return p
            except (ValueError,discord.HTTPException,OSError) as exc:
                reason=str(exc) if isinstance(exc,ValueError) else (
                    "権限不足" if isinstance(exc,discord.Forbidden) else "Discord通信エラー")
                if old:
                    if old.state=="送信確認待ち" and not isinstance(exc,discord.Forbidden):
                        reason=old.state
                    await self.records.put(replace(old,state=reason,checked=int(time.time())))
                raise ValueError(reason) from exc

    async def missing(self,channel,ids=None):
        async with self.lock:
            for p in (await self.records.rows()).values():
                if p.channel==channel and (ids is None or p.message in ids):
                    await self.records.put(replace(p,state="チャンネルなし" if ids is None else "投稿削除"))

    async def risks(self):
        return [p for p in (await self.records.rows()).values()
                if p.public and p.kind=="rank" and p.state not in ("稼働中","投稿削除")]

    @commands.Cog.listener()
    async def on_rank_visibility_changed(self,interaction=None):
        failed=False
        for p in (await self.records.rows()).values():
            if p.public and p.kind=="rank":
                try:
                    await self.apply(p,automatic=True)
                except ValueError:
                    failed=True
                except Exception as exc:
                    failed=True
                    logging.warning("公開順位の反映失敗 %s",type(exc).__name__)
                    async with self.lock:
                        current=(await self.records.rows()).get(p.id)
                        if current and current.public:
                            await self.records.put(replace(current,state="再照合待ち"))
        if failed and interaction is not None:
            await private(interaction,"公開設定は保存済みです。古い公開順位が残っている可能性があります。管理者に常設パネルの再照合を依頼してください。")

    @commands.Cog.listener()
    async def on_raw_message_delete(self,payload):
        if payload.guild_id==self.bot.target.id and payload.message_id in self.messages.values():
            await self.missing(payload.channel_id,{payload.message_id})

    @commands.Cog.listener()
    async def on_raw_bulk_message_delete(self,payload):
        if payload.guild_id==self.bot.target.id and payload.message_ids.intersection(self.messages.values()):
            await self.missing(payload.channel_id,payload.message_ids)

    @commands.Cog.listener()
    async def on_guild_channel_delete(self,ch):
        if ch.guild.id==self.bot.target.id:
            await self.missing(ch.id)

    @commands.Cog.listener()
    async def on_ready(self):
        # Do not leave obsolete button IDs displayed until the first polling interval.
        for p in (await self.records.rows()).values():
            if p.message and not p.digest:
                try:
                    await self.apply(p,automatic=True,audit=True)
                except ValueError as exc:
                    logging.warning("常設パネルの初回更新を保留 %s",type(exc).__name__)

    @tasks.loop(seconds=30)
    async def worker(self):
        if not self.bot.is_ready():
            return
        try:
            now=int(time.time())
            audit=now>=self.audit
            for p in (await self.records.rows()).values():
                if audit or now-p.checked>=(60*p.minutes if p.public and p.state=="稼働中" else 60):
                    try:
                        await self.apply(p,automatic=True,audit=audit)
                    except ValueError:
                        pass
                    await asyncio.sleep(.35)
            if audit:
                self.audit=now+1800
        except Exception as exc:
            logging.warning("常設パネルの確認失敗 %s",type(exc).__name__)


async def setup(bot):
    await bot.add_cog(Panels(bot))


class Manage(Controls):
    def __init__(self,owner):
        super().__init__(owner,admin="panels")
        self.navigation=False

    async def on_error(self,i,error,item):
        if isinstance(error,ValueError):
            return await private(i,str(error))
        await super().on_error(i,error,item)


async def dashboard(i,page=0):
    from bot.extensions.core import home,card
    if not await authorize(i,admin="panels"):
        return
    await i.response.defer()
    rows=await i.client.get_cog("Panels").records.rows()
    page=min(page,max(0,(len(rows)-1)//20))
    entries=list(rows.values())[page*20:page*20+20]
    v=Manage(i.user.id)
    async def create(j,key):
        await editor(j,Spec.new(key))
    async def choose(j,key):
        await editor(j,rows[key])
    async def create_admin(j):
        if await authorize(j,owner=i.user.id,admin="panels"):
            await editor(j,Spec.new("admin"))
    v.button("管理者専用パネルを作成",create_admin,2,primary=True)
    v.select("新規作成 ・ 種類を選択",{k:t for k,(t,_) in KINDS.items()},create,0)
    if entries:
        v.select("配置済み ・ 編集と修復",{p.id:p.title+" ｜ "+p.id[:8]+" "+p.state for p in entries},choose,1)
    async def prev(j):
        await dashboard(j,page-1)
    async def nxt(j):
        await dashboard(j,page+1)
    if len(rows)>20:
        v.button("前へ",prev,3,disabled=not page)
        v.button("次へ",nxt,3,disabled=(page+1)*20>=len(rows))
    v.button("ホーム",home)
    v.button("戻る",home)
    v.button("更新",dashboard)
    app=i.client.get_cog("Panels")
    risks=await app.risks()
    if risks:
        async def retry(j):
            if not await authorize(j,admin="panels",owner=i.user.id):
                return
            await j.response.defer()
            for p in await app.risks():
                try:
                    await app.apply(p,automatic=True,audit=True)
                except ValueError:
                    continue
            await private(j,"再照合を完了しました。更新で状態を確認できます。" if not await app.risks()
                          else "未反映の投稿があります。閲覧権限を制限し、送信・埋め込み・添付・履歴の権限を確認してください。")
        v.button("公開順位を再照合",retry,primary=True)
    body="\n".join(f"**{p.title}**　<#{p.channel}> ・ {p.state}" for p in entries)
    if risks:
        body=f"**警告 ・ 公開順位 {len(risks)}件**　古い情報が残る可能性があります。閲覧を制限し、権限と接続を回復後に再照合してください。\n"+body
    await i.edit_original_response(content=None,attachments=[],embed=card(i.client,"常設パネル管理",
        body or "種類を選んで新しいパネルを作成します。"),view=v)


class Design(discord.ui.Modal,title="パネル設定"):
    def __init__(self,p,owner):
        super().__init__(timeout=180)
        self.p,self.owner=p,owner
        self.name=discord.ui.TextInput(label="タイトル",max_length=80,default=p.title)
        self.body=discord.ui.TextInput(label="説明",style=discord.TextStyle.paragraph,max_length=600,
                                      required=False,default=p.description)
        self.color=discord.ui.TextInput(label="色 (#RRGGBB)",default=f"#{p.color:06X}",max_length=7)
        self.order=discord.ui.TextInput(label="ボタン順 ・ 現在の番号を並べ替え",max_length=70,
                                       default=" ".join(str(n+1) for n in range(len(p.features))))
        self.interval=discord.ui.TextInput(label="公開表示の更新間隔（1〜1440分）",default=str(p.minutes),max_length=4)
        for item in (self.name,self.body,self.color,self.order,self.interval):
            self.add_item(item)

    async def on_submit(self,i):
        if not await authorize(i,owner=self.owner,admin="panels"):
            return
        try:
            color=self.color.value.removeprefix("#")
            order=[int(n)-1 for n in self.order.value.replace(","," ").split()]
            if len(color)!=6 or sorted(order)!=list(range(len(self.p.features))):
                raise ValueError
            p=replace(self.p,title=self.name.value.strip(),description=self.body.value,color=int(color,16),
                      minutes=int(self.interval.value),features=tuple(self.p.features[n] for n in order))
            p.validate()
        except ValueError:
            return await private(i,"色・並び順・更新間隔を確認してください。")
        await editor(i,p)


async def editor(i,p):
    if not await authorize(i,admin="panels"):
        return
    await i.response.defer()
    v=Manage(i.user.id)
    ch=discord.ui.ChannelSelect(placeholder="配置先のテキストチャンネル",channel_types=[discord.ChannelType.text],row=0)
    async def destination(j):
        target=j.guild.get_channel(ch.values[0].id)
        if not isinstance(target,discord.TextChannel) or not target.permissions_for(j.user).view_channel:
            return await private(j,"閲覧できるテキストチャンネルを指定してください。")
        await editor(j,replace(p,channel=target.id))
    ch.callback=destination
    v.add_item(ch)
    keys=KINDS["admin"][1] if p.kind=="admin" else PUBLIC
    features=discord.ui.Select(placeholder="表示する機能",max_values=len(keys),row=1,options=[
        discord.SelectOption(label=NAMES[k],value=k,default=k in p.features) for k in keys])
    async def choose(j):
        order=tuple(k for k in dict.fromkeys((*p.features,*features.values)) if k in features.values)
        await editor(j,replace(p,features=order))
    features.callback=choose
    v.add_item(features)
    if p.kind=="rank":
        async def metric(j,key):
            await editor(j,replace(p,metric=key))
        v.select("公開ランキングの指標",METRICS,metric,2,p.metric)
    async def design(j):
        await j.response.send_modal(Design(p,j.user.id))
    async def pin(j):
        await editor(j,replace(p,pinned=not p.pinned))
    async def public(j):
        await editor(j,replace(p,public=not p.public))
    async def preview(j):
        await confirm(j,p)
    async def remove(j):
        await confirm(j,p,True)
    v.button("文面・色・順序・間隔",design,3)
    v.button("固定 "+("ON" if p.pinned else "OFF"),pin,3)
    if p.kind in ("rank","season"):
        v.button("公開表示 "+("ON" if p.public else "OFF"),public,3)
    from bot.extensions.core import home
    v.button("ホーム",home)
    v.button("戻る",dashboard)
    old=(await i.client.get_cog("Panels").records.rows()).get(p.id) if p.revision else None
    safe=old and old.message and old.state=="稼働中" and old.channel==p.channel and not (old.public or p.public) and old.pinned==p.pinned
    if safe:
        async def update(j):
            if not await authorize(j,admin="panels",owner=i.user.id):
                return
            await j.response.defer()
            try:
                await j.client.get_cog("Panels").apply(p,automatic=False,edit_only=True)
            except ValueError as exc:
                return await private(j,str(exc))
            done=Manage(j.user.id)
            done.button("戻る",dashboard)
            await j.edit_original_response(content="更新しました。",attachments=[],embed=None,view=done)
        v.button("変更を保存",update,primary=True)
    v.button("プレビュー" if safe else "配置・修復の確認",preview,primary=not safe,disabled=not p.channel)
    if p.revision:
        v.button("削除",remove)
    e=discord.Embed(title=p.title,description=p.description,colour=p.color)
    e.add_field(name="配置先",value=f"<#{p.channel}>" if p.channel else "未選択")
    e.add_field(name="状態",value=p.state)
    if p.public:
        e.add_field(name=f"公開 ・ {p.minutes}分ごと",value=METRICS[p.metric] if p.kind=="rank" else "シーズン")
    e.add_field(name="ボタン順",value="　".join(f"{n} {NAMES[k]}" for n,k in enumerate(p.features,1)),inline=False)
    await i.edit_original_response(content=None,embed=e,attachments=[],view=v)


async def confirm(i,p,delete=False):
    await i.response.defer()
    e,buttons,_=await render(i.client,p)
    v=Manage(i.user.id)
    async def back(j):
        await editor(j,p)
    async def commit(j):
        if not await authorize(j,owner=i.user.id,admin="panels"):
            return
        await j.response.defer()
        try:
            result=await j.client.get_cog("Panels").apply(p,delete=delete)
        except (ValueError,discord.HTTPException) as exc:
            return await private(j,str(exc) if isinstance(exc,ValueError) else "削除権限を確認してください。")
        done=Manage(j.user.id)
        done.button("一覧に戻る",dashboard)
        text=f"[パネルを見る](https://discord.com/channels/{j.guild_id}/{p.channel}/{result.message})" if result else "削除しました。"
        await j.edit_original_response(content=text,embed=None,attachments=[],view=done)
    v.button("戻る",back)
    v.button("削除を確定" if delete else "配置・更新を確定",commit,primary=True,disabled=not delete and not p.channel)
    notice="登録と投稿を削除します。" if delete else "プレビュー ・ 配置先を変更した場合、旧投稿を削除します。"
    if p.public:
        notice+=" 公開表示はチャンネルの閲覧者全員に見えます。"
    await i.edit_original_response(content=notice+"\n"+"　".join(b.label for b in buttons.children),
                                   embed=e,attachments=[await asyncio.to_thread(header,p)],view=v)

