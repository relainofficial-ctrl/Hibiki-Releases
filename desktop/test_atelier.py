import sys, tempfile, unittest, copy, asyncio
from pathlib import Path
from datetime import datetime
from workspace import Workspace
from atelier import add,JST
from bot.shop.model import initial
from bot.exchange import install,images
from bot.manager import activate
from bot.profile.store import Profiles
from bot.shop.store import own,catalogue
from bot.profile.present import snapshot
from bot.profile.cards import render
from bot.db import Database,MIGRATIONS

class Voyage(unittest.TestCase):
    def test_signed_format_and_activation(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            db=Database(root/'test.db')
            db._initialize(12,MIGRATIONS)
            db._transaction(activate,"12")
            profile=Profiles(db,12)
            asyncio.run(profile.initialize(1781000000))
            ws=Workspace(root/'workspace')
            add(ws,"2027-01")
            self.assertEqual(len(ws.items),89)
            self.assertEqual(ws.items[:39],ws.base["items"])
            self.assertEqual(ws.data["growth"],ws.base["growth"])
            self.assertEqual(ws.data["drops"],ws.base["drops"])
            self.assertEqual(len(images(ws.data,ws.assets)),50)
            with self.assertRaises(ValueError):add(ws,"2027-02")
            with ws.local():
                db._transaction(activate,"12",ws.data)
                item=db._transaction(catalogue,"12")["voyage_season_01"]
                self.assertEqual(item.season,"2027-01")
                self.assertFalse(item.on_sale(item.ends))
                self.assertTrue(item.on_sale(item.starts))
                db._transaction(own,"12","19","voyage_outfit_01",1781000001,"regular")
                asyncio.run(profile.equip(19,"voyage_outfit_01",True))
                def get(c):
                    return snapshot(c,"12","19",True,False,"Hibiki","Hibiki")
                data=db._transaction(get)
                self.assertIn("outfit",data)
                data["_assets"][data["outfit"]]=ws.photo(data["outfit"])
                before=render(data)
                del data["outfit"]
                self.assertNotEqual(before,render(data))
                asyncio.run(profile.equip(19,"voyage_outfit_01",False))
                self.assertNotIn("outfit",db._transaction(get))

