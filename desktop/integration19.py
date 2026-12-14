"""Run from source only. Synthetic credential in a test fixture, no remote access."""
from pathlib import Path
from unittest.mock import patch
import subprocess, sys, tempfile, json, base64, os
from PIL import Image
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tests"))
from test_publish19 import Publish
from connection import call, profile, adopt, recover
from bot.exchange import raw,parse,proposal,NS
from workspace import Workspace

def other():
    return "ssh-ed25519 "+base64.b64encode(b"\0\0\0\x0bssh-ed25519\0\0\0\x20"+os.urandom(32)).decode()

def main():
    Publish.setUpClass()
    fixture=Publish("test_conflict")
    try:
        fixture.setUp()
        fixture.server.ready=lambda:True
        pub=' '.join(fixture.key.with_suffix('.pub').read_text().split()[:2])
        pf=fixture.folder/"test.json"
        pf.write_bytes(raw(dict(host="offline.invalid",port=22,guild="12",host_key=other(),access_key=other(),approval_key=pub)))
        p=profile(pf)
        def endpoint(tool,args,stdin):
            if tool=="ssh-keygen":
                assert Path(args[3]).read_text().strip()==pub
                return subprocess.run([tool,*args[:3],str(fixture.key),*args[4:]],input=stdin,capture_output=True,check=True).stdout
            assert args[-1]==NS
            # OpenSSH -G prints the effective configuration and does not connect.
            cfg=subprocess.run(["ssh","-G",*args],capture_output=True,check=True).stdout.decode().lower()
            assert 'hostkeyalias hibiki-pinned' in cfg and 'identitiesonly yes' in cfg
            return raw({"ok":fixture.server.handle(parse(stdin))})
        w=Workspace(fixture.folder/'editor')
        def read(r=0):return call(p,dict(op="read",revision=r))
        def send():return call(p,dict(op="publish",body=proposal("12",w.base,w.data,w.assets)))
        with patch('connection.execute',side_effect=endpoint):
            adopt(w,read())
            path=fixture.folder/'sample.png'
            Image.new('RGBA',(200,100),'blue').save(path)
            key=w.register(path)
            w.edit({"background_1":dict(asset=key,price=1399)})
            assert send()["state"]=="applied"
            assert send()["state"]=="already"
            w2=Workspace(fixture.folder/'second')
            adopt(w2,read())
            assert w2.photo(key)==w.photo(key)
            w=w2
            recover(w,read(1),"items","background_1")
            assert send()["state"]=="applied"
            assert read()["definition"]["items"][0]["price"]==1000
            print("PASS synthetic 1 -> 2 -> retry -> download into clean workspace -> selective recovery 3")
            print("Real local ssh -G configuration parsing and OpenSSH signing/verification. Simulated transport and agent. No remote connections.")
    finally:
        fixture.doCleanups()
        Publish.tearDownClass()

if __name__=="__main__":main()

