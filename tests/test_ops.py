from types import SimpleNamespace as GuildStub
import asyncio
import io
import json
import os
from pathlib import Path
import sqlite3
import stat
import tempfile
import time
import unittest
import zipfile
from contextlib import closing
from unittest.mock import patch,Mock
from types import SimpleNamespace as Obj

from bot.db import Database
from bot.operations import commit
from ops import backup,update,release
from ops.common import Layout,Fault,lock,read,save,space,version
from ops.github import discover
from ops.policy import eligible,preferences
from ops.release import digest,openssl

ROOT=Path(__file__).resolve().parents[1]
OLD="v0.1.0-beta.1"
NEW="v0.1.0-beta.2"
NOW=1800000000


class PointerFixture(Layout):
    """Windows test stand-in when symlink privilege is unavailable."""
    def target(self,link):
        return Path(link.read_text())

    def point(self,link,dest):
        link.write_text(str(dest))


def package(extra=None):
    buf=io.BytesIO()
    with zipfile.ZipFile(buf,"w") as z:
        for name,text in (("VERSION",NEW),("bot/__init__.py",f'VERSION = "{NEW}"')):
            item=zipfile.ZipInfo(name)
            item.external_attr=(stat.S_IFREG|0o644)<<16
            z.writestr(item,text)
        if extra:
            item=zipfile.ZipInfo(extra[0])
            item.external_attr=extra[1]<<16
            z.writestr(item,b"x")
    raw=buf.getvalue()
    return dict(version=NEW,channel="beta",archive=release.ARCHIVE,notes="test",size=len(raw),sha256=digest(raw)),raw


class OperationTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name).resolve()
        l=self.l=(PointerFixture if os.name=="nt" else Layout)(self.root)
        self.old=l.releases/OLD
        self.store=l.stores/"initial"
        for p in [self.old/"bot/shop/assets",self.store,l.backups,l.control,l.inbox,l.etc]:
            p.mkdir(parents=True)
        (self.old/"bot/shop/assets/a.png").write_bytes(b"sample")
        (self.old/"VERSION").write_text(OLD)
        l.point(l.current,self.old)
        l.point(l.live,self.store)
        self.db=self.store/backup.DB
        asyncio.run(Database(self.db).initialize(12))
        self.meta,self.raw=package()

    def test_publication_archive(self):
        from bot.manager import activate
        from bot.exchange import sha
        import sqlite3
        Database(self.db)._transaction(activate,"12")
        p=self.store/"publication"
        (p/"assets").mkdir(parents=True)
        img=(Path("bot/shop/assets/background_1.png")).read_bytes()
        key="hm_"+sha(img)[:24]+".png"
        (p/"assets"/key).write_bytes(img)
        pending=b'{"hold":"synthetic-test"}'
        (p/"pending.json").write_bytes(pending)
        snap=backup.snapshot(self.l,"manual",NOW)
        self.assertEqual((snap/"pending.json").read_bytes(),pending)
        self.assertEqual((snap/"assets"/key).read_bytes(),img)
        backup.restore_test(snap)
        with backup.database(snap/backup.DB) as c:
            self.assertEqual(c.execute("SELECT count(*) FROM content_history").fetchone()[0],1)
        (snap/"pending.json").write_bytes(b"bad")
        with self.assertRaises(Exception):backup.verify(snap)

    def keys(self):
        private=self.root/"sign.pem"
        openssl("genpkey","-algorithm","ED25519","-out",private)
        openssl("pkey","-in",private,"-pubout","-out",self.l.key)
        raw=json.dumps(self.meta).encode()
        (self.root/"input").write_bytes(raw)
        openssl("pkeyutl","-sign","-rawin","-inkey",private,"-in",self.root/"input","-out",self.root/"sig")
        return raw,(self.root/"sig").read_bytes()

    def test_signed_metadata(self):
        raw,sig=self.keys()
        self.assertEqual(release.verify(raw,sig,self.l.key,NEW),self.meta)
        with self.assertRaises(Fault):
            release.verify(raw+b" ",sig,self.l.key,NEW)
        with self.assertRaises(Fault):
            release.verify(raw,sig[::-1],self.l.key,NEW)
        with self.assertRaises(Fault):
            release.verify(raw,sig,self.l.key,OLD)
        self.keys()
        with self.assertRaises(Fault):
            release.verify(raw,sig,self.l.key,NEW)

    def test_discovery(self):
        self.l.repo.write_text("org/repo")
        raw,sig=self.keys()
        releases=json.dumps([dict(tag_name=NEW,prerelease=True,draft=False)]).encode()
        with patch("ops.github.fetch",side_effect=[releases,releases,raw,sig,self.raw]):
            self.assertEqual(discover(self.l,"stable",OLD),(None,None))
            meta,download=discover(self.l,"beta",OLD)
            self.assertEqual(meta,self.meta)
            self.assertEqual(download(),self.raw)

    def test_reject_checksum(self):
        with self.assertRaisesRegex(Fault,"checksum"):
            update.apply(self.l,self.meta,self.raw+b"x",NOW)
        self.assertFalse(self.l.journal.exists())

    def test_reject_archive(self):
        for name,mode in (("../escape",stat.S_IFREG),("/tmp/test",stat.S_IFREG),("bot/x.py",stat.S_IFLNK),
                          ("bot/../x.py",stat.S_IFREG),("bot/CON:ads.py",stat.S_IFREG),
                          ("bot/app.py",stat.S_IFIFO),(".env",stat.S_IFREG)):
            meta,raw=package((name,mode))
            with self.assertRaises(Fault):
                release.unpack(raw,meta,self.l.releases/NEW)
            self.assertFalse((self.l.releases/NEW).exists())

    def test_allowlist(self):
        for name in (".env","backups/a.db","bot/db.sqlite3","bot/logs/server.log","secrets.pem","data/profile.png"):
            self.assertFalse(release.allowed(name))

    def test_online_backup(self):
        with closing(sqlite3.connect(self.db)) as c:
            c.execute("INSERT INTO users(guild_id,user_id) VALUES('12','456')")
            c.commit()
            c.execute("INSERT INTO users(guild_id,user_id) VALUES('12','789')")
            folder=backup.snapshot(self.l,"regular",NOW)
            self.assertEqual(backup.restore_test(folder),OLD)
            with backup.database(folder/backup.DB) as dest:
                self.assertEqual(dest.execute("SELECT user_id FROM users").fetchall(),[("456",)])
            c.rollback()
        self.assertFalse((folder/".env").exists())
        self.assertTrue((folder/"assets/a.png").exists())
        with self.assertRaisesRegex(Fault,"restore-exists"):
            backup.clone(folder/backup.DB,self.db)

    def test_tampered_backup(self):
        folder=backup.snapshot(self.l,"regular",NOW)
        (folder/backup.DB).write_bytes(b"damaged")
        with self.assertRaisesRegex(Fault,"backup-hash"):
            backup.restore_test(folder)
        self.assertEqual(backup.integrity(self.db),"12")

    def test_retention(self):
        for n in range(16):
            backup.snapshot(self.l,"regular",NOW+n*86400)
        special=backup.snapshot(self.l,"final",NOW)
        backup.prune(self.l)
        self.assertTrue(special.exists())
        self.assertGreaterEqual(len(list(self.l.backups.iterdir())),15)

    def test_long_schedule(self):
        slots=[NOW+i*21600 for i in range(4*730)]
        kept=backup.keep(slots)
        self.assertTrue(set(slots[-4:])<=kept)
        self.assertLessEqual(len(kept),38)
        self.assertEqual(len({time.strftime("%Y-%m",time.gmtime(t+32400)) for t in kept}),12)
        cfg=dict(preferences(self.l),channel="beta",auto=True,start=1380,end=60)
        count=sum(eligible(cfg,NEW,NOW+i*3600) for i in range(730*24))
        self.assertEqual(count,1460)

    def test_manual_schedule(self):
        cfg=preferences(self.l)
        self.assertFalse(eligible(cfg,"v0.1.0",NOW))
        self.assertFalse(eligible(dict(cfg,auto=True),NEW,NOW))
        cfg.update(channel="beta",when=NOW,approved=NEW)
        self.assertFalse(eligible(cfg,NEW,NOW-1))
        self.assertTrue(eligible(cfg,NEW,NOW))
        self.assertFalse(eligible(cfg,"v0.1.0",NOW))
        self.assertGreater(version("v0.1.0"),version(NEW))
        with self.assertRaises(Fault):
            version("v1.2.3;foo")

    def test_config_conflict(self):
        old=preferences(self.l)
        commit(self.l,old,dict(old,notify=False))
        with self.assertRaises(Fault):
            commit(self.l,old,old)
        save(self.l.settings,dict(old,command="x"))
        with self.assertRaises(Fault):
            preferences(self.l)

    def test_lock(self):
        with lock(self.l.control/"operation.lock"):
            with self.assertRaisesRegex(Fault,"busy"):
                with lock(self.l.control/"operation.lock"):
                    self.fail()

    def test_disk_full(self):
        with patch("ops.common.shutil.disk_usage",return_value=Obj(free=0)):
            with self.assertRaisesRegex(Fault,"disk-low"):
                update.apply(self.l,self.meta,self.raw,NOW)
        self.assertEqual(self.l.target(self.l.current),self.old)

    def stage(self,fault=""):
        def handshake(l,txn,phase):
            save(l.journal,dict(txn,phase=phase))
            if phase=="probe" and fault=="power":
                raise KeyboardInterrupt()
            if phase=="probe" and fault in ("health","startup"):
                raise Fault(fault)
        def migrate(app,dest,guild):
            with closing(sqlite3.connect(dest/backup.DB)) as c:
                c.execute("CREATE TABLE new_version(id INTEGER)")
                c.commit()
            if fault=="migration":
                raise Fault(fault)
        with patch("ops.update.smoke"),patch("ops.update.handshake",side_effect=handshake),patch("ops.update.migrate",side_effect=migrate),patch(
                "ops.update.prepare",side_effect=Fault(fault) if fault=="dependencies" else None):
            update.apply(self.l,self.meta,self.raw,NOW)

    def test_switch(self):
        self.stage()
        self.assertEqual(self.l.target(self.l.current).name,NEW)
        self.assertNotEqual(self.l.target(self.l.live),self.store)
        self.assertTrue(self.db.exists())
        self.assertFalse(self.l.journal.exists())
        self.assertEqual(read(self.l.status)["history"][0][1],"committed")
        with self.assertRaisesRegex(Fault,"downgrade"):
            update.apply(self.l,self.meta,self.raw,NOW)

    def test_rollback(self):
        for fault in ("dependencies","migration","startup","health"):
            with self.subTest(fault=fault),self.assertRaisesRegex(Fault,fault):
                self.stage(fault)
            self.assertFalse(self.l.journal.exists())
            self.assertEqual(self.l.target(self.l.live),self.store)
            self.assertEqual(self.l.target(self.l.current),self.old)
            with backup.database(self.db) as c:
                self.assertFalse(c.execute("SELECT 1 FROM sqlite_master WHERE name='new_version'").fetchall())

    def test_power_loss(self):
        with self.assertRaises(KeyboardInterrupt):
            self.stage("power")
        self.assertTrue(self.l.journal.exists())
        with patch("ops.update.handshake"):
            update.recover(self.l)
            update.recover(self.l)
        self.assertEqual(self.l.target(self.l.live),self.store)
        self.assertFalse(self.l.journal.exists())

    def test_fail_closed(self):
        with self.assertRaises(KeyboardInterrupt):
            self.stage("power")
        self.db.unlink()
        with patch("ops.update.handshake"),self.assertRaises(Fault):
            update.recover(self.l)
        self.assertTrue(self.l.journal.exists())

    def test_service_isolation(self):
        for suffix,user in (("","discordbot"),("-backup","discordupdate"),("-update","discordupdate")):
            unit=(ROOT/"deploy"/("discord-bot"+suffix+".service")).read_text()
            for k in ("User="+user,"NoNewPrivileges=yes","ProtectSystem=strict","CapabilityBoundingSet="):
                self.assertIn(k,unit)
            self.assertEqual("bot.env" in unit,not suffix)
            self.assertNotIn("sudo",unit)
        for name in ("backup","update"):
            timer=(ROOT/f"deploy/discord-bot-{name}.timer").read_text()
            self.assertIn("Persistent=true",timer)
            self.assertIn("Asia/Tokyo",timer)

    def test_failure_precedes_stop(self):
        save(self.l.settings,dict(preferences(self.l),channel="beta",approved=NEW))
        with patch("ops.github.discover",return_value=(self.meta,Mock(side_effect=OSError))),patch("ops.update.handshake") as stop:
            with self.assertRaises(OSError):
                update.tick(self.l,NOW)
            stop.assert_not_called()
        self.assertEqual(self.l.target(self.l.current),self.old)

    def test_update_manual_only(self):
        save(self.l.settings,dict(preferences(self.l),channel="beta"))
        download=Mock(return_value=self.raw)
        with patch("ops.github.discover",return_value=(self.meta,download)),patch("ops.update.apply") as apply:
            update.tick(self.l,NOW)
            download.assert_not_called()
            cfg=preferences(self.l)
            commit(self.l,cfg,dict(cfg,approved=NEW))
            update.tick(self.l,NOW+1)
            update.tick(self.l,NOW+2)
            apply.assert_called_once()
            download.assert_called_once()

    def test_supervisor_release(self):
        from ops.supervisor import supervise
        proc=Mock(returncode=1)
        proc.poll.return_value=1
        with patch("ops.supervisor.signal.signal"),patch("ops.supervisor.start",return_value=proc),patch(
                "ops.supervisor.shutil.disk_usage",return_value=Obj(free=2**35)),patch("ops.supervisor.time.sleep"):
            self.assertEqual(supervise(self.l),1)
        self.assertEqual(read(self.l.inbox/"incidents.json")[0][1],"exit 1")

    def test_supervisor_maintenance(self):
        from ops.supervisor import supervise
        save(self.l.journal,dict(nonce="challenge",phase="stop"))
        with patch("ops.supervisor.signal.signal"),patch("ops.supervisor.start") as start,patch(
                "ops.supervisor.shutil.disk_usage",return_value=Obj(free=2**35)),patch(
                "ops.supervisor.time.sleep",side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                supervise(self.l)
            start.assert_not_called()
        self.assertEqual(read(self.l.inbox/"reply.json"),dict(nonce="challenge",ok=True))

    def test_manager_ui(self):
        from bot.operations import dashboard
        from unittest.mock import AsyncMock
        async def run():
            save(self.l.status,dict(latest=NEW))
            save(self.l.settings,dict(preferences(self.l),channel="beta"))
            i=Obj(client=Obj(config=Obj(name="test",guild_id=12)),user=Obj(id=13),guild_id=12,
                  permissions=Obj(administrator=True),response=AsyncMock(),edit_original_response=AsyncMock())
            i.guild=GuildStub(id=12,owner_id=i.user.id,get_member=lambda _:None)
            i.response.is_done=lambda:False
            with patch.dict(os.environ,BOT_OPERATIONS=str(self.l.state)),patch("bot.operations.VERSION",OLD):
                await dashboard(i)
                view=i.edit_original_response.await_args.kwargs["view"]
                self.assertTrue(view.admin)
                self.assertLessEqual(len(view.to_components()),5)
                request=next(b for b in view.children if getattr(b,"label","")=="更新要求・予約")
                await request.callback(i)
                form=i.response.send_modal.await_args.args[0]
                await form.on_submit(i)
                confirm=i.edit_original_response.await_args.kwargs["view"]
                i.guild.owner_id = 99999
                await confirm.children[1].callback(i)
                self.assertFalse(preferences(self.l)["approved"])
                i.guild.owner_id = i.user.id
                await confirm.children[1].callback(i)
                self.assertEqual(preferences(self.l)["approved"],NEW)
        asyncio.run(run())

    def test_secret_exclusion(self):
        secret=os.urandom(24).hex()
        (self.l.etc/"bot.env").write_text("DISCORD_TOKEN="+secret)
        with patch.dict(os.environ,DISCORD_TOKEN=secret):
            path=backup.snapshot(self.l,"regular",NOW)
        for f in path.rglob("*"):
            if f.is_file():
                self.assertNotIn(secret.encode(),f.read_bytes())


