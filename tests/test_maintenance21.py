"""Synthetic database and temporary SSH keys. No Discord connection."""
import asyncio,base64,copy,hashlib,sqlite3,subprocess,tempfile,threading,time,unittest
from pathlib import Path
from types import SimpleNamespace as NSObj
from unittest.mock import Mock,patch
from bot.maintenance import Control,DOMAIN,drain,finish_voice,postcheck
from bot.exchange import signing_bytes,NS
from bot.db import Database,Paused,settling
from bot.client import Bot
from bot.config import Config
from bot.activity.model import Seat
from bot.activity.store import Ledger,record
from bot.manager import activate
from bot.content import BASE


class Operations(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name).resolve()
        self.db=Database(self.root/"bot.sqlite3")
        asyncio.run(self.db.initialize(12))
        self.key=self.root/"test"
        subprocess.run(["ssh-keygen","-q","-t","ed25519","-N","","-f",str(self.key)],check=True,capture_output=True)
        self.allowed=self.root/"allowed"
        self.allowed.write_text('publisher namespaces="'+NS+'" '+' '.join(self.key.with_suffix('.pub').read_text().split()[:2])+'\n')
        self.reset()

    def reset(self):
        self.ctrl=Control(self.db,12,self.allowed)
        self.ctrl.ready=lambda:True
        self.ctrl.run_job=self.ctrl.work

    def request(self,a,**kw):
        s=self.ctrl.s
        b=dict(domain=DOMAIN,guild="12",time=int(time.time()),nonce=s["nonce"],index=0,action=a,
               digest=s.get("digest",""),archive=s.get("archive",""),receipt=s.get("receipt",""),proof="")
        b.update(kw)
        sig=subprocess.run(["ssh-keygen","-Y","sign","-n",NS,"-f",str(self.key)],
                           input=signing_bytes(b),capture_output=True,check=True).stdout.decode()
        return dict(op="maintenance",body=b,signature=sig)

    def send(self,a,**kw):
        return self.ctrl.handle(self.request(a,**kw))

    def preview(self):
        self.send("pause")
        self.ctrl.save("paused")
        self.ctrl.offline=True
        r=self.send("prepare")
        self.assertEqual(r["stage"],"preview",r.get("error"))
        self.assertEqual(len(r["tables"]),93)
        return self.ctrl.folder

    def saved(self):
        b=base64.b64decode(self.send("chunk")["data"])
        self.assertEqual(hashlib.sha256(b).hexdigest(),self.ctrl.s["archive"])
        self.send("saved",receipt="a"*64,proof=hashlib.sha256(self.ctrl.s["nonce"].encode()+b).hexdigest())

    def test_fence_race(self):
        entered,release=threading.Event(),threading.Event()
        def prior(c):
            entered.set()
            release.wait(2)
            record(c,"12",44,1,"m:race",int(time.time()),"",[])
        t=threading.Thread(target=self.db._transaction,args=(prior,))
        t.start()
        self.assertTrue(entered.wait(3))
        threading.Timer(.2,release.set).start()
        r=self.send("pause")
        t.join()
        self.assertEqual(r["queues"]["xp_ledger"],1)
        with self.assertRaises(Paused):self.db._transaction(prior)
        self.assertEqual(self.ctrl.read(lambda c:c.execute("SELECT count(*) FROM activity_detail").fetchone()[0]),1)

    def test_signed_replay_and_scope(self):
        r=self.request("pause")
        bad=copy.deepcopy(r)
        bad["body"]["index"]=1
        for req in [bad,self.request("pause",guild="13"),self.request("pause",time=1),self.request("sql")]:
            with self.assertRaises(ValueError):self.ctrl.handle(req)
        self.ctrl.handle(r)
        with self.assertRaises(ValueError):self.ctrl.handle(r)
        self.reset()
        self.assertEqual(self.ctrl.stage,"interrupted")
        self.ctrl.offline=True
        self.assertEqual(self.send("resume")["stage"],"running")
        self.assertTrue(self.db.paused) # old process remains fenced until a fresh loop

    def test_backup_required_and_expiration(self):
        self.preview()
        for a,kw in [("commit",{}),("saved",dict(receipt="0"*64)),("chunk",dict(index=-1))]:
            with self.assertRaises(ValueError):self.send(a,**kw)
        self.ctrl.s["expires"]=0
        with self.assertRaises(ValueError):self.send("chunk")

    def test_reconnect_and_commit_r2(self):
        self.db._transaction(activate,"12",BASE)
        from bot.profile.store import Profiles
        asyncio.run(Profiles(self.db,12).initialize())
        d=copy.deepcopy(BASE)
        d["revision"]=2
        d["items"][0]["price"]=1420
        self.db._transaction(activate,"12",d)
        def seed(c):
            c.execute("INSERT INTO users(guild_id,user_id,compact) VALUES('12','4',1)")
            c.execute("INSERT INTO permanent_panels VALUES('p','12','1','42','all','[]','{}',0,0,'xp',15,1,'稼働中','old',1,1,1)")
            c.execute("INSERT INTO hibiki_roles VALUES('12','admin','812','[]',1)")
        self.db._transaction(seed)
        f=self.preview()
        self.saved()
        self.reset()
        self.ctrl.offline=True
        req=self.request("commit")
        self.assertEqual(self.ctrl.handle(req)["stage"],"completed")
        with self.assertRaises(ValueError):self.ctrl.handle(req)
        self.ctrl.save("committing") # power loss after SQLite commit, before final acknowledgement
        self.reset()
        self.assertEqual(self.ctrl.stage,"completed")
        self.assertEqual(self.ctrl.info()["revision"],2)
        self.assertEqual(self.ctrl.read(lambda c:c.execute("SELECT message FROM permanent_panels").fetchone()),("42",))
        self.assertEqual(self.ctrl.read(lambda c:c.execute("SELECT role FROM hibiki_roles").fetchone()),("812",))
        self.ctrl.read(lambda c:postcheck(c,f,"12"))
        self.ctrl.offline=True
        with self.assertRaises(ValueError):self.send("prepare")
        self.send("resume")
        self.reset()
        self.assertFalse(self.ctrl.paused)

    def test_failure_reverts_and_holds(self):
        self.preview()
        self.saved()
        from ops.renewal_core import consume
        with patch("bot.maintenance.core.consume",side_effect=lambda *a:consume(*a,fail=True)):
            self.assertEqual(self.send("commit")["stage"],"hold")
        self.assertFalse(self.ctrl.info()["used"])
        self.reset()
        self.ctrl.offline=True
        with self.assertRaises(ValueError):self.send("resume")

    def test_operator_cancel(self):
        self.send("pause")
        self.send("cancel")
        cog=NSObj(connected=False,gateway_lock=asyncio.Lock(),ledger=NSObj())
        bot=NSObj(get_cog=lambda _:cog,db=self.db)
        asyncio.run(drain(bot,self.ctrl))
        self.assertEqual(self.ctrl.stage,"interrupted")
        self.assertTrue(self.db.paused)

    def test_backup_decryption_proof(self):
        self.preview()
        with self.assertRaises(ValueError):
            self.send("saved",receipt="1"*64,proof="0"*64)
        self.saved()
        self.assertEqual(self.ctrl.stage,"saved")

    def test_voice_finish(self):
        async def scenario():
            now=int(time.time())
            ledger=Ledger(self.db,12,Mock())
            await ledger.voice({1:Seat(66),2:Seat(66)},now-60)
            cog=NSObj(connected=True,gateway_lock=asyncio.Lock(),ledger=ledger)
            bot=NSObj(get_cog=lambda _:cog,target=NSObj(id=12),get_guild=lambda _:NSObj(unavailable=False))
            self.db.paused=True
            t=settling.set(self.db)
            try:
                await finish_voice(bot,now)
                await finish_voice(bot,now+20)
            finally:settling.reset(t)
            self.assertFalse(ledger.sessions)
            self.assertEqual(self.ctrl.read(lambda c:c.execute("SELECT sum(duration) FROM activity_detail").fetchone()[0]),120)
        asyncio.run(scenario())

    def test_timeout(self):
        self.send("pause")
        async def slow(*args):await asyncio.sleep(.5)
        with patch("bot.maintenance.finish_voice",slow):
            asyncio.run(drain(NSObj(db=self.db),self.ctrl,.01))
        self.assertEqual(self.ctrl.stage,"interrupted")
        self.assertTrue(self.ctrl.paused)


class Gateway(unittest.IsolatedAsyncioTestCase):
    async def test_workers(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addAsyncCleanup(asyncio.get_running_loop().shutdown_default_executor)
        p=Path(tmp.name).resolve()
        bot=await self.enterAsyncContext(Bot(Config("dummy",12,"Test",p,p)))
        await bot.load_modules()
        control=Control(bot.db,12,p/"unused")
        bot.db._transaction(lambda c:record(c,"12",44,1,"m:test",int(time.time()),"",[]))
        bot.db.paused=True
        control.save("draining",started=int(time.time()))
        with patch.object(bot,"is_ready",return_value=True):
            await drain(bot,control,8)
        self.assertEqual(control.stage,"paused",control.info())
        self.assertFalse(any(control.info()["queues"].values()))
        for name in ("Growth","Currency"):
            cog=bot.get_cog(name)
            with patch.object(cog,"drain") as work:
                await cog.cog_unload()
                work.assert_not_called()
