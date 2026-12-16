import os,tempfile
os.environ['QT_QPA_PLATFORM']='windows'
from manager import QApplication,Manager,Workspace,theme,Editor
from PySide6.QtGui import QFontMetrics,QFontDatabase
app=QApplication([])
theme(app)
assert app.platformName()=='windows'
with tempfile.TemporaryDirectory() as td:
    w=Manager(Workspace(td))
    for i in range(9):
        w.go(i)
        app.processEvents()
        assert not w.grab().isNull()
    ed=Editor(w,w.ws.items[0])
    assert not ed.grab().isNull()
    assert all(QFontMetrics(w.title.font()).inFont(x) for x in '画像素材編集')
    print('PASS Qt Windows platform, native font glyphs, 9 hidden views + editor render')
