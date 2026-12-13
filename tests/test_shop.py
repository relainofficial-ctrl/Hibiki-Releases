from types import SimpleNamespace as GuildStub
import asyncio
import shutil
import tempfile
import unittest
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, patch

import discord
from PIL import Image

from bot.activity.model import JST
from bot.activity.store import record
from bot.db import Database, MIGRATIONS
from bot.economy.model import InsufficientFunds
from bot.shop.admin import Form, dashboard, probability
from bot.shop.drops import draw, process
from bot.shop.model import ASSETS, Item, ShopError, settings
from bot.shop.ranking import Board, rates
from bot.shop.roles import Roles, safe_role
from bot.shop.simulate import expected, simulate, MODELS
from bot.shop.store import Shop
from bot.shop.views import Browser

NOW = int(datetime(2026,6,1,tzinfo=JST).timestamp())


class ShopTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)
        self.db = Database(self.path/"test.db")
        await self.db.initialize(12)
        self.s = Shop(self.db,12)
        await self.s.initialize(NOW)
        self.items,_,self.daily,*_ = await self.s.data(1,NOW)
        self.x = self.items["background_1"]
        await self.s.bank.grant(1,100000,"test","seed")

    async def owned(self):
        return (await self.s.data(1,NOW))[1]

    async def copies(self,n,item=None):
        for j in range(n):
            await self.s.buy(1,item or self.x,str(j),NOW)

    async def configure(self,**fields):
        rev,cfg = await self.s.config()
        await self.s.save(3,rev,cfg={**cfg,**fields})

    async def event(self,key="a",ts=NOW,amount=1,kind="valid_message",member=1):
        await self.s.tx(lambda c:c.execute("INSERT INTO activity_events VALUES(?,?,?,?,?,?,?)",
            (key,"12",str(member),kind,ts,amount,"2026-06")).rowcount)

    async def rows(self,sql):
        return await self.s.read(lambda c:c.execute(sql).fetchall())

    async def test_assets(self):
        self.assertEqual(len(self.items),39)
        for x in self.items.values():
            with Image.open(ASSETS/(x.asset+".png")) as image:
                image.verify()
        self.assertEqual(sum(x.droppable for x in self.items.values()),18)

    async def test_order(self):
        await self.copies(2)
        self.assertEqual((await self.owned())[self.x.code],(2,0,NOW,"regular",0))
        self.assertEqual(await self.s.bank.balance(1),98000)
        self.assertTrue(await self.s.bank.audit())

    async def test_no_funds(self):
        with self.assertRaises(InsufficientFunds):
            await self.s.buy(2,self.x,"x",NOW)
        self.assertFalse((await self.s.data(2,NOW))[1])
        self.assertFalse(await self.rows("SELECT * FROM shop_orders"))

    async def test_duplicate_order(self):
        results = await asyncio.gather(*(self.s.buy(1,self.x,"same",NOW) for _ in range(5)),return_exceptions=True)
        self.assertEqual(sum(isinstance(r,ShopError) for r in results),4)
        self.assertEqual(await self.s.bank.balance(1),99000)

    async def test_concurrent_last_funds(self):
        await self.s.bank.grant(2,1000,"test","second")
        results = await asyncio.gather(*(self.s.buy(2,self.x,str(k),NOW) for k in range(2)),return_exceptions=True)
        self.assertEqual(sum(isinstance(r,InsufficientFunds) for r in results),1)
        self.assertEqual(await self.s.bank.balance(2),0)

    async def test_order_rollback(self):
        with patch("bot.shop.store.own",side_effect=RuntimeError), self.assertRaises(RuntimeError):
            await self.copies(1)
        self.assertEqual(await self.s.bank.balance(1),100000)
        self.assertFalse(await self.owned())

    async def test_rotation(self):
        self.assertEqual(len(set(self.daily)),6)
        other = Shop(self.db,12)
        await other.initialize(NOW)
        self.assertEqual(self.daily,(await other.data(2,NOW+86399))[2])
        await other.data(2,NOW+86400)
        self.assertEqual(await self.rows("SELECT count(*) FROM shop_rotation"),[(12,)])
        with self.assertRaises(ShopError):
            await self.s.buy(1,self.items[self.daily[0]],"late",NOW+86400,day="2026-06-01")
        await self.s.buy(1,self.items[self.daily[0]],"ok",NOW)

    async def test_rotation_replacement(self):
        x = self.items[self.daily[0]]
        await self.s.save(3,1,item=replace(x,selling=False))
        today = (await self.s.data(1,NOW))[2]
        self.assertNotIn(x.code,today)
        self.assertEqual(today[1:],self.daily[1:])

    async def test_limited_and_prestige(self):
        x = self.items["solstice"]
        await self.s.buy(1,x,"ok",NOW)
        for t in (NOW-1,x.ends):
            with self.assertRaises(ShopError):
                await self.s.buy(1,x,str(t),t)
        with self.assertRaises(ShopError):
            await self.s.buy(1,self.items["ascend"],"no",NOW)

    async def test_price_guard(self):
        await self.copies(1)
        for item in (replace(self.x,discount=98),replace(self.x,price=3000,salvage=1000)):
            with self.assertRaises(ShopError):
                await self.s.save(3,1,item=item)
        await self.s.save(3,1,item=replace(self.x,discount=20))
        with self.assertRaises(ShopError):
            await self.s.buy(1,self.x,"stale",NOW)
        x = (await self.s.data(1,NOW))[0][self.x.code]
        self.assertEqual((await self.s.buy(1,x,"ok",NOW)).amount,800)

    async def test_retire_keeps_discoveries(self):
        await self.copies(1)
        await self.s.save(3,1,item=replace(self.x,retired=True))
        with self.assertRaises(ShopError):
            await self.s.buy(1,self.x,"old",NOW)
        owned = await self.owned()
        self.assertEqual(rates(self.items,owned)["全体"],(1,39))
        self.assertEqual(rates(self.items,owned)["限定"],(0,3))
        self.assertEqual(rates(self.items,owned)["2026-06"],(0,2))
        self.assertEqual(rates(self.items,owned)["背景"],(1,6))

    async def test_protect_last_lock_equipped(self):
        await self.copies(2)
        await self.s.lock(1,self.x.code,True)
        self.assertFalse(await self.s.plan(1))
        await self.s.lock(1,self.x.code,False)
        await self.s.equip(1,self.x.code,True)
        self.assertFalse(await self.s.plan(1))
        second = self.items["background_6"]
        await self.s.buy(1,second,"second",NOW)
        await self.s.equip(1,second.code,True)
        self.assertEqual([k for k,v in (await self.owned()).items() if v[4]],[second.code])
        await self.s.save(3,1,item=replace(self.x,recyclable=False))
        self.assertFalse(await self.s.plan(1))

    async def test_single_bulk_duplicate(self):
        await self.copies(4)
        frame = self.items["frame_1"]
        for j in range(2):
            await self.s.buy(1,frame,"f"+str(j),NOW)
        plan = await self.s.plan(1,self.x.code)
        self.assertEqual((await self.s.dismantle(1,plan,"single",self.x.code)).amount,20)
        with self.assertRaises(ShopError):
            await self.s.dismantle(1,plan,"single",self.x.code)
        bulk = await self.s.plan(1)
        self.assertEqual((await self.s.dismantle(1,bulk,"bulk")).amount,60)
        self.assertFalse(await self.s.plan(1))
        self.assertEqual((await self.owned())[self.x.code][:3],(1,0,NOW))
        self.assertTrue(await self.s.bank.audit())

    async def test_stale_and_rollback_salvage(self):
        await self.copies(3)
        plan = await self.s.plan(1)
        with patch("bot.shop.store.post",side_effect=RuntimeError),self.assertRaises(RuntimeError):
            await self.s.dismantle(1,plan,"bad")
        self.assertEqual(plan,await self.s.plan(1))
        await self.s.lock(1,self.x.code,True)
        with self.assertRaises(ShopError):
            await self.s.dismantle(1,plan,"stale")

    async def test_concurrent_salvage(self):
        await self.copies(3)
        plan = await self.s.plan(1)
        results = await asyncio.gather(*(self.s.dismantle(1,plan,"confirm") for _ in range(3)),
                                       return_exceptions=True)
        self.assertEqual(sum(isinstance(r,ShopError) for r in results),2)
        self.assertEqual((await self.owned())[self.x.code][0],1)
        self.assertEqual(await self.s.bank.balance(1),97040)
        self.assertTrue(await self.s.bank.audit())

    async def test_disabled_and_stale_admin(self):
        await self.configure(enabled=False)
        with self.assertRaises(ShopError):
            await self.copies(1)
        with self.assertRaises(ShopError):
            await self.s.save(3,1,cfg=settings())

    async def test_weights(self):
        self.assertEqual(probability("0.10"),10)
        with self.assertRaises(ShopError):
            probability("0.001")
        with self.assertRaises(ShopError):
            await self.configure(weights=[6000,2500,1000,400,90,9])
        weights = settings()["weights"]
        for n in range(6):
            for ticket in (sum(weights[:n]),sum(weights[:n+1])-1):
                rng = NS(randrange=lambda _:ticket,choice=lambda pool:pool[0])
                self.assertEqual(draw(rng,weights,[[k] for k in range(6)]),(n,n))

    async def test_cap_and_jst(self):
        await self.configure(message=10000,weights=[0,0,0,0,0,10000])
        await self.event("a",NOW-1,10)
        await self.event("b",NOW,4)
        await process(self.s)
        self.assertEqual(await self.rows("SELECT day,rarity,count(*) FROM drop_history GROUP BY day"),
                         [("2026-05-31",5,3),("2026-06-01",5,3)])
        self.assertTrue(all(self.items[k].droppable for k in await self.owned()))

    async def test_vc_recovery(self):
        await self.configure(voice=10000)
        await self.event("a",NOW-1,599,"valid_voice")
        await process(self.s)
        self.assertFalse(await self.owned())
        await self.event("b",NOW,601,"valid_voice")
        await self.configure(voice=0)
        reopened = Shop(self.db,12)
        await reopened.initialize(NOW)
        await process(reopened)
        self.assertEqual(sum(v[0] for v in (await self.owned()).values()),2)
        self.assertEqual(await self.rows("SELECT seconds FROM drop_seconds"),[(0,)])

    async def test_replay_after_purge(self):
        await self.configure(message=10000)
        await self.event()
        await process(self.s)
        await self.s.tx(lambda c:c.execute("DELETE FROM activity_events").rowcount)
        await self.event()
        self.assertEqual(await process(self.s),0)
        self.assertEqual(await self.rows("SELECT count(*) FROM drop_history"),[(1,)])

    async def test_retry_identical_seed(self):
        await self.configure(voice=10000)
        await self.event("vc",NOW,650,"valid_voice")
        with patch("bot.shop.drops.own",side_effect=RuntimeError) as failed:
            await process(self.s)
        self.assertFalse(await self.rows("SELECT * FROM drop_seconds"))
        await process(self.s)
        self.assertIn(failed.call_args.args[3],await self.owned())
        self.assertEqual(await self.rows("SELECT seconds FROM drop_seconds"),[(50,)])

    async def test_invalid_not_captured(self):
        await self.configure(message=0)
        def add(c):
            record(c,"12",1,9,"m:bad",NOW,"spam",[])
            record(c,"12",1,9,"m:good",NOW+60,"",[])
        await self.s.tx(add)
        self.assertEqual(await process(self.s),1)
        self.assertFalse(await self.owned())
        self.assertEqual(await self.rows("SELECT results FROM drop_events"),[("[]",)])

    async def test_rank_private_ties_month(self):
        def add(c):
            for m in (1,2,3):
                c.execute("INSERT INTO users(guild_id,user_id,stats_public) VALUES('12',?,?)",(str(m),m!=3))
                record(c,"12",m,9,f"m:{m}",NOW,"",[])
                record(c,"12",m,9,f"v:{m}",NOW,"",[],active=m*10,seconds=m*10)
            record(c,"12",1,9,"m:old",NOW-1,"",[])
        await self.s.tx(add)
        board = Board(self.s)
        self.assertEqual(await board.rank(3,"messages_month",now=NOW),([(1,1,1),(2,1,1)],None,2))
        self.assertEqual((await board.rank(2,"messages"))[1],2)
        for key in ("vc","vc_month"):
            self.assertEqual((await board.rank(1,key,now=NOW))[0],[(2,20,1),(1,10,2)])
        await self.copies(2)
        self.assertAlmostEqual((await board.rank(1,"collection"))[0][0][1],100/39)
        await self.s.tx(lambda c:c.execute("UPDATE users SET stats_public=0").rowcount)
        self.assertEqual(await board.rank(1,"collection"),([],None,0))

    async def test_upgrade(self):
        folder = self.path/"old"
        folder.mkdir()
        for sql in sorted(MIGRATIONS.glob("*.sql"))[:6]:
            shutil.copy(sql,folder)
        old = Database(self.path/"old.db")
        await old.initialize(12,folder)
        self.s = Shop(old,12)
        await self.event("before")
        await self.s.bank.grant(1,12,"test","ref")
        await old.initialize(12)
        await self.event("after")
        await self.s.initialize(NOW)
        self.assertEqual(await process(self.s),1)
        self.assertEqual(await self.rows("SELECT event,revision FROM drop_events"),[("after",1)])
        self.assertEqual(await self.s.bank.balance(1),12)
        self.assertFalse(await self.rows("PRAGMA foreign_key_check"))

    def test_simulation(self):
        self.assertAlmostEqual(expected([5000,5000],1),.75)
        for model in MODELS:
            rows = list(simulate(*model))
            self.assertEqual([r[1] for r in rows],[30,90,365])
            for r in rows:
                self.assertEqual(r[4]-r[6],r[7])
                self.assertEqual(r[15],sum(r[16:22]))
                self.assertLessEqual(r[15],r[1]*3)

    def discord(self):
        class Role:
            managed = False
            permissions = discord.Permissions.none()

            def __init__(self,rid):
                self.id = rid

            def is_default(self):
                return False

            def __lt__(self,other):
                return self.id < other

        roles = {k:Role(k) for k in (10,11)}
        member = NS(id=1,bot=False,roles=[],top_role=1)
        member.add_roles = AsyncMock(side_effect=lambda r,**kw:member.roles.append(r))
        member.remove_roles = AsyncMock(side_effect=lambda r,**kw:member.roles.remove(r))
        return NS(id=12,owner_id=99,me=NS(top_role=20,guild_permissions=discord.Permissions(manage_roles=True)),
                  unavailable=False,get_role=roles.get,channels=[],get_member=lambda uid:member),member,roles

    async def test_role_rules(self):
        guild,member,roles = self.discord()
        check = lambda rid:safe_role(guild,rid)
        self.assertTrue(check(10))
        guild.me.top_role = 10
        self.assertFalse(check(10))
        guild.me.top_role = 20
        guild.me.guild_permissions.manage_roles = False
        self.assertFalse(check(10))
        guild.me.guild_permissions.manage_roles = True
        guild.channels.append(NS(overwrites_for=lambda role:discord.PermissionOverwrite(view_channel=True)))
        self.assertFalse(check(10))
        guild.channels.clear()
        roles[10].permissions.administrator = True
        self.assertFalse(check(10))
        item = Item("role","赤","装飾","◇","frame_1","role",0,5000,20,role="10")
        with self.assertRaises(ShopError):
            await self.s.save(1,1,item=item,create=True,role_check=check)

    async def test_role_sync_and_deletion(self):
        guild,member,roles = self.discord()
        check = lambda rid:safe_role(guild,rid)
        sync = Roles(self.s)
        for n in (10,11):
            x = Item("r"+str(n),"赤","装飾","◇","frame_1","role",0,5000,20,role=str(n))
            await self.s.save(1,n-9,item=x,create=True,role_check=check)
            item = (await self.s.data(1,NOW))[0][x.code]
            await self.s.buy(1,item,x.code,NOW,role_check=check)
        await self.s.equip(1,"r10",True,check)
        add = member.add_roles
        member.add_roles = AsyncMock(side_effect=OSError)
        self.assertFalse(await sync.sync(guild))
        self.assertEqual(await self.rows("SELECT state FROM role_sync"),[("pending",)])
        member.add_roles = add
        self.assertTrue(await Roles(Shop(self.db,12)).sync(guild))
        self.assertEqual(member.roles,[roles[10]])
        member.roles.clear()
        await sync.sync(guild,full=True)
        self.assertEqual(member.roles,[roles[10]])
        await self.s.equip(1,"r11",True,check)
        await sync.sync(guild)
        self.assertEqual(member.roles,[roles[11]])
        await self.s.equip(1,"r11",False)
        await sync.sync(guild)
        self.assertFalse(member.roles)
        await self.s.equip(1,"r11",True,check)
        roles.pop(11)
        await sync.sync(guild,full=True)
        self.assertFalse((await self.owned())["r11"][4])
        self.assertEqual((await self.owned())["r11"][0],1)
        self.assertTrue((await self.s.data(1,NOW))[0]["r11"].retired)
        self.assertEqual(await self.s.bank.balance(1),90000)

    def interaction(self):
        cog = NS(store=self.s)
        bot = NS(config=NS(guild_id=12,name="Test"),get_cog=lambda name:cog)
        i = NS(client=bot,user=NS(id=1),guild_id=12,response=AsyncMock(),edit_original_response=AsyncMock(),
               permissions=discord.Permissions(administrator=True))
        i.guild=GuildStub(id=12,owner_id=i.user.id,get_member=lambda _:None)
        i.response.is_done = lambda:False
        return i

    async def test_admin_permissions_form(self):
        i = self.interaction()
        await dashboard(i)
        view = i.edit_original_response.await_args.kwargs["view"]
        self.assertTrue(await view.interaction_check(i))
        await next(b for b in view.children if getattr(b,"label","")=="販売・抽選設定").callback(i)
        form = i.response.send_modal.await_args.args[0]
        self.assertIsInstance(form,Form)
        await form.on_submit(i)
        confirmation = i.edit_original_response.await_args.kwargs["view"]
        self.assertIsNot(view,confirmation)
        i.guild.owner_id = 99999
        for panel in (view,form,confirmation):
            self.assertFalse(await panel.interaction_check(i))
        self.assertEqual((await self.s.config())[0],1)

    async def test_product_editor(self):
        i = self.interaction()
        await dashboard(i)
        def current():
            return i.edit_original_response.await_args.kwargs["view"]
        async def click(label):
            await next(b for b in current().children if getattr(b,"label","")==label).callback(i)
        await click("新規登録")
        form = i.response.send_modal.await_args.args[0]
        await form.submit(i,"night","夜の色","テーマ","theme_1","")
        self.assertEqual(len(current().to_components()),5)
        await click("価格・条件")
        price = i.response.send_modal.await_args.args[0]
        await price.submit(i,"3500","10","100","1","0")
        await click("内容を確認して保存")
        items = (await self.s.data(1,NOW))[0]
        self.assertEqual(items["night"].cost,3150)
        menu = current().children[0]
        with patch.object(type(menu),"values",new=["background_1"]):
            await menu.callback(i)
        await click("販売 ON")
        await click("内容を確認して保存")
        self.assertFalse((await self.s.data(1,NOW))[0]["background_1"].selling)

    async def test_browser_purchase_and_inventory(self):
        i = self.interaction()
        def current():
            return i.edit_original_response.await_args.kwargs["view"]
        async def click(label):
            await next(b for b in current().children if getattr(b,"label","")==label).callback(i)
        browser = Browser(1,"shop")
        await browser.show(i)
        await browser.detail(i,self.x.code)
        i.edit_original_response.await_args.kwargs["attachments"][0].close()
        await click(f"{self.x.cost:,} C で購入")
        self.assertFalse(await self.owned())
        await click("購入を確定")
        self.assertEqual((await self.owned())[self.x.code][0],1)
        inv = Browser(1,"inventory")
        await inv.show(i)
        await inv.detail(i,self.x.code)
        i.edit_original_response.await_args.kwargs["attachments"][0].close()
        await click("装備")
        self.assertEqual((await self.owned())[self.x.code][4],1)
        await Browser(1,"collection").show(i)
        await click("収集率")
        self.assertIn("1/39",i.edit_original_response.await_args.kwargs["embed"].description)
