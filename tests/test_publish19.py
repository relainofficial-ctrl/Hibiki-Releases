"""Isolated 012 fixture, disposable signer, real OpenSSH verification."""
import asyncio, copy, json, os, shutil, sqlite3, subprocess, sys, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
from PIL import Image
from bot.db import Database,MIGRATIONS
from bot.publisher import Publisher,latest
from bot.exchange import NS,proposal,signing_bytes,fingerprint,sha
from bot.content import BASE,DATA,UI
from bot.shop import model
from bot.shop.store import catalogue
from bot.manager import activate
from bot.profile.store import Profiles
from bot.seasons.store import Seasons

class Publish(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp=tempfile.TemporaryDirectory()
        cls.root=Path(cls.tmp.name)
        cls.key=cls.root/"temporary"
        subprocess.run(["ssh-keygen","-q","-t","ed25519","-N","","-f",str(cls.key)],check=True,capture_output=True)
        cls.signers=cls.root/"allowed"
        cls.signers.write_text('publisher namespaces="'+NS+'" '+' '.join(cls.key.with_suffix('.pub').read_text().split()[:2])+'\n')
        cls.m12=cls.root/'m12';cls.m12.mkdir()
        for p in sorted(MIGRATIONS.glob('*.sql'))[:12]:shutil.copy(p,cls.m12)
    @classmethod
    def tearDownClass(cls):cls.tmp.cleanup()
    def setUp(self):
        t=tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.folder=Path(t.name)
        self.db=db=Database(self.folder/'synthetic.sqlite3')
        db._initialize(12,self.m12)
        asyncio.run(db.compact(12,23,True))
        self.original=db._transaction(self.snapshot)
        self.archive=self.folder/'pre.db'
        with sqlite3.connect(db.path) as source, sqlite3.connect(self.archive) as dest:source.backup(dest)
        source.close();dest.close()
        db._initialize(12,MIGRATIONS)
        self.migrated=db._transaction(self.snapshot)
        self.server=Publisher(db,12,self.signers)
        self.addCleanup(setattr,model,"ASSETS",model.ASSETS)
        model.ASSETS=self.server.assets
        db._transaction(activate,'12',BASE)
        asyncio.run(Profiles(db,12).initialize(1781000000))
        asyncio.run(Seasons(db,12).initialize(1781000000))
        self.d=copy.deepcopy(BASE);self.d["revision"]=2
        self.d["items"][0]["price"]=1510
    @staticmethod
    def snapshot(c):
        return {k:c.execute('SELECT * FROM "'+k+'"').fetchall() for k, in c.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
    def request(self,d=None,base=BASE):
        b=proposal(12,base,d or self.d,self.folder)
        sig=subprocess.run(["ssh-keygen","-Y","sign","-f",str(self.key),"-n",NS],input=signing_bytes(b),capture_output=True,check=True)
        return dict(op="publish",body=b,signature=sig.stdout.decode())
    def current(self):return self.db._transaction(latest,"12")
    def test_migration_restore(self):
        self.assertEqual(len(self.original),92)
        self.assertEqual(len(self.migrated),93)
        for k,v in self.original.items():
            self.assertEqual(self.migrated[k][:len(v)],v,k)
        with sqlite3.connect(self.archive) as source,sqlite3.connect(self.folder/'restored.db') as dest:
            source.backup(dest)
            self.assertEqual(dest.execute("pragma integrity_check").fetchone(),('ok',))
            self.assertEqual(dest.execute("pragma foreign_key_check").fetchall(),[])
            self.assertEqual(self.snapshot(dest),self.original)
        source.close();dest.close()
    def test_migration_failure(self):
        bad=self.folder/'bad'
        shutil.copytree(self.m12,bad)
        (bad/'013_bad.sql').write_text('CREATE TABLE intermediate(k);\nINVALID;\n')
        db=Database(self.archive)
        with self.assertRaises(sqlite3.Error):db._initialize(12,bad)
        self.assertEqual(db._transaction(self.snapshot),self.original)
    def test_lost_reply_retry(self):
        req=self.request()
        self.server.handle(req)
        self.assertEqual(self.server.handle(req)["state"],"already")
        self.assertEqual(len(self.server.handle({"op":"status"})["history"]),2)
        self.assertEqual(self.server.handle({"op":"read","revision":1})["definition"],BASE)
        self.assertEqual(json.loads(next(self.server.root.glob('before-*.json')).read_bytes()),BASE)
    def test_auth_scope(self):
        req=self.request()
        req["body"]["guild"]="13"
        with self.assertRaises(ValueError):self.server.handle(req)
        req["body"]["guild"]="12"
        req["body"]["definition"]["items"][0]["price"]=3
        with self.assertRaises(ValueError):self.server.handle(req)
        for request in ({"op":"sql"},{"op":"status","command":"x"},{"op":"read","revision":-1}):
            with self.assertRaises(ValueError):self.server.handle(request)
        self.assertEqual(self.current(),BASE)
    def test_conflict(self):
        self.server.handle(self.request())
        self.d["growth"]["xp"][0]+=1
        with self.assertRaises(ValueError):self.server.handle(self.request())
    def test_race(self):
        from concurrent.futures import ThreadPoolExecutor
        r=self.request()
        with ThreadPoolExecutor(2) as t:
            self.assertEqual(sorted(x["state"] for x in t.map(self.server.handle,[r,r])),["already","applied"])
    def test_failure_atomic(self):
        self.db._transaction(lambda c:c.execute("UPDATE shop_products SET price=1100 WHERE code='background_1'").rowcount)
        self.d["growth"]["xp"]=[19,6]
        snap=self.db._transaction(self.snapshot)
        with self.assertRaises(ValueError):self.server.handle(self.request())
        self.assertEqual(snap,self.db._transaction(self.snapshot))
    def test_recovery_preserves_players(self):
        self.server.handle(self.request())
        asyncio.run(self.db.compact(12,999,True))
        d=copy.deepcopy(BASE);d["revision"]=3
        self.server.handle(self.request(d,self.d))
        self.assertEqual(self.current(),d)
        self.assertTrue(asyncio.run(self.db.compact(12,999)))
    def test_event_and_asset(self):
        path=self.folder/'upload.png';Image.new('RGBA',(100,42),"pink").save(path)
        key="hm_"+sha(path.read_bytes())[:24];path.rename(self.folder/(key+'.png'))
        self.d["items"][0].update(asset=key,shop="limited")
        self.d["events"]["background_1"]={"start":1800000000,"end":1800000090}
        self.server.handle(self.request())
        x=self.db._transaction(catalogue,'12')['background_1']
        self.assertEqual(x.asset,key)
        self.assertEqual([x.on_sale(n) for n in (1799999999,1800000000,1800000090)],[False,True,False])
        self.assertIn(key,self.server.handle({"op":"read","revision":0})["assets"])
    def test_corrupt_asset(self):
        key="hm_"+"0"*24
        (self.folder/(key+".png")).write_bytes(b"invalid")
        self.d["items"][0]["asset"]=key
        with self.assertRaises(ValueError):self.server.handle(self.request())
    def test_cold_and_restart(self):
        self.d["ui"]["accent"]="#010203"
        self.d["growth"]["curves"]["3"]=[70000,80];self.d["growth"]["current"]=3
        req=self.request()
        for _ in range(2):self.assertEqual(self.server.handle(req)["state"],"pending")
        self.assertEqual(self.current(),BASE)
        if os.name=="posix":
            self.assertEqual(self.server.pending.stat().st_mode&0o777,0o640)
        probe="""import os
from bot.maintenance import Control
from bot.growth.model import Player,CURVES
os.environ["HIBIKI_LINK_UID"]="1234"
from bot.publisher import Publisher
from bot.db import Database
from pathlib import Path
import sys
p=Publisher(Database(Path(sys.argv[1])),12,Path(sys.argv[2]))
p.boot()
from bot.growth.model import CURRENT
from bot.content import UI
assert Player().curve==3 and CURVES[3][-1]==70000*60
assert CURRENT==3 and UI['accent']=='#010203'
"""
        for _ in range(2):
            subprocess.run([sys.executable,'-c',probe,str(self.db.path),str(self.signers)],check=True)
        self.assertFalse(self.server.pending.exists())
        self.assertEqual(self.current(),self.d)
    def test_tampered_pending(self):
        self.d["ranking"]["xp"]="XP"
        self.server.handle(self.request())
        self.server.pending.write_bytes(b'{}')
        with patch.dict(os.environ,HIBIKI_LINK_UID="1234"),self.assertRaises(ValueError):self.server.boot()
        self.assertFalse(self.server.pending.exists())
        self.assertEqual(self.current(),BASE)


    def test_settings_applied(self):
        self.d['growth']['xp']=[17,6]
        self.d['drops']['message']=225
        self.d['missions']['day']=[350,170]
        self.server.handle(self.request())
        from bot.shop.store import version
        self.assertEqual(self.db._transaction(version,"12")[1]["message"],225)
        snapshot=self.db._transaction(lambda c:(c.execute("SELECT message_rate,voice_rate FROM xp_config").fetchone(),
                   c.execute("SELECT settings FROM mission_settings WHERE kind='day' ORDER BY effective").fetchall()))
        self.assertEqual(snapshot[0],(17,6))
        self.assertEqual([json.loads(r[0])['xp'] for r in snapshot[1]],[300,350])
    def test_asset_transfer(self):
        from ops.update import copy_publication
        f=self.folder/'img.png'
        Image.new('RGB',(12,12),'orange').save(f)
        key='hm_'+sha(f.read_bytes())[:24]+'.png'
        f.rename(self.folder/key)
        dst=self.folder/'next'
        copy_publication(self.folder,dst)
        self.assertEqual((dst/'publication/assets'/key).read_bytes(),(self.folder/key).read_bytes())
        (self.folder/key).write_bytes(b'bad')
        with self.assertRaises(Exception):copy_publication(self.folder,dst)
    def test_foreign_signer(self):
        request=self.request()
        self.server.allowed=self.folder/'empty'
        self.server.allowed.write_text('')
        with self.assertRaises(ValueError):self.server.handle(request)
        self.assertEqual(self.current(),BASE)
    def test_refuse_bad_period(self):
        self.d['events']['background_1']=dict(start=2020000000,end=2020000000)
        self.d['items'][0]['shop']='limited'
        with self.assertRaises(ValueError):self.server.handle(self.request())
        self.assertEqual(self.current(),BASE)

