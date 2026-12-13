"""Discord can request a release by verified tag only."""
import asyncio
import os
import shutil
import time
from datetime import datetime,timedelta
from pathlib import Path
from types import SimpleNamespace

import discord

from ops.common import JST,check,read,save,lock,version
from ops.policy import preferences
from . import VERSION
from .permissions import can
from .access import private,authorize
from .extensions.core import card
from .shop.admin import modal
from .shop.model import require
from .shop.views import Controls


def location():
    path=os.environ.get("BOT_OPERATIONS")
    if not path:
        return None
    base=Path(path)
    return SimpleNamespace(state=base,settings=base/"inbox/settings.json",status=base/"control/status.json",
                           journal=base/"control/transaction.json",notified=base/"inbox/notified.json")


def commit(l,old,new):
    with lock(l.settings.with_suffix(".lock")):
        check(not l.journal.exists() and preferences(l)==old,"conflict")
        if new["approved"]:
            check(read(l.status,{}).get("latest")==new["approved"],"conflict")
        save(l.settings,dict(new,revision=old["revision"]+1))


def clock(n):
    return f"{n//60:02}:{n%60:02}"


def minutes(text):
    h,m=map(int,text.split(":"))
    require(0<=h<24 and 0<=m<60,"日本時間の時刻を指定してください。")
    return h*60+m


def backup_summary(online,now=None):
    loc=location()
    bot="接続中" if online else "接続待ち"
    if not loc:
        return f"Bot　{bot}\n運用サービス未設定\n最終成功・次回予定　不明"
    state=read(loc.status,{})
    last=state.get("backup")
    dt=datetime.now(JST) if now is None else now.astimezone(JST)
    due=dt.replace(hour=dt.hour//6*6,minute=0,second=0,microsecond=0)+timedelta(hours=6)
    result=("失敗" if state.get("backup_error") else "記録なし" if not last else
            "遅延・要確認" if dt.timestamp()-last>6*3600+600 else "成功")
    health="メンテナンス中" if loc.journal.exists() else state.get("health") or "未確認"
    return (f"**バックアップ　{result}**\n最終成功　{stamp(last)}\n"
            f"次回予定　{due:%m/%d %H:%M} JST（標準設定）\n"
            f"Bot　{bot}　・　ヘルスチェック　{health}")


def stamp(t):
    return f"<t:{int(t)}:f>" if t else "未記録"


def policy(cfg):
    when=cfg["when"]
    approved=cfg["approved"]
    return (f"{cfg['channel'].title()} ・ 自動適用 {'ON' if cfg['auto'] else 'OFF'} ・ "
            f"{clock(cfg['start'])}〜{clock(cfg['end'])} JST ・ 通知 {'ON' if cfg['notify'] else 'OFF'}\n"
            +("承認 "+approved+"　"+(stamp(when) if when else "次の確認時") if approved else "予約なし"))


async def notify_owner(guild):
    l=location()
    if not l or not guild.owner or not preferences(l)["notify"]:
        return
    status=read(l.status,{})
    tag=status.get("latest",VERSION)
    prior=read(l.notified,{})
    if version(tag)<=version(VERSION) or prior.get("tag")==tag or prior.get("retry",0)>time.time():
        return
    try:
        await guild.owner.send(f"Bot更新 {tag} を確認しました。/admin → 運用・更新 で確認できます。",
                               allowed_mentions=discord.AllowedMentions.none())
        save(l.notified,{"tag":tag})
    except discord.HTTPException:
        save(l.notified,{"retry":int(time.time())+3600})
        return


async def dashboard(i,note=""):
    if not await authorize(i,admin="operations"):
        return
    l=location()
    view=Controls(i.user.id,admin="operations")
    view.section="operations"
    if not l:
        return await i.edit_original_response(embed=card(i.client,"運用・更新",
            f"稼働中　{VERSION}\nLinux運用サービス未設定 ・ 更新と予約は利用できません。"),view=view)
    cfg=preferences(l)
    display=dict(cfg,approved="",when=0) if cfg["approved"] and version(cfg["approved"])<=version(VERSION) else cfg
    state=read(l.status,{})
    latest=state.get("latest","")
    usage=shutil.disk_usage(l.state)
    lines=[note,f"稼働中　**{VERSION}**　最新 {latest or '未確認'}",policy(display),
           "最終確認 "+stamp(state.get("checked")),state.get("notes","")[:650],
           "更新 "+("メンテナンス中" if l.journal.exists() else state.get("failure") or "待機中"),
           "ヘルスチェック "+state.get("health","未実施"),
           f"ストレージ {usage.used/2**30:.1f} / {usage.total/2**30:.1f} GiB",
           "**更新・障害履歴**"]
    lines.extend(f"<t:{t}:R> {kind} {detail}" for t,kind,detail in state.get("history",[])[:5] if kind!="backup")

    lines.extend(f"<t:{t}:R>　{reason}" for t,reason in read(l.state/"inbox/incidents.json",[])[:4])

    if not await can(i,"access"):
        return await i.edit_original_response(embed=card(i.client,"運用・更新 ｜ 閲覧のみ","\n".join(lines)),view=view)

    async def confirm(j,new):
        if not await authorize(j,owner=i.user.id,admin="access"):
            return
        panel=Controls(i.user.id,admin="access")
        panel.navigation=False
        async def accept(k):
            if not await authorize(k,owner=i.user.id,admin="access"):
                return
            await k.response.defer()
            try:
                await asyncio.to_thread(commit,l,cfg,new)
            except Exception:
                return await private(k,"保存できません。競合・運用状態を確認し再読み込みしてください。")
            await dashboard(k,"**設定を保存しました。**")
        async def cancel(k):
            await k.response.defer()
            await dashboard(k)
        panel.button("キャンセル",cancel)
        panel.button("確定",accept,primary=True)
        await j.edit_original_response(embed=card(j.client,"運用設定の確認",
            policy(cfg)+"\n↓\n"+policy(new)+"\n更新時は一時停止します。自動適用は実機検証後に有効化してください。"),view=panel)

    async def edit(j,channel,auto,start,end,notify):
        require(channel.lower() in ("stable","beta") and auto in ("0","1") and notify in ("0","1"),
                "チャンネル・有効値を確認してください。")
        require(auto=="0","検証版では自動適用を有効にできません。")
        require(minutes(start)!=minutes(end),"開始と終了を別の時刻にしてください。")
        await confirm(j,dict(cfg,auto=auto=="1",start=minutes(start),end=minutes(end),
                            channel=channel.lower(),notify=notify=="1",approved="",when=0))

    async def schedule(j,when):
        t=int(datetime.strptime(when,"%Y-%m-%d %H:%M").replace(tzinfo=JST).timestamp()) if when else 0
        require(not t or t>time.time(),"未来の時刻を指定してください。")
        await confirm(j,dict(cfg,approved=latest,when=t))

    async def clear(j):
        if not await authorize(j,owner=i.user.id,admin="access"):
            return
        await j.response.defer()
        await confirm(j,dict(cfg,approved="",when=0,auto=False))

    view.button("設定",modal("access",i.user.id,"更新設定（変更時は予約解除）",[
        ("Stable / Beta",cfg["channel"]),("自動適用 1 / 0",int(cfg["auto"])),
        ("開始 HH:MM",clock(cfg["start"])),("終了 HH:MM",clock(cfg["end"])),
        ("所有者DM通知 1 / 0",int(cfg["notify"]))],edit),0)
    if latest and version(latest)>version(VERSION):
        view.button("更新要求・予約",modal("access",i.user.id,"署名確認済みの版を承認",
            [("JST YYYY-MM-DD HH:MM（空欄は次回確認時）","")],schedule),0)
    view.button("自動適用・予約を停止",clear,0)
    await i.edit_original_response(embed=card(i.client,"運用・更新","\n".join(lines)),view=view)
