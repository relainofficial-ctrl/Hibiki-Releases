import os,tempfile,unittest,time
from pathlib import Path
from unittest.mock import patch,Mock
from zipfile import ZipFile
from io import BytesIO
from test_manager import app,Workspace,Manager
from batch23 import adjust,series
from packages import manager_info,signed,entries
from home23 import request
from connection import execute

class Update23(unittest.TestCase):
    def setUp(self):
        td=tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.root=Path(td.name)
        self.ws=Workspace(self.root)
    def test_series(self):
        doc=series(self.ws,"background_1","test01,海,1200\ntest02,森,1300")
        self.ws.replace(doc)
        self.assertEqual(len(self.ws.items),41)
        with self.assertRaises(ValueError):series(self.ws,"background_1","test03,風,1300\ntest01,空,1250")
        self.assertEqual(len(self.ws.items),41)
    def test_bulk(self):
        weights=[5900,2600,1000,400,90,10]
        d=adjust(self.ws,[10]*6,weights)
        self.assertEqual(d["items"][0]["price"],1100)
        self.assertEqual(self.ws.items[0]["price"],1000)
        with self.assertRaises(ValueError):adjust(self.ws,[10]*6,[0]*6)
    def test_bad_key(self):
        with self.assertRaises(ValueError):signed(b"{}",b"x"*64)
    def test_product_and_downgrade(self):
        with patch("packages.signed",return_value=dict(product="HibikiManager",version="0.7.0",archive="HibikiManager-v0.7.0-windows-x64.zip")):
            with self.assertRaises(ValueError):manager_info(b"",b"",b"")
    def test_paths(self):
        for n in ["../evil","a\\b","drive:name","folder/con.txt","file."]:
            with ZipFile(BytesIO(),"w") as z:
                z.writestr(n,b"x")
                with self.assertRaises(ValueError):entries(z,100)
    def test_home(self):
        w=Manager(self.ws);self.addCleanup(w.close)
        w.go(8);w.home.timer.stop()
        w.link.p=dict(host="demo.invalid")
        r=dict(guild="12",version="v0.1.0-beta.16",online=True,revision=3,digest="a"*64,pending=False)
        w.home.expect(r,r["digest"],3,r["version"])
        w.home.active(dict(r,digest="b"*64))
        self.assertTrue(w.home.receipt.exists())
        w.home.active(r)
        self.assertFalse(w.home.receipt.exists())
    def test_auth(self):
        key=self.root/"key.pub"
        key.write_text("ssh-ed25519 fake")
        with patch("connection.subprocess.CREATE_NO_WINDOW",0,create=True),patch.dict(os.environ,SystemRoot=str(self.root)),patch("connection.subprocess.run",return_value=Mock(returncode=0,stdout=b"ssh-ed25519 another\n")) as exe:
            with self.assertRaisesRegex(ValueError,"未登録"):execute("ssh",["-i",str(key)],b"")
            self.assertEqual(exe.call_count,1)
    def test_pending(self):
        r=dict(guild="12",version="v0.1.0-beta.16",online=True,revision=3,digest="a"*64,pending=True,pending_hash="b"*64)
        state=dict(guild="12",busy=False,seq=2)
        body=request(r,state,"restart")["body"]
        self.assertEqual(body["hash"],r["pending_hash"])
        self.assertEqual(body["seq"],3)
        with self.assertRaises(ValueError):request(r,state,"backup")
        with self.assertRaises(ValueError):request(r,dict(state,busy=True),"restart")
