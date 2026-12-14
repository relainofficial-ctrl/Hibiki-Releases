import asyncio,unittest,json
from ops.reset_lab import Lab,KEEP,CLEAR,fingerprint,backup,G,T
from maintenance.renewal import plan,consume,state

class Maintenance(unittest.TestCase):
    def setUp(self):
        self.lab=lab=Lab()
        self.addCleanup(lab.tmp.cleanup)
        asyncio.run(lab.build())
        lab.preview()
        self.db=lab.copy
        self.path=lab.copy.path
        self.out=lab.root/'review'
        self.key=plan(self.path,G,self.out)
    def test_approval_scope(self):
        with self.assertRaises(ValueError):consume(self.path,G,self.out,"bad")
        consume(self.path,G,self.out,self.key)
        with self.assertRaises(ValueError):consume(self.path,G,self.out,self.key)
        with self.assertRaises(ValueError):plan(self.path,G,self.lab.root/'another')
        asyncio.run(self.lab.restart())
        self.assertTrue(all(self.lab.before[k]==self.lab.after[k] for k in KEEP-{"diagnostic_history"}))
        self.assertEqual(self.db._transaction(lambda c:c.execute("SELECT message FROM permanent_panels").fetchone()[0]),"42")
    def test_failure_rollback(self):
        old=self.db._transaction(state)
        with self.assertRaises(RuntimeError):consume(self.path,G,self.out,self.key,fail=True)
        self.assertEqual(old,self.db._transaction(state))
        with self.assertRaises(FileExistsError):consume(self.path,G,self.out,self.key)
    def test_drift(self):
        self.db._transaction(lambda c:c.execute("UPDATE users SET compact=1"))
        with self.assertRaises(ValueError):consume(self.path,G,self.out,self.key)
    def test_tamper(self):
        (self.out/"before.db").write_bytes(b"bad")
        with self.assertRaises(ValueError):consume(self.path,G,self.out,self.key)
    def test_pending(self):
        (self.path.parent/"publication").mkdir()
        (self.path.parent/"publication/pending.json").write_bytes(b"{}")
        with self.assertRaises(ValueError):consume(self.path,G,self.out,self.key)

