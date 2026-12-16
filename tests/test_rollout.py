import json, sqlite3, tempfile, time, unittest
from unittest.mock import patch, Mock
from pathlib import Path
from ops.rollout import Worker, Layout, authorize, guard, fingerprint, Fault, DB, save

class Rollout(unittest.TestCase):
    def setUp(self):
        d=tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.l=l=Layout(Path(d.name).resolve())
        self.store=s=l.stores/"store"
        (s/"publication").mkdir(parents=True)
        (s/"maintenance21").mkdir()
        l.control.mkdir()
        self.tag="v0.1.0-beta.15"
        (l.releases/self.tag).mkdir(parents=True)
        l.target=lambda link:s if link==l.live else l.releases/self.tag
        c=sqlite3.connect(s/DB)
        c.executescript("create table guild_settings(guild_id text);insert into guild_settings values('12');create table content_history(guild text,revision int,digest text);")
        c.execute("insert into content_history values('12',3,?)",("a"*64,))
        c.commit()
        c.close()
        save(s/"maintenance21/state.json",dict(stage="running",guild="12"))
        self.w=Worker(l)
        self.b=b=dict(approval="hibiki-rollout-v1",seq=1,stamp=int(time.time()),guild="12",revision=3,digest="a"*64,
                      kind="backup",source=self.tag,target=self.tag,hash="")
        self.req=dict(op="rollout",body=b,signature="test",files=[])
    def wait(self):
        for _ in range(250):
            if not self.w.state["busy"]:return
            time.sleep(.02)
        self.fail("worker")
    def test_denied(self):
        for change in [dict(guild="99"),dict(seq=0),dict(kind="shell"),dict(cmd="other"),dict(stamp=0)]:
            with self.assertRaises(Fault):self.w.handle(dict(self.req,body=dict(self.b,**change)))
        with patch("ops.rollout.subprocess.run",return_value=Mock(returncode=1)):
            with self.assertRaisesRegex(Fault,"approval"):self.w.handle(self.req)
    def test_disconnect_replay(self):
        with patch("ops.rollout.subprocess.run",return_value=Mock(returncode=0)),patch("ops.rollout.snapshot",return_value=Path("example")),patch("ops.rollout.restore_test",return_value=self.tag):
            self.w.handle(self.req)
            self.wait()
            w=Worker(self.l)
            self.assertEqual(w.handle(dict(op="rollout_status"))["stage"],"done")
            with self.assertRaisesRegex(Fault,"stale"):w.handle(self.req)
    def test_interrupted(self):
        self.w.put(busy=True,seq=1)
        self.assertEqual(Worker(self.l).state["stage"],"interrupted")
    def test_restore_failure(self):
        with patch("ops.rollout.authorize",return_value=None),patch("ops.rollout.snapshot",return_value=Path("example")),patch("ops.rollout.restore_test",side_effect=Fault("restore")):
            self.w.handle(self.req)
            self.wait()
            self.assertEqual(self.w.state["error"],"restore")
    def test_conflicts(self):
        with self.assertRaisesRegex(Fault,"content"):guard(self.l,dict(self.b,revision=4))
        (self.store/"publication/pending.json").touch()
        with self.assertRaisesRegex(Fault,"pending"):guard(self.l,self.b)
        save(self.store/"maintenance21/state.json",dict(stage="hold",guild="12"))
        with self.assertRaisesRegex(Fault,"maintenance"):guard(self.l,self.b)
    def test_fingerprint(self):
        path=self.store/DB
        before=fingerprint(path)
        c=sqlite3.connect(path)
        c.execute("update content_history set revision=4")
        c.commit()
        c.close()
        self.assertNotEqual(before,fingerprint(path))
    def test_restart(self):
        from ops.rollout import sha
        p=self.store/"publication/pending.json"
        p.write_bytes(b"pending")
        self.b.update(kind="restart",hash=sha(b"pending"))
        with patch("ops.rollout.subprocess.run",return_value=Mock(returncode=0)),patch("ops.rollout.snapshot",return_value=Path("final")),patch("ops.rollout.restore_test",return_value=self.tag),patch("ops.rollout.update.handshake") as stop,patch("ops.rollout.update.finish") as resume:
            self.w.handle(self.req)
            self.wait()
            stop.assert_called_once()
            resume.assert_called_once()
            self.assertEqual(self.w.state["stage"],"done")
