import asyncio
from contextlib import closing
from dataclasses import replace
from pathlib import Path
import shutil
import sqlite3
import tempfile
from types import SimpleNamespace as NS
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock

import discord

from bot.db import Database, MIGRATIONS
from bot.extensions.core import AdminPanel
from bot.extensions.navigation import route
from bot.panels import MAIN, OLD_MAIN, Records, Spec, legacy_default
from bot.permissions import can, change, grants, policy
from bot.shop.admin import Form
from bot.shop.model import Item, ShopError
from bot.shop.store import Shop
from bot.shop.views import Controls


class Delegation(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name).resolve()
        (self.root/"control").mkdir()
        (self.root/"inbox").mkdir()
        self.db=Database(self.root/"mock.db")
        await self.db.initialize(12)
        self.roles={n:NS(id=n,managed=n==4) for n in (2,3,4,12)}
        self.member=NS(id=20,roles=[self.roles[2]])
        self.guild=NS(id=12,owner_id=10,get_role=self.roles.get,get_member=lambda _:self.member)
        self.bot=NS(db=self.db,target=NS(id=12),config=NS(guild_id=12))
        self.owner=self.interaction(NS(id=10))
        self.i=self.interaction(NS(id=20,roles=[self.roles[2]]))

    def interaction(self,user):
        i=NS(client=self.bot,user=user,guild=self.guild,guild_id=12,response=AsyncMock(),
             permissions=discord.Permissions.all(),edit_original_response=AsyncMock())
        i.response.is_done=lambda:False
        return i

    async def test_no_implicit_or_self_promotion(self):
        self.assertFalse(await can(self.i,"hub"))
        await change(self.owner,"admin",2,{"system"},0)
        self.assertEqual(await grants(self.i),{"system"})
        with self.assertRaises(PermissionError):
            await change(self.i,"admin",2,{"operations"},1)
        with self.assertRaises(PermissionError):
            await change(self.owner,"admin",2,{"access"},1)
        await route(self.i,"access")
        self.i.edit_original_response.assert_not_awaited()
        self.i.guild_id=13
        self.assertFalse(await can(self.i,"system"))

    async def test_deleted_managed_default_and_duplicate(self):
        for n in (4,12,99):
            with self.assertRaises(ValueError):
                await change(self.owner,"mod",n,{"moderation"},0)
        await change(self.owner,"mod",2,{"moderation"},0)
        with self.assertRaises(ValueError):
            await change(self.owner,"admin",2,{"system"},0)
        self.assertTrue(await can(self.i,"moderation"))
        del self.roles[2]
        self.assertFalse(await can(self.i,"hub"))

    async def test_revoke_pending_modal_button_select(self):
        await change(self.owner,"mod",2,{"shop"},0)
        view=Controls(20,admin="shop")
        view.button("確認",AsyncMock())
        view.select("項目",{"1":"一"},AsyncMock(),0)
        form=Form(20,"変更",[("名称","")],AsyncMock())
        for control in (view,form):
            self.assertTrue(await control.interaction_check(self.i))
            self.assertFalse(await control.interaction_check(self.owner))
        self.member.roles=[]
        self.assertFalse(await view.interaction_check(self.i))
        self.member.roles=self.i.user.roles
        await change(self.owner,"mod",2,{"analytics"},1)
        for control in (view,form):
            self.assertFalse(await control.interaction_check(self.i))
        self.assertTrue(await can(self.i,"analytics"))
        await change(self.owner,"mod",0,set(),2)
        self.assertFalse(await can(self.i,"hub"))

    async def test_race_and_audit(self):
        result=await asyncio.gather(*(change(self.owner,"mod",n,{"shop"},0) for n in (2,3)),return_exceptions=True)
        self.assertEqual(sum(isinstance(r,ValueError) for r in result),1)
        self.assertEqual((await policy(self.owner))["mod"][2],1)
        with closing(sqlite3.connect(self.db.path)) as c:
            self.assertEqual(c.execute("SELECT actor,revision FROM hibiki_role_history").fetchall(),[("10",1)])

    async def test_no_shop_escalation_both_directions(self):
        shop=Shop(self.db,12)
        await shop.initialize()
        await change(self.owner,"admin",2,{"system"},0)
        item=Item("color","赤","装飾","◇","frame_1","role",0,5000,20,role="2")
        with self.assertRaises(ShopError):
            await shop.save(10,1,item=item,create=True,role_check=lambda _:True)
        await shop.save(10,1,item=replace(item,role="3"),create=True,role_check=lambda _:True)
        with self.assertRaises(ValueError):
            await change(self.owner,"mod",3,{"shop"},0)

    async def test_filtered_buttons_and_owner_ui(self):
        await change(self.owner,"mod",2,{"members"},0)
        view=AdminPanel(20,await grants(self.i))
        self.assertEqual([b.label for b in view.children],["メンバー管理","更新"])
        await route(self.owner,"access")
        panel=self.owner.edit_original_response.await_args.kwargs["view"]
        self.assertTrue(any(isinstance(b,discord.ui.RoleSelect) for b in panel.children))
        self.assertLessEqual(len(panel.to_components()),5)
        self.guild.owner_id=99
        self.assertFalse(await panel.interaction_check(self.owner))

    async def test_private_owner(self):
        panel=Controls(20)
        self.assertFalse(await panel.interaction_check(self.owner))
        self.assertTrue(await panel.interaction_check(self.i))

    async def test_migration_all_tables(self):
        old=self.root/"sql"
        old.mkdir()
        for file in sorted(MIGRATIONS.glob("*.sql"))[:11]:
            shutil.copy(file,old)
        db=Database(self.root/"old.db")
        await db.initialize(12,old)
        await db.compact(12,20,True)
        records=Records(NS(db=db,target=self.bot.target))
        spec=replace(Spec.new("all"),features=OLD_MAIN,channel=45,message=46,revision=1)
        await records.put(spec)
        self.assertTrue(legacy_default(spec))
        self.assertFalse(legacy_default(replace(spec,title="独自")))
        self.assertEqual(len(MAIN),6)
        def snapshot(c):
            self.assertEqual(c.execute("PRAGMA integrity_check").fetchall(),[("ok",)])
            self.assertFalse(c.execute("PRAGMA foreign_key_check").fetchall())
            return {t:c.execute(f'SELECT * FROM "{t}" ORDER BY rowid').fetchall()
                    for t, in c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
        from ops.transfer import compare
        untouched=self.root/"before.db"
        with closing(sqlite3.connect(db.path)) as src, closing(sqlite3.connect(untouched)) as dest:
            src.backup(dest)
        before=db._transaction(snapshot)
        await db.initialize(12)
        await db.initialize(12)
        after=db._transaction(snapshot)
        compare(untouched,db.path)
        self.assertEqual(len(before),90)
        self.assertEqual(set(after)-set(before),{"hibiki_roles","hibiki_role_history","content_history"})
        self.assertEqual(after["schema_migrations"].pop()[0],13)
        self.assertEqual(after["schema_migrations"].pop()[0],12)
        for table,rows in before.items():
            self.assertEqual(after[table],rows,table)
        self.assertEqual((await records.rows())[spec.id],spec)

    async def test_admin_bit_requires_explicit_delegation(self):
        self.roles[2].permissions=discord.Permissions(administrator=True)
        self.assertFalse(await can(self.i,"hub"))
        await change(self.owner,"admin",2,{"operations","analytics"},0)
        self.assertTrue(await can(self.i,"hub"))
        self.assertFalse(await can(self.i,"access"))
        self.assertFalse(await can(self.i,"panels"))
        self.assertTrue(await can(self.i,"analytics"))

    async def test_read_only_and_owner_transfer(self):
        from bot.operations import dashboard
        from ops.common import save
        import os
        from unittest.mock import patch
        save(self.root/"control/status.json",dict(latest="v9.0.0"))
        await change(self.owner,"admin",2,{"operations"},0)
        with patch.dict(os.environ,BOT_OPERATIONS=str(self.root)):
            await dashboard(self.i)
            out=self.i.edit_original_response.await_args.kwargs
            self.assertIn("閲覧のみ",out["embed"].title)
            self.assertEqual(out["view"].children,[])
            self.guild.owner_id=20
            await dashboard(self.i)
            view=self.i.edit_original_response.await_args.kwargs["view"]
            request=next(x for x in view.children if x.label=="更新要求・予約")
            await request.callback(self.i)
            form=self.i.response.send_modal.await_args.args[0]
            await form.on_submit(self.i)
            confirm=self.i.edit_original_response.await_args.kwargs["view"]
            self.guild.owner_id=10
            self.assertTrue(await can(self.i,"operations"))
            self.assertFalse(await form.interaction_check(self.i))
            self.assertFalse(await confirm.interaction_check(self.i))
            await confirm.children[1].callback(self.i)
            self.assertFalse((self.root/"inbox/settings.json").exists())

    async def test_backup_boundary(self):
        from bot.operations import backup_summary,JST,datetime
        from ops.common import save
        from unittest.mock import patch
        import os
        now=datetime(2026,12,31,18,0,tzinfo=JST)
        with patch.dict(os.environ,BOT_OPERATIONS=str(self.root)):
            for last,error,status in [(0,"","記録なし"),(now.timestamp(),"","成功"),
                                      (now.timestamp()-30000,"","遅延"),(now.timestamp(),"reason","失敗")]:
                save(self.root/"control/status.json",{"backup":last,"backup_error":error})
                text=backup_summary(True,now)
                self.assertIn("01/01 00:00 JST",text)
                self.assertIn(status,text)
                self.assertNotIn("reason",text)
