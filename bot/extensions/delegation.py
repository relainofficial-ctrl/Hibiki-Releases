import asyncio
import discord

from bot.access import authorize, private
from bot.permissions import SLOTS, categories, change, grants, policy, valid_role
from bot.shop.views import Controls
from .core import card
from .navigation import ADMIN


def labels(scopes):
    return "・".join(name for k,name in ADMIN.items() if k in scopes) or "なし"


async def display(i, key, slot="admin", note=""):
    if not await authorize(i,admin=key):
        return
    await i.response.defer()
    uid = i.user.id
    view = Controls(uid,admin=key)
    if key=="backup":
        from bot.operations import location, read, stamp
        loc=location()
        state=read(loc.status,{}) if loc else {}
        body=state.get("backup_error") or "最終保全　"+stamp(state.get("backup"))
        if not loc:
            body="Linux運用サービス未設定"
    elif key=="members":
        picker=discord.ui.UserSelect(placeholder="メンバーの権限を確認",row=0)
        async def inspect(j):
            member=picker.values[0]
            if not isinstance(member,discord.Member):
                return await private(j,"サーバーメンバーを選択してください。")
            allowed=await grants(j,member)
            await private(j,f"{member.mention}　管理項目\n{labels(allowed)}")
        picker.callback=inspect
        view.add_item(picker)
        body="メンバーの管理権限を確認できます。"
    else:
        rid,scopes,rev=(await policy(i)).get(slot,(0,categories() if slot=="admin" else {"moderation"},0))
        assigned=f"<@&{rid}>" if rid and valid_role(i.guild,rid) else ("削除済み" if rid else "未指定")
        body=f"{note}\n**{SLOTS[slot]}**　{assigned}\n{labels(scopes)}\n変更できるのはサーバーオーナーのみです。"
        for name,title in SLOTS.items():
            async def switch(j,k=name):
                await display(j,key,k)
            view.button(title,switch,0,primary=name==slot)
        role=discord.ui.RoleSelect(placeholder="割り当てるロール",row=1)
        menu=discord.ui.Select(placeholder="操作できるカテゴリ",row=2,min_values=0,
            max_values=len(categories()),options=[discord.SelectOption(label=v,value=k,default=k in scopes)
                                                  for k,v in ADMIN.items() if k!="access"])
        async def confirm(j,target,rights):
            panel=Controls(uid,admin="access")
            panel.nested=True
            async def commit(k):
                if not await authorize(k,admin="access",owner=uid):
                    return
                try:
                    await change(k,slot,target,rights,rev)
                except ValueError as exc:
                    return await private(k,str(exc))
                await display(k,key,slot,"保存しました")
            async def cancel(k):
                await display(k,key,slot)
            panel.button("キャンセル",cancel,0)
            panel.button("変更を確定",commit,0,primary=True)
            dest=f"<@&{target}>" if target else "未指定"
            await j.response.edit_message(view=panel,embed=card(j.client,SLOTS[slot],
                f"{assigned} → {dest}\n変更前　{labels(scopes)}\n変更後　{labels(rights)}"))
        async def assign(j):
            await confirm(j,role.values[0].id,scopes)
        async def update(j):
            await confirm(j,rid,set(menu.values))
        async def clear(j):
            await confirm(j,0,scopes)
        async def history(j):
            def recent(c):
                return list(c.execute("SELECT stamp,actor,slot,revision FROM hibiki_role_history WHERE guild=? ORDER BY rowid DESC LIMIT 10",(str(j.guild_id),)))
            rows=await asyncio.to_thread(j.client.db._transaction,recent)
            await private(j,"\n".join(f"<t:{ts}:f>　<@{actor}>　{SLOTS[k]} #{r}" for ts,actor,k,r in rows) or "変更履歴なし")
        role.callback=assign
        menu.callback=update
        view.add_item(role)
        view.add_item(menu)
        view.button("割当解除",clear,3,disabled=not rid)
        view.button("変更履歴",history,3)
    await i.edit_original_response(embed=card(i.client,ADMIN[key],body),view=view,attachments=[])
