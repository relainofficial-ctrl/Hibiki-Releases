import tempfile,unittest,base64,os,json
from pathlib import Path
from copy import deepcopy
from unittest.mock import patch
from test_manager import app,Manager,Workspace,BASE
from connection import profile,call,recover,adopt
from bot.exchange import raw,fingerprint,restart,delta,proposal,NS
from studio19 import TABS

class DesktopLink(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup)
        self.root=Path(t.name);self.ws=Workspace(self.root)
        self.w=Manager(self.ws);self.addCleanup(self.w.close)
        self.w.warn=lambda e:self.fail(str(e))
        self.w.go(5);self.f=self.w.forms
        def pub():
            return "ssh-ed25519 "+base64.b64encode(b"\0\0\0\x0bssh-ed25519\0\0\0\x20"+os.urandom(32)).decode()
        self.p=dict(host="demo.invalid",port=22,guild="12",host_key=pub(),access_key=pub(),approval_key=pub())
        self.file=self.root/'profile.json'
        self.file.write_bytes(raw(self.p))
    def info(self,d):
        return dict(online=True,version="beta.13",guild="12",revision=d["revision"],definition=d,
                    assets={},digest=fingerprint(d),history=[[1,fingerprint(BASE),"time"]],pending=False,rejected=False)
    def test_all_tabs(self):
        for i in range(len(TABS)):
            self.f.tabs.setCurrentIndex(i)
            self.f.save()
            self.assertEqual(self.ws.data,dict(BASE,revision=2),TABS[i])
    def test_curve(self):
        self.f.fields[4][2].setValue(80000);self.f.save()
        self.assertEqual(self.ws.data["growth"]["curves"]["3"],[80000,75])
        self.assertTrue(restart(BASE,self.ws.data))
    def test_event_period(self):
        self.f.tabs.setCurrentIndex(5);self.f.schedule.setCurrentIndex(1)
        code=self.f.product.currentData()
        self.f.save()
        self.assertIn(code,self.ws.data["events"])
        self.assertEqual(self.ws.get(code)["shop"],"limited")
        self.assertFalse(restart(BASE,self.ws.data))
        self.f.schedule.setCurrentIndex(2);self.f.save()
        self.assertNotIn(code,self.ws.data["events"])
    def test_section_restore(self):
        self.ws.edit({"background_1":{"price":3200}})
        remote=deepcopy(self.ws.data)
        remote["drops"]["cap"]=5
        self.w.link.received(self.info(remote))
        self.assertFalse(self.w.link.send.isEnabled())
        adopt(self.ws,self.info(remote))
        recover(self.ws,self.info(BASE),"items","background_1")
        self.assertEqual(self.ws.items[0]["price"],1000)
        self.assertEqual(self.ws.data["drops"]["cap"],5)
        self.assertEqual(self.ws.data['revision'],3)
        self.w.link.received(self.info(remote))
        self.assertTrue(self.w.link.send.isEnabled())
        self.assertTrue(self.w.link.compare.isEnabled())
    def test_transport_policy(self):
        p=profile(self.file)
        self.ws.edit({"gem_01":{"discount":5}})
        b=proposal("12",BASE,self.ws.data,self.ws.assets)
        def fake(tool,args,data):
            if tool=="ssh-keygen":
                self.assertEqual(Path(args[args.index('-f')+1]).read_text().strip(),self.p["approval_key"])
                self.assertEqual(args[-1],NS)
                return b"dummy"
            self.assertEqual(args[-2:],["hibiki-link@demo.invalid",NS])
            self.assertIn("StrictHostKeyChecking=yes",args)
            self.assertIn("IdentitiesOnly=yes",args)
            self.assertEqual(json.loads(data)["body"],b)
            return raw(dict(ok={"state":"applied"}))
        with patch('connection.execute',side_effect=fake):
            self.assertEqual(call(p,dict(op="publish",body=b))["state"],"applied")
    def test_invalid_config(self):
        for patch_ in [dict(host="-bad"),dict(key="foo"),dict(port=0),dict(approval_key=self.p["access_key"])]:
            self.file.write_bytes(raw(dict(self.p,**patch_)))
            with self.assertRaises(ValueError):profile(self.file)
    def test_mismatched_guild(self):
        with patch("connection.execute",return_value=raw(dict(ok={"guild":"13"}))):
            with self.assertRaises(ValueError):call(self.p,dict(op="status"))
    def test_publication_pending(self):
        self.ws.edit({"gem_01":{"discount":5}})
        self.w.link.received(dict(self.info(BASE),pending=True))
        self.assertFalse(self.w.link.send.isEnabled())
        self.w.link.received(self.info(BASE))
        self.assertTrue(self.w.link.send.isEnabled())
        self.w.link.received(self.info(deepcopy(self.ws.data)))
        self.assertEqual(self.ws.base["revision"],2)
        self.assertEqual(self.ws.data["revision"],3)
        self.assertFalse(self.w.link.send.isEnabled())

