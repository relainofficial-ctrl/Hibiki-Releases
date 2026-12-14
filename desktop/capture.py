from manager import *
import tempfile
app=QApplication([])
theme(app)
out=Path(sys.argv[1] if len(sys.argv)>1 else 'MANAGER_SCREENSHOTS')
out.mkdir(parents=True,exist_ok=True)
def snap(w,key):
    w.show();app.processEvents();app.processEvents()
    pm=w.grab()
    if not pm.save(str(out/(key+'.png'))): raise IOError(key)


with tempfile.TemporaryDirectory() as td:
    ws=Workspace(td)
    w=Manager(ws)
    snap(w,'01-items')
    dlg=Editor(w,ws.items[0]);snap(dlg,'02-edit');dlg.close()
    w.go(1);snap(w,'03-shop');w.tabs.setCurrentIndex(3);snap(w,'04-limited')
    w.go(2);snap(w,'05-images')
    ws.save()
    ws.edit({'background_1':{'price':1280},'gem_01':{'discount':10},'frame_2':{'selling':False}})
    w.go(3);snap(w,'06-review')
    w.go(4);snap(w,'07-history')
    w.go(0);w.resize(1060,670);snap(w,'08-small')
    b=Bulk(w,['gem_01','gem_04']);b.widgets['discount'].setValue(15);snap(b,'09-bulk')
    b.close()
    w.resize(1320,830);w.go(5)
    for i,name in enumerate(("growth","drops","missions","titles","ranking","events","season","ui")):
        w.forms.tabs.setCurrentIndex(i)
        snap(w,str(10+i)+"-"+name)
    w.go(6);snap(w,"18-disconnected")
    w.link.address.setText("検証用データ　・　接続見本")
    w.link.received(dict(online=True,version="v0.1.0-beta.13",revision=1,digest=ws.base_hash,history=[],pending=False,rejected=False,definition=ws.base))
    snap(w,"19-publish-sample")
    from atelier import add
    add(ws,"2027-01");w.go(0)
    for i,term in enumerate(("outfit","background","collection","season")):
        w.search.setText("voyage_"+term);snap(w,str(20+i)+"-"+term)
    w.go(2);w.gallery.scrollToBottom();snap(w,"24-gallery")
    w.close()

