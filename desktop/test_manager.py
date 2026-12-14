import os
os.environ["QT_QPA_PLATFORM"]="offscreen"
import json,unittest,tempfile,hashlib
from pathlib import Path
from zipfile import ZipFile
from copy import deepcopy
from PIL import Image
from bot.content import BASE,decode,encode
from workspace import Workspace,cost,ASSETS,digest
from manager import QApplication,Manager,Editor,Bulk,theme,Qt
from PySide6.QtCore import QItemSelectionModel,QMimeData,QUrl,QPointF
from PySide6.QtGui import QDropEvent

app=QApplication.instance() or QApplication([])
theme(app)

class Local(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.ws=Workspace(self.root)
    def asset(self,name="in.png",mode="RGBA"):
        p=self.root/name
        Image.new(mode,(1100,550),(20,100,200,120) if mode=="RGBA" else "red").save(p)
        return p
    def test_ops_export_json(self):
        export=self.root/'from_tool.json'
        export.write_text(json.dumps(BASE,indent=2,ensure_ascii=False),encoding='utf8')
        self.ws.load(export)
        self.assertEqual(self.ws.base,BASE)
        self.assertEqual(self.ws.data['revision'],BASE['revision']+1)

    def test_39_immutable(self):
        self.assertEqual(len(self.ws.items),39)
        self.assertEqual(self.ws.data["revision"],2)
        self.assertEqual(self.ws.base_hash,digest(encode(BASE)))
        self.assertEqual(decode(self.ws.compile())["items"],BASE["items"])
        self.assertFalse(list(self.ws.changes()))
    def test_valid_change_and_history(self):
        self.ws.edit({"gem_01":{"price":1100}})
        self.ws.edit({"gem_01":{"discount":20}})
        self.assertEqual(cost(self.ws.get("gem_01")),880)
        other=Workspace(self.root)
        self.assertEqual(other.data,self.ws.data)
        other.load(sorted(other.history.glob("*.json"))[-1])
        self.assertEqual(cost(other.get("gem_01")),1100)
    def test_reject_missing_reference(self):
        doc=deepcopy(self.ws.data);doc["items"].pop()
        with self.assertRaises(ValueError):self.ws.compile(doc)
    def test_protect_identity(self):
        for k,v in (("category","theme"),("code","gem_99"),("asset","../file"),("shop","limited")):
            with self.assertRaises(ValueError):self.ws.edit({"gem_01":{k:v}})
    def test_duplicate(self):
        with self.assertRaises(ValueError):self.ws.edit({},self.ws.items[0])
    def test_generated_id(self):
        with self.assertRaises(ValueError):self.ws.edit({},dict(self.ws.items[0],code="s202611_a0"))
    def test_keep_rollback(self):
        before=self.ws.current.read_bytes()
        with self.assertRaises(ValueError):self.ws.edit({"gem_01":{"price":550},"gem_02":{"discount":99}})
        self.assertEqual(self.ws.current.read_bytes(),before)
        self.assertEqual(self.ws.items,BASE["items"])
    def test_daily_minimum(self):
        with self.assertRaisesRegex(ValueError,"日替わり"):self.ws.edit({x["code"]:{"selling":False} for x in self.ws.items if x["shop"]=="daily"})
    def test_drop_pool(self):
        with self.assertRaisesRegex(ValueError,"抽選対象"):self.ws.edit({x["code"]:{"droppable":False} for x in self.ws.items if x["rarity"]==1})
    def test_limited(self):
        self.ws.edit({"ascend":{"selling":False,"price":20000}})
        self.assertEqual(decode(self.ws.compile())["events"],BASE["events"])
        with self.assertRaises(ValueError):self.ws.edit({"ascend":{"shop":"regular"}})
    def test_unsupported(self):
        doc=deepcopy(self.ws.data);doc["growth"]["curves"]["1"][0]+=1
        with self.assertRaises(ValueError):self.ws.compile(doc)
    def test_secret(self):
        for secret in ("DISCORD_"+"TOKEN=example","-----BEGIN "+"PRIVATE KEY-----","x"*24+"."+"x"*6+"."+"x"*30):
            with self.assertRaises(ValueError):self.ws.edit({"gem_01":{"description":secret}})
            self.assertNotIn(secret,self.ws.current.read_text(encoding="utf8"))
    def test_picture_types(self):
        for name in ("a.png","b.jpg","c.webp"):
            key=self.ws.register(self.asset(name,"RGB" if name.endswith(".jpg") else "RGBA"),512)
            with Image.open(self.ws.assets/(key+".png")) as im:
                self.assertEqual(im.size,(512,256))
                if not name.endswith(".jpg"):self.assertEqual(im.getpixel((0,0))[3],120)
    def test_bad_picture(self):
        f=self.root/"bad.png";f.write_bytes(b"not a png")
        with self.assertRaises(ValueError):self.ws.register(f)
        a=Image.new("RGBA",(20,20),"green")
        a.save(f,save_all=True,append_images=[Image.new("RGBA",(20,20),"blue")])
        with self.assertRaises(ValueError):self.ws.register(f)
    def test_asset_replacement(self):
        key=self.ws.register(self.asset())
        self.assertFalse(self.ws.refs(key))
        self.ws.edit({"gem_02":{"asset":key}})
        self.assertEqual(self.ws.refs(key),["gem_02"])
        (self.ws.assets/(key+".png")).write_bytes(b"broken")
        with self.assertRaises(ValueError):self.ws.export(self.root/"bad.zip")
    def test_export(self):
        key=self.ws.register(self.asset())
        self.ws.register(self.asset("unused.jpg","RGB"))
        self.ws.edit({"background_1":{"asset":key,"price":1300}})
        path=self.root/"draft.zip"
        h=self.ws.export(path)
        self.assertEqual(digest(path.read_bytes()),h)
        with ZipFile(path) as z:
            self.assertEqual(len(z.namelist()),5)
            meta=json.loads(z.read("review/manifest.json"))
            self.assertEqual(meta["base_sha256"],self.ws.base_hash)
            self.assertEqual(z.read("docs/hibiki_next.csv"),self.ws.compile())
            for n,h in meta["sha256"].items():self.assertEqual(digest(z.read(n)),h)
        with self.assertRaises(ValueError):self.ws.export(path)
    def test_revision_advance(self):
        self.ws.edit({"gem_01":{"price":1120}})
        f=self.root/"candidate.csv";f.write_bytes(self.ws.compile())
        self.ws.load(f)
        self.assertEqual(self.ws.base["revision"],2)
        self.assertEqual(self.ws.data["revision"],3)
        self.assertFalse(list(self.ws.changes()))
    def test_untrusted_draft(self):
        content=json.loads(self.ws.current.read_bytes());content["draft"]["items"][1]["price"]=5
        f=self.root/"bad.json";f.write_text(json.dumps(content),encoding="utf8")
        with self.assertRaises(ValueError):self.ws.load(f)
        self.assertEqual(self.ws.items,BASE["items"])
    def test_empty(self):
        with self.assertRaises(ValueError):self.ws.export(self.root/"empty.zip")

class GUI(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.ws=Workspace(Path(tmp.name));self.w=Manager(self.ws)
        self.w.show();app.processEvents();self.addCleanup(self.w.close)
    def test_navigation(self):
        for n,b in enumerate(self.w.links):
            b.click();app.processEvents()
            self.assertEqual(self.w.title.text(),self.w.pages[n])
        self.assertEqual(self.w.gallery.count(),39)
    def test_search(self):
        self.w.search.setText("gem_")
        self.assertEqual(self.w.grid.rowCount(),18)
        self.w.rare.setCurrentIndex(1);self.assertEqual(self.w.grid.rowCount(),3)
        self.w.search.setText("zzzz");self.assertFalse(self.w.clone.isEnabled())
    def test_shop(self):
        self.w.go(1);self.assertEqual(self.w.grid.rowCount(),27)
        self.w.tabs.setCurrentIndex(2);self.assertEqual(self.w.grid.rowCount(),12)
        self.w.tabs.setCurrentIndex(3);self.assertEqual(self.w.grid.rowCount(),3)
        self.w.sale.click();self.w.tabs.setCurrentIndex(4)
        self.assertEqual(self.w.grid.rowCount(),1)
    def test_sort(self):
        self.w.sort.setCurrentIndex(2)
        self.assertEqual(self.w.codes(),["gem_01"])
    def test_editor(self):
        d=Editor(self.w,self.ws.items[0])
        self.assertFalse(d.f["category"].isEnabled());self.assertTrue(d.f["code"].isReadOnly())
        d.f["price"].setValue(5)
        self.assertFalse(d.check());self.assertFalse(d.save_btn.isEnabled())
        d.f["price"].setValue(1600)
        d.apply();self.assertEqual(self.ws.items[0]["price"],1600)
        self.w.go(3);self.assertEqual(self.w.diffs.rowCount(),1)
        self.assertTrue(self.w.out.isEnabled());self.assertIn("1,600",self.w.notice.toPlainText())
    def test_add_and_duplicate(self):
        d=Editor(self.w)
        d.f["code"].setText("new01");d.f["name"].setText("新星");d.f["description"].setPlainText("説明")
        d.apply()
        self.assertEqual(self.ws.get("new01")["name"],"新星")
        d=Editor(self.w,self.ws.get("new01"),True)
        self.assertFalse(d.check());d.f["code"].setText("new02");d.apply()
        self.assertEqual(len(self.ws.items),41)
    def test_bulk(self):
        self.w.grid.selectionModel().select(self.w.grid.model().index(1,0),QItemSelectionModel.SelectionFlag.Select|QItemSelectionModel.SelectionFlag.Rows)
        self.assertTrue(self.w.bulk.isEnabled())
        d=Bulk(self.w,self.w.codes());d.widgets["discount"].setValue(12);d.apply()
        self.assertEqual([x["discount"] for x in self.ws.items[:3]],[12,12,0])
    def test_drop(self):
        from manager import Drop
        path=self.ws.root/"sample.png";Image.new("RGBA",(96,64),"orange").save(path)
        self.w.go(2);mime=QMimeData();mime.setUrls([QUrl.fromLocalFile(str(path))])
        event=QDropEvent(QPointF(2,2),Qt.DropAction.CopyAction,mime,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier)
        self.w.stack.currentWidget().findChild(Drop).dropEvent(event)
        self.w.unused.setChecked(True);self.assertEqual(self.w.gallery.count(),1)
    def test_restore(self):
        self.ws.edit({"gem_01":{"discount":10}})
        self.w.go(4);self.assertEqual(self.w.records.rowCount(),1)
        self.assertTrue(self.w.revert.isEnabled())

