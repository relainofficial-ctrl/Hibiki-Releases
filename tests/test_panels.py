from types import SimpleNamespace as GuildStub
import asyncio
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, Mock
import tempfile
import shutil

import discord

from bot.client import Bot
from bot.config import Config
from bot.db import MIGRATIONS
from bot.panels import PUBLIC,Spec, KINDS, Panels, editor, confirm, render, Design


class Permanent(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        # LIFO: close the bot, drain SQLite workers, then remove the database.
        # Cancelling a to_thread awaiter does not stop an active worker on Windows.
        self.addAsyncCleanup(asyncio.get_running_loop().shutdown_default_executor)
        path=Path(tmp.name)
        self.bot=await self.enterAsyncContext(Bot(Config("dummy",12,"Test",path,path)))
        await self.bot.load_modules()
        self.app=self.bot.get_cog("Panels")
        self.bot._connection.user=NS(id=888)
        self.ch=Mock(spec=discord.TextChannel)
        self.ch.guild=NS(id=12,me=self.bot.user)
        self.ch.permissions_for.return_value=discord.Permissions.all()
        self.bot.get_channel=lambda key:self.ch if key in (14,15) else None
        self.msg=NS(id=50,author=self.bot.user,attachments=[True],pinned=False,
                    edit=AsyncMock(),delete=AsyncMock(),pin=AsyncMock(),unpin=AsyncMock())
        self.msg.edit.return_value=self.msg
        self.ch.send=AsyncMock(return_value=self.msg)
        self.ch.fetch_message=AsyncMock(return_value=self.msg)
        self.p=replace(Spec.new("all"),channel=14)
        self.i=NS(client=self.bot,guild_id=12,channel_id=14,message=self.msg,
            user=NS(id=44,display_name="試験"),permissions=discord.Permissions.all(),
            response=AsyncMock(),edit_original_response=AsyncMock())
        self.i.guild=GuildStub(id=12,owner_id=self.i.user.id,get_member=lambda _:None)
        self.i.response.is_done=lambda:False

    async def test_upgrade(self):
        root=self.bot.db.path.parent
        old=root/"old"
        old.mkdir()
        for path in sorted(MIGRATIONS.glob("*.sql"))[:10]:
            shutil.copy(path,old)
        db=type(self.bot.db)(root/"upgrade.db")
        await db.initialize(12,old)
        await db.compact(12,54,True)
        await db.initialize(12)
        await db.initialize(12)
        self.assertTrue(await db.compact(12,54))

    async def test_layout(self):
        for kind in KINDS:
            p=Spec.new(kind)
            e,v,h=await render(self.bot,p)
            self.assertTrue(v.is_persistent())
            self.assertLessEqual(len(v.to_components()),5)
            self.assertTrue(all(len(b.custom_id)<=100 for b in v.children))
            self.assertEqual(len(v.children),len(p.features))
            await editor(self.i,p)
            self.assertLessEqual(len(self.i.edit_original_response.await_args.kwargs["view"].to_components()),5)
            self.assertEqual(len(Design(p,44).children),5)
            await confirm(self.i,p)
            self.assertIn("panel.png",self.i.edit_original_response.await_args.kwargs["attachments"][0].filename)

    async def test_all_personal_screens(self):
        for kind in ("all","admin"):
            p=await self.app.apply(replace(Spec.new(kind),channel=14,**({"features":PUBLIC} if kind=="all" else {})))
            for button in self.app.views[p.id].children:
                with self.subTest(name=button.label):
                    self.i.response.reset_mock()
                    self.i.edit_original_response.reset_mock()
                    await button.callback(self.i)
                    self.i.response.defer.assert_awaited_once_with(thinking=True,ephemeral=True)
                    self.i.response.edit_message.assert_not_awaited()
                    output=self.i.edit_original_response.await_args.kwargs
                    view=output["view"]
                    self.assertEqual(view.owner,44)
                    self.assertLessEqual(len(view.to_components()),5)
            await self.app.apply(p,delete=True)

    async def test_edit_delete(self):
        p=await self.app.apply(self.p)
        q=await self.app.apply(replace(p,title="新規",pinned=True))
        self.msg.edit.assert_awaited_once()
        self.msg.pin.assert_awaited_once()
        self.ch.send.assert_awaited_once()
        await self.app.apply(q,delete=True)
        self.msg.delete.assert_awaited_once()
        self.assertFalse(await self.app.records.rows())

    async def test_concurrent(self):
        results=await asyncio.gather(*(self.app.apply(self.p) for _ in range(2)),return_exceptions=True)
        self.assertEqual(sum(isinstance(v,ValueError) for v in results),1)
        self.ch.send.assert_awaited_once()

    async def test_multiple(self):
        first=await self.app.apply(self.p)
        self.ch.send.return_value=NS(id=51,pinned=False)
        second=await self.app.apply(replace(Spec.new("wallet"),channel=15))
        self.assertEqual(len(await self.app.records.rows()),2)
        self.assertNotEqual(first.message,second.message)

    async def test_restart(self):
        p=await self.app.apply(self.p)
        self.msg.attachments=[]
        self.msg.embeds=[discord.Embed().set_image(url="https://cdn.discordapp.com/attachments/1/2/panel.png")]
        ids=[x.custom_id for x in self.app.views[p.id].children]
        self.app.cog_unload()
        app=Panels(self.bot)
        await app.cog_load()
        self.addCleanup(app.cog_unload)
        self.assertEqual(ids,[x.custom_id for x in app.views[p.id].children])
        await app.apply(p,automatic=True,audit=True)
        self.ch.send.assert_awaited_once()
        self.msg.edit.assert_not_awaited()
        await app.views[p.id].children[p.features.index("settings")].callback(self.i)
        self.i.response.defer.assert_awaited_once_with(thinking=True,ephemeral=True)
        self.i.response.edit_message.assert_not_awaited()
        view=self.i.edit_original_response.await_args.kwargs["view"]
        self.i.user.id=45
        self.assertFalse(await view.interaction_check(self.i))

    async def test_admin(self):
        p=await self.app.apply(replace(Spec.new("admin"),channel=14))
        button=self.app.views[p.id].children[0]
        self.i.guild.owner_id = 99999
        await button.callback(self.i)
        self.i.response.send_message.assert_awaited_once()
        self.i.edit_original_response.assert_not_awaited()
        with self.assertRaises(ValueError):
            replace(self.p,features=("admin",)).validate()

    async def test_public_rank(self):
        p=replace(Spec.new("rank"),channel=14,metric="xp",public=True)
        await self.app.records.tx(lambda c:c.execute("INSERT INTO xp_scores VALUES('12','44','','600')"))
        await self.bot.db.compact(12,44)
        e,_,_=await render(self.bot,p)
        self.assertNotIn("<@44>",e.description)
        p=await self.app.apply(p)
        await self.bot.get_cog("ActivityStats").ledger.visibility(44,True)
        await self.app.on_rank_visibility_changed()
        self.assertIn("<@44>",self.msg.edit.await_args.kwargs["embed"].description)
        await self.app.on_rank_visibility_changed()
        self.msg.edit.assert_awaited_once()
        await self.bot.get_cog("ActivityStats").ledger.visibility(44,False)
        await self.app.on_rank_visibility_changed()
        self.assertNotIn("<@44>",self.msg.edit.await_args.kwargs["embed"].description)

    async def test_deleted_repair(self):
        p=await self.app.apply(self.p)
        await self.app.missing(14,{50})
        self.ch.fetch_message.side_effect=discord.NotFound(NS(status=404,reason="deleted"),"gone")
        with self.assertRaises(ValueError):
            await self.app.apply(p,automatic=True,audit=True)
        self.ch.send.assert_awaited_once()
        await self.app.apply(p)
        self.assertEqual(self.ch.send.await_count,2)

    async def test_no_permission(self):
        self.ch.permissions_for.return_value=discord.Permissions.none()
        with self.assertRaises(ValueError):
            await self.app.apply(self.p)
        self.ch.send.assert_not_awaited()

    async def test_disabled(self):
        await self.app.records.tx(lambda c:c.execute("INSERT OR REPLACE INTO coin_config(guild,enabled) VALUES('12',0)"))
        _,v,_=await render(self.bot,replace(self.p,features=PUBLIC))
        self.assertNotIn("ウォレット",[b.label for b in v.children])

    async def test_move(self):
        p=await self.app.apply(self.p)
        await self.app.apply(replace(p,channel=15))
        self.msg.delete.assert_awaited_once()
        self.assertEqual(self.ch.send.await_count,2)

    async def test_back_to_panel(self):
        p=await self.app.apply(replace(Spec.new("wallet"),channel=14))
        await self.app.views[p.id].children[0].callback(self.i)
        view=self.i.edit_original_response.await_args.kwargs["view"]
        await next(b for b in view.children if getattr(b,"label","")=="戻る").callback(self.i)
        self.assertEqual([b.label for b in self.i.edit_original_response.await_args.kwargs["view"].children],["ウォレット"])

    async def test_channel_deleted(self):
        p=await self.app.apply(self.p)
        await self.app.on_guild_channel_delete(NS(id=14,guild=NS(id=12)))
        self.assertEqual((await self.app.records.rows())[p.id].state,"チャンネルなし")
        self.ch.send.assert_awaited_once()

    async def test_season_and_interval(self):
        p=replace(Spec.new("season"),channel=14,public=True)
        self.assertEqual(p.minutes,15)
        self.assertIn("終了", (await render(self.bot,p))[0].description)
        with self.assertRaises(ValueError):
            replace(p,minutes=0).validate()

    async def test_ambiguous_send(self):
        self.ch.send.side_effect=TimeoutError()
        with self.assertRaises(ValueError):
            await self.app.apply(self.p)
        p=(await self.app.records.rows())[self.p.id]
        with self.assertRaises(ValueError):
            await self.app.apply(p)
        self.ch.send.assert_awaited_once()

    async def test_main_migration(self):
        from bot.panels import MAIN,legacy_default
        old=replace(self.p,features=PUBLIC[1:],color=0x7288EF,revision=1,message=50)
        self.assertTrue(legacy_default(old))
        for data in (dict(title="独自"),dict(features=old.features[::-1]),dict(revision=2),dict(color=123)):
            self.assertFalse(legacy_default(replace(old,**data)))
        custom=replace(old,id="custom",message=51,title="独自")
        await self.app.records.put(old)
        await self.app.records.put(custom)
        app=Panels(self.bot)
        await app.cog_load()
        self.addCleanup(app.cog_unload)
        rows=await app.records.rows()
        self.assertEqual(rows[custom.id],custom)
        self.assertEqual((rows[old.id].message,rows[old.id].features),(50,MAIN))
        await app.apply(rows[old.id],automatic=True,audit=True)
        self.ch.send.assert_not_awaited()
        self.msg.edit.assert_awaited_once()

    async def screen(self,name):
        from bot.panels import open_private
        await open_private(self.i,name)
        return self.i.edit_original_response.await_args.kwargs

    async def test_six_entries_and_settings_shortcuts(self):
        from bot.panels import MAIN
        self.assertEqual(MAIN,("mypage","mission","shop","collection","rank","settings"))
        p=await self.app.apply(self.p)
        for key,b in zip(MAIN,self.app.views[p.id].children,strict=True):
            with self.subTest(key=key):
                self.i.response.reset_mock()
                await b.callback(self.i)
                self.i.response.defer.assert_awaited_once_with(ephemeral=True,thinking=True)
                view=self.i.edit_original_response.await_args.kwargs["view"]
                self.assertEqual(view.owner,44)
                self.assertLessEqual(len(view.to_components()),5)
        for title in ("全機能","利用案内","接続診断"):
            await next(b for b in view.children if getattr(b,"label",None)==title).callback(self.i)
            child=self.i.edit_original_response.await_args.kwargs["view"]
            self.assertLessEqual(len(child.to_components()),5)
            self.assertEqual(child.owner,44)
        self.msg.edit.assert_not_awaited()

    async def test_filter_navigation(self):
        for key in ("collection","inventory","shop"):
            view=(await self.screen(key))["view"]
            async def click(panel,name):
                self.assertTrue(await panel.interaction_check(self.i))
                await next(b for b in panel.children if getattr(b,"label",None)==name).callback(self.i)
                result=self.i.edit_original_response.await_args.kwargs["view"]
                rows=result.to_components()
                self.assertLessEqual(len(rows),5)
                self.assertEqual([c["label"] for c in rows[-1]["components"]][-3:],["ホーム","戻る","更新"])
                return result
            panel=await click(view,"絞り込み")
            for row,value in [(0,"frame"),(1,"0")]:
                menu=next(b for b in panel.children if b.row==row)
                menu._values=[value]
                await menu.callback(self.i)
                panel=self.i.edit_original_response.await_args.kwargs["view"]
                panel.to_components()
            result=await click(panel,"戻る")
            self.assertEqual((result.category,result.rarity),("frame","0"))
            result=await click(await click(result,"絞り込み"),"条件を解除")
            self.assertEqual((result.category,result.rarity,result.season),("*","*","*"))

    async def test_admin_panel_route_coverage(self):
        from bot.extensions.navigation import ADMIN
        cmd=self.bot.tree.get_command("admin",guild=self.bot.target)
        self.assertIsNone(cmd.to_dict(self.bot.tree).get("default_member_permissions"))
        self.assertTrue(cmd.guild_only)
        p=await self.app.apply(replace(Spec.new("admin"),channel=14))
        self.assertEqual(p.features,("admin",))
        await self.app.views[p.id].children[0].callback(self.i)
        view=self.i.edit_original_response.await_args.kwargs["view"]
        menu=next(x for x in view.children if isinstance(x,discord.ui.Select))
        reached=set()
        for opt in menu.options:
            menu._values=[opt.value]
            await menu.callback(self.i)
            screen=self.i.edit_original_response.await_args.kwargs["view"]
            self.assertLessEqual(len(screen.to_components()),5)
            reached.update(b.label for b in screen.children if isinstance(b,discord.ui.Button))
        self.assertEqual(reached, (set(ADMIN.values())-{"システム"}) | {"詳細診断","更新"})
        self.msg.edit.assert_not_awaited()

    async def test_all_21_from_standard_panels(self):
        p=await self.app.apply(self.p)
        await self.app.views[p.id].children[-1].callback(self.i)
        settings=self.i.edit_original_response.await_args.kwargs["view"]
        await next(b for b in settings.children if getattr(b,"label",None)=="全機能").callback(self.i)
        view=self.i.edit_original_response.await_args.kwargs["view"]
        menu=view.children[0]
        from bot.panels import MAIN, NAMES
        names={"admin","analytics","status","help","menu"}
        self.assertFalse(set(MAIN) & {o.value for o in menu.options})
        for name in MAIN:
            await next(b for b in view.children if getattr(b,"label",None)==NAMES[name]).callback(self.i)
            self.assertEqual(self.i.edit_original_response.await_args.kwargs["view"].owner,44)
            if name!="mypage":
                names.add(name)
        for opt in menu.options:
            menu._values=[opt.value]
            self.i.edit_original_response.reset_mock()
            await menu.callback(self.i)
            panel=self.i.edit_original_response.await_args.kwargs["view"]
            self.assertEqual(panel.owner,44)
            self.assertLessEqual(len(panel.to_components()),5)
            names.add(opt.value)
        self.assertEqual(names,set(self.bot.actions))
        self.assertEqual(len(names),21)

    async def test_home_routes(self):
        from bot.panels import MAIN,NAMES
        p=await self.app.apply(self.p)
        self.assertEqual([b.label for b in self.app.views[p.id].children],[NAMES[k] for k in MAIN])
        await self.app.views[p.id].children[0].callback(self.i)
        first=self.i.edit_original_response.await_args.kwargs
        self.assertIn("有効投稿",first["embed"].description)
        self.assertEqual(first["attachments"][0].filename,"mypage.png")
        for button in first["view"].children:
            with self.subTest(label=button.label):
                self.i.response.reset_mock()
                await button.callback(self.i)
                self.i.response.defer.assert_awaited_once_with()
                self.msg.edit.assert_not_awaited()
                out=self.i.edit_original_response.await_args.kwargs
                self.assertLessEqual(len(out["view"].to_components()),5)

    async def test_daily_in_missions(self):
        page=(await self.screen("mission"))["view"]
        self.assertIsNotNone(page.today)
        await page.all_rewards.callback(self.i)
        after=await self.bot.get_cog("Currency").bank.balance(44)
        self.assertGreaterEqual(after,100)
        await page.all_rewards.callback(self.i)
        self.assertEqual(after,await self.bot.get_cog("Currency").bank.balance(44))
        self.assertIsNone(page.today)
        self.assertIn("受取済み",self.i.edit_original_response.await_args.kwargs["embed"].description)

    async def test_shop_links(self):
        out=await self.screen("shop")
        self.assertTrue(out["attachments"])
        for label,mode in (("所持品","inventory"),("図鑑","collection")):
            await next(b for b in out["view"].children if getattr(b,"label","")==label).callback(self.i)
            self.assertEqual(self.i.edit_original_response.await_args.kwargs["view"].mode,mode)

    async def test_season_link(self):
        out=await self.screen("rank")
        await out["view"].rewards.callback(self.i)
        self.assertIn("順位報酬",self.i.edit_original_response.await_args.kwargs["embed"].description)

    async def test_hidden_not_in_podium(self):
        await self.app.records.tx(lambda c:c.execute("INSERT INTO xp_scores VALUES('12','44','','600')"))
        await self.bot.db.compact(12,44)
        out=await self.screen("rank")
        self.assertFalse(out["attachments"])
        await self.bot.get_cog("ActivityStats").ledger.visibility(44,True)
        out=await self.screen("rank")
        self.assertTrue(out["attachments"])
        self.assertIn("自分の順位　1位",out["embed"].description)

    async def test_guild_selectors(self):
        from bot.activity.panel import Edit
        from bot.moderation.panel import Editor
        for dialog in (Edit(44,self.bot.get_cog("ActivityStats").ledger,"exclude"),
                       Editor(44,self.bot.get_cog("Moderation"),"exclude")):
            self.assertEqual({x["component"]["type"] for x in dialog.to_dict()["components"]},{6,8})
            self.i.guild.owner_id = 99999
            self.assertFalse(await dialog.interaction_check(self.i))

    async def test_image_fallback(self):
        from unittest.mock import patch
        with patch("bot.studio.products",side_effect=OSError):
            out=await self.screen("shop")
        self.assertFalse(out["attachments"])
        self.assertIn("所持金",out["embed"].description)

    async def test_two_members(self):
        p=await self.app.apply(self.p)
        button=self.app.views[p.id].children[0]
        await button.callback(self.i)
        one=self.i.edit_original_response.await_args.kwargs["view"]
        self.i.user=NS(id=55,display_name="二人目")
        await button.callback(self.i)
        two=self.i.edit_original_response.await_args.kwargs["view"]
        self.assertFalse(await one.interaction_check(self.i))
        self.assertTrue(await two.interaction_check(self.i))
        self.assertIsNot(one,two)


    async def test_privacy_warning_and_repair(self):
        p=await self.app.apply(replace(Spec.new("rank"),channel=14,public=True,metric="xp"))
        self.ch.permissions_for.return_value=discord.Permissions.none()
        await self.app.on_rank_visibility_changed(self.i)
        self.i.response.send_message.assert_awaited_once()
        self.assertIn("古い公開順位",self.i.response.send_message.await_args.args[0])
        self.assertEqual(len(await self.app.risks()),1)
        self.ch.permissions_for.return_value=discord.Permissions.all()
        await self.app.apply(p,automatic=True,audit=True)
        self.assertEqual(await self.app.risks(),[])
        self.msg.edit.assert_awaited_once()
        self.ch.send.assert_awaited_once()

    async def test_update_never_reposts(self):
        p=await self.app.apply(self.p)
        with self.assertRaises(ValueError):
            await self.app.apply(replace(p,channel=15),edit_only=True)
        self.ch.fetch_message.side_effect=discord.NotFound(NS(status=404,reason="deleted"),"gone")
        with self.assertRaises(ValueError):
            await self.app.apply(p,edit_only=True)
        self.ch.send.assert_awaited_once()

    async def test_settings_six_categories(self):
        from bot.extensions.core import CATEGORIES
        view=(await self.screen("settings"))["view"]
        menu=view.children[0]
        self.assertEqual([o.label for o in menu.options],["公開範囲","通知","プロフィール","育成","シーズン","表示設定"])
        for key,title in CATEGORIES.items():
            menu._values=[key]
            await menu.callback(self.i)
            data=self.i.edit_original_response.await_args.kwargs
            self.assertEqual(data["embed"].fields[0].name,title)
            self.assertLessEqual(len(data["view"].to_components()),5)
        self.i.user.id=90
        self.assertFalse(await view.interaction_check(self.i))

    async def test_mission_fallback(self):
        from unittest.mock import patch
        with patch("bot.studio.progress",side_effect=OSError):
            screen=await self.screen("mission")
        self.assertFalse(screen["attachments"])
        self.assertIn("進行中",screen["embed"].description)
        self.assertIn("XP",screen["embed"].description)

    async def test_mypage_fallback(self):
        from unittest.mock import patch
        with patch.object(self.bot.get_cog("Profiles").renderer,"image",side_effect=ValueError):
            out=await self.screen("mypage")
        self.assertFalse(out["attachments"])
        self.assertIn("所持通貨",out["embed"].description)
        self.assertIn("有効投稿",out["embed"].description)

    async def test_ranking_ties(self):
        for m,v in [(44,900),(45,900),(46,600),(47,300),(48,6000)]:
            await self.app.records.tx(lambda c:c.execute("INSERT INTO xp_scores VALUES('12',?,'',?)",(str(m),str(v))))
            await self.bot.get_cog("ActivityStats").ledger.visibility(m,m!=48)
        result=await self.screen("rank")
        self.assertIn("自分の順位　1位",result["embed"].description)
        self.assertIn("4位",result["embed"].description)
        self.assertNotIn("<@45>",result["embed"].description)
        await result["view"].text_mode.callback(self.i)
        full=self.i.edit_original_response.await_args.kwargs["embed"].description
        self.assertIn("**1位**　<@45>",full)
        self.assertNotIn("<@48>",full)


    async def test_mobile_modes(self):
        screen=await self.screen("shop")
        view=screen["view"]
        menus=sorted((b for b in view.children if isinstance(b,discord.ui.Select)),key=lambda b:b.row)
        self.assertEqual(len(menus[1].options),3)
        picker=menus[2]
        self.assertEqual([o.value for o in picker.options],["detail","compact","text"])
        picker._values=["compact"]
        await picker.callback(self.i)
        compact=await self.screen("shop")
        menus=sorted((b for b in compact["view"].children if isinstance(b,discord.ui.Select)),key=lambda b:b.row)
        self.assertEqual(len(menus[1].options),6)
        menus[2]._values=["text"]
        await menus[2].callback(self.i)
        for key in ("shop","collection","inventory"):
            out=await self.screen(key)
            self.assertFalse(out["attachments"])
            self.assertLessEqual(len(out["view"].to_components()),5)
        store=self.bot.get_cog("Profiles").store
        self.assertEqual((await store.preferences(44))["list_mode"],"text")
        self.assertEqual((await store.preferences(55))["list_mode"],"detail")

    async def test_display_layout_setting(self):
        from bot.extensions.core import Settings
        panel=Settings(44,"display")
        panel.layout_choice._values=["compact"]
        await panel.layout_choice.callback(self.i)
        self.assertIn("コンパクト一覧",self.i.edit_original_response.await_args.kwargs["embed"].fields[0].value)
        self.assertLessEqual(len(panel.to_components()),5)

    async def test_main_caption(self):
        self.assertIsNone((await render(self.bot,self.p))[0].description)
        self.assertEqual((await render(self.bot,replace(self.p,description="個別案内")))[0].description,"個別案内")

    async def test_list_switch_inventory(self):
        from bot.shop.store import own,stamp
        store=self.bot.get_cog("Items").store
        items=(await store.data(44))[0]
        def setup(c):
            for x in list(items.values())[:4]:
                own(c,"12","44",x.code,stamp(),"regular")
        await self.app.records.tx(setup)
        out=await self.screen("inventory")
        menu=next(b for b in out["view"].children if b.row==3)
        self.assertEqual(sum(o.value.startswith("item:") for o in menu.options),3)
        menu._values=["mode:text"]
        await menu.callback(self.i)
        result=self.i.edit_original_response.await_args.kwargs
        self.assertFalse(result["attachments"])
        self.assertIn("所持",result["embed"].description)
