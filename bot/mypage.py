from bot.access import edit_image
from bot.extensions.core import card
from bot.extensions.navigation import available
from bot.profile.present import snapshot
from bot.shop.views import Controls
from bot.growth.model import gauge
import discord
import io


async def show(i):
    from bot.panels import open_private,NAMES
    app=i.client.get_cog("Profiles")
    await app.refresh(i.user.id)
    m=str(i.user.id)
    def read(c):
        data=snapshot(c,app.store.g,m,True,False,i.user.display_name,"Hibiki")
        totals=c.execute("""SELECT coalesce(sum(eligible),0),coalesce(sum(seconds),0),
            count(DISTINCT CASE WHEN messages>0 OR seconds>0 THEN (hour_utc+32400)/86400 END)
            FROM activity_hours WHERE guild=? AND member=?""",(app.store.g,m)).fetchone()
        return data,totals
    data,(messages,seconds,_)=await app.store.read(read)
    enabled=await available(i.client)
    lines=[]
    activity=""
    if "level" in data:
        lines.append(f"**Lv.{data['level']}**　{gauge(round(data['ratio']*100),100)}　{data['remaining']}")
    lines.extend(f"{name}　**{value}**" for name,value in data["summary"])
    if "stats" in enabled:
        activity=f"有効投稿 **{messages:,}件**　VC **{seconds//3600:,}時間{seconds//60%60:02}分**"
        lines.append(activity)
    view=Controls(i.user.id)
    for n,key in enumerate(("level","prestige","stats","wallet","achievement","title","profile","edit")):
        if key!="edit" and key not in enabled:
            continue
        async def visit(j,k=key):
            await open_private(j,k,origin=i.origin,parent="mypage")
        view.button({"edit":"カード編集","profile":"カード"}.get(key,NAMES.get(key)),visit,n//3,primary=key=="profile")
    fallback=card(i.client,i.user.display_name,"\n".join(lines))
    extra=[f"{k}　**{v}**" for k,v in data["summary"] if k=="今季 / 累計順位"]
    e=card(i.client,None,"\n".join(filter(None,[activity,*extra])) or None)
    data["summary"].sort(key=lambda entry:entry[0]!="所持通貨")
    async def plain(j):
        if toggle.label=="画像表示":
            return await open_private(j,"mypage",origin=i.origin)
        await j.response.defer()
        toggle.label="画像表示"
        await j.edit_original_response(content=None,embed=fallback,attachments=[],view=view)
    view.button("文字表示",plain,2)
    toggle=view.children[-1]
    files=[]
    try:
        raw=await app.renderer.image(i.user.id,True,data,getattr(i.user,"display_avatar",None))
        files=[discord.File(io.BytesIO(raw),filename="mypage.png")]
        e.set_image(url="attachment://mypage.png")
    except Exception as exc:
        await app.store.error(exc)
    await edit_image(i,content=None,embed=e if files else fallback,attachments=files,view=view,fallback=fallback)
