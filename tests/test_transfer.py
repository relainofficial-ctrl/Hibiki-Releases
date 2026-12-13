import asyncio
import tempfile
import unittest
from pathlib import Path
from bot.db import Database
from ops import transfer as t
from ops.common import Fault, lock


class Transfer(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name).resolve()
        self.source=self.root/"source"
        self.dest=self.root/"bundle"
        self.target=self.root/"target"
        db=Database(self.source/t.DB)
        asyncio.run(db.initialize(12))
        asyncio.run(db.compact(12,44,True))

    def test_rehearse(self):
        self.assertEqual(t.rehearse(self.source)["users"],1)
        self.assertFalse((self.source/"handoff.lock").exists())

    def test_active_bot_exclusion(self):
        with lock(self.source/"session.lock"), self.assertRaises(Fault):
            t.export(self.source,self.dest,True)
        self.assertFalse(self.dest.exists())

    def test_final_transfer(self):
        t.export(self.source,self.dest,True)
        self.assertTrue((self.source/"handoff.lock").exists())
        self.assertEqual(t.stage(self.dest,self.target,12,True)["users"],1)
        with self.assertRaises(FileExistsError):
            t.stage(self.dest,self.target,12,True)

    def test_rehearsal_cannot_activate(self):
        t.export(self.source,self.dest)
        with self.assertRaises(Fault):
            t.stage(self.dest,self.target,12,True)
        with self.assertRaises(Fault):
            t.stage(self.dest,self.target,99)

    def test_tampered_copy(self):
        t.export(self.source,self.dest)
        with (self.dest/t.DB).open("ab") as out:
            out.write(b"!")
        with self.assertRaises(Fault):
            t.stage(self.dest,self.target,12)

    def test_cutover_interlock(self):
        root=Path(__file__).resolve().parents[1]/"deploy"
        for unit in root.glob("*.service"):
            self.assertIn("ConditionPathExists=/etc/discord-bot/cutover-approved",unit.read_text())
        self.assertNotIn("systemctl enable",(root/"install.sh").read_text())
