import base64,hashlib,os,tempfile,unittest,time
from pathlib import Path
from unittest.mock import patch
from operations import transfer,command,BLOCK
from secure_copy import save,restore,decrypt


class LocalBackup(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.folder=Path(t.name)
        self.file=self.folder/"保全.hbk"
        self.key=os.urandom(16).hex()
        self.data=b"hibiki-private-record"*120000
        self.sha=hashlib.sha256(self.data).hexdigest()
        self.s=dict(guild="12",nonce="a"*48,archive=self.sha,size=len(self.data),digest="1"*64)

    def test_encrypted_roundtrip(self):
        receipt=save(self.file,self.key,[self.data],self.sha)
        self.assertNotIn(b"hibiki-private-record",self.file.read_bytes())
        self.assertEqual(receipt,hashlib.sha256(self.file.read_bytes()).hexdigest())
        self.assertEqual(decrypt(self.file,self.key),self.sha)
        with self.assertRaises(ValueError):decrypt(self.file,"wrong-password")
        out=self.folder/"restore.zip"
        restore(self.file,self.key,out)
        self.assertEqual(self.data,out.read_bytes())
        with self.assertRaises(ValueError):save(self.file,self.key,[b"new"],self.sha)

    def test_tamper(self):
        save(self.file,self.key,[self.data],self.sha)
        self.file.write_bytes(self.file.read_bytes()[:-1])
        with self.assertRaises(ValueError):decrypt(self.file,self.key)

    def test_disconnect(self):
        with patch("operations.call",side_effect=ConnectionError):
            with self.assertRaises(ConnectionError):transfer({},self.s,self.file,self.key,lambda n:None)
        self.assertFalse(list(self.folder.iterdir()))

    def test_transfer(self):
        def capture(p,r):
            b=r["body"]
            self.assertNotIn(self.key,str(r))
            if b["action"]=="saved":
                self.assertEqual(b["proof"],hashlib.sha256(self.s["nonce"].encode()+self.data).hexdigest())
                return {"stage":"saved"}
            i=b["index"]*BLOCK
            return {"data":base64.b64encode(self.data[i:i+BLOCK]).decode()}
        with patch("operations.call",capture):
            self.assertEqual(transfer({},self.s,self.file,self.key,lambda n:None)["stage"],"saved")
        self.assertEqual(decrypt(self.file,self.key),self.sha)
