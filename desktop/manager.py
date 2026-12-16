"""Hibiki Manager 0.7.0"""
import sys
if __name__=="__main__":sys.modules["manager"]=sys.modules[__name__]
import sys, os, tempfile, re
from pathlib import Path
from PySide6.QtWidgets import (QApplication,QMainWindow,QWidget,QFrame,QLabel,QPushButton,
    QHBoxLayout,QVBoxLayout,QGridLayout,QStackedWidget,QLineEdit,QComboBox,QSpinBox,QCheckBox,
    QTableWidget,QTableWidgetItem,QHeaderView,QAbstractItemView,QListWidget,QListWidgetItem,
    QDialog,QFileDialog,QMessageBox,QPlainTextEdit,QScrollArea,QSplitter,QSizePolicy,QTabBar)
from PySide6.QtGui import QFont,QPixmap,QIcon,QPainter,QColor,QPen,QBrush,QImage,QPainterPath
from PySide6.QtCore import Qt,QSize,QTimer,QLockFile,QStandardPaths,QPointF,QRectF
from workspace import Workspace, FIELDS, cost, display, state, digest, encode, stamp, model

A=Qt.AlignmentFlag
USER=Qt.ItemDataRole.UserRole
MAIN="#6354CE"
STYLE="""
* {font-family:'Yu Gothic UI'; font-size:14px; color:#26334a; outline:0}
QMainWindow,QDialog,QWidget#page {background:#f5f7fb}
QWidget#side,QFrame#card,QWidget#sheet {background:white}
QFrame#card {border:1px solid #e2e7f0;border-radius:14px}
QWidget#side {border-right:1px solid #e5e9f1}
QLabel {background:transparent;border:0}
QLabel#brand {font-size:19px;font-weight:700; color:#202944}
QLabel#title {font-size:25px;font-weight:700; color:#19243e}
QLabel#sub {font-size:17px;font-weight:700}
QLabel#caption {color:#68758b;font-size:13px}
QLabel#small {font-size:12px;color:#68758b}
QLabel#ok {color:#16745e;background:#e2f6ed;padding:5px 10px;border-radius:10px;font-weight:600}
QLabel#tag {color:#5849b2;background:#eeeaff;padding:4px 9px;border-radius:9px;font-weight:600}
QLabel#bad {color:#b33243;background:#fff0ee;padding:6px;border-radius:7px}
QPushButton {background:#fff;border:1px solid #dae0ed;border-radius:8px;padding:8px 14px;font-weight:600}
QPushButton:hover {background:#f0f2fc;border-color:#b3b8ed}
QPushButton#primary {background:#6052cf;border-color:#6052cf;color:white}
QPushButton#primary:hover {background:#493bbe}
QPushButton#nav {border:0;text-align:left;padding:8px 10px;color:#43506a;font-weight:600}
QPushButton#nav:checked {background:#eeecff;color:#5544be}
QPushButton#quiet {background:transparent;border:0;color:#574ab9;padding:5px}
QPushButton:disabled,QPushButton#primary:disabled {color:#969eb0;background:#eef1f6;border-color:#eef1f6}
QPushButton:focus {border:1px solid #9285f5}
QComboBox,QSpinBox,QLineEdit,QPlainTextEdit {background:#fff;border:1px solid #dbe2ed;border-radius:8px;padding:7px;selection-background-color:#6656d0}
QLineEdit:focus,QPlainTextEdit:focus,QComboBox:focus,QSpinBox:focus {border:1px solid #7868e5}
QComboBox::drop-down {border:none;width:20px}
QComboBox:disabled,QLineEdit:read-only {background:#f0f2f7;color:#69748b}
QTableWidget,QListWidget,QScrollArea {background:white;border:0;selection-background-color:#edeaff;selection-color:#312b68}
QTableWidget::item {padding:6px;border-bottom:1px solid #edf0f6}
QTableWidget::item:selected {color:#372d7e;background:#eeecff}
QTableWidget::item:hover {background:#f4f5ff}
QHeaderView::section {background:#f6f8fb;border:0;color:#58647c;padding:9px;font-weight:600;font-size:13px}
QCheckBox {spacing:7px}
QScrollBar:vertical {background:#f4f6fb;width:10px;border-radius:5px}
QScrollBar::handle:vertical {background:#ccd4e4;border-radius:5px;min-height:30px}
QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical {height:0}
QFrame#preview {background:#222b42;border-radius:12px}
QFrame#preview QLabel {color:#f9fbff}
QTabBar::tab {padding:9px 16px;color:#54637a;border-bottom:2px solid #e4e8f0}
QTabBar::tab:selected {color:#5844c9;border-bottom:3px solid #6354CE;font-weight:bold}
QSplitter::handle {background:transparent}
"""
def guidance(e):
    if isinstance(e,PermissionError):
        return "保存先に書き込めません。ファイルを閉じ、書込み可能なフォルダーを選んでください。"
    if isinstance(e,OSError):
        return "ファイルの読書きに失敗しました。保存先と空き容量を確認してください。"
    if isinstance(e,UnicodeError):
        return "文字コードを読み取れません。UTF-8 で保存したファイルを選択してください。"
    if not isinstance(e,ValueError):
        return "処理に失敗しました。下書きを再読込し、変更履歴を確認してください。"
    message=str(e)[:280]
    advice={"curve slope":"必要XPを増やすか初期係数を下げてください。",
            "published curve":"公開済み曲線は変更できません。育成・経済から新しい曲線を保存してください。",
            "rate conflict":"活動単価が競合しています。Bot側の設定と採用版を照合してください。",
            "stale revision":"基準版が古いため、採用版を再取得してから編集してください。",
            "BOT_UNAVAILABLE":"Botが応答しません。運用管理から状態を再取得してください。"}
    return advice.get(message,message or "入力内容を確認してください。")

def label(text="",kind="",wrap=False):
    w=QLabel(text);w.setTextFormat(Qt.TextFormat.PlainText);w.setObjectName(kind);w.setWordWrap(wrap)
    return w

def button(text,fn,kind=""):
    b=QPushButton(text);b.setObjectName(kind);b.setCursor(Qt.CursorShape.PointingHandCursor)
    b.clicked.connect(lambda:fn());b.setAutoDefault(False)
    return b

def combo(opts):
    c=QComboBox()
    for k,v in opts.items(): c.addItem(v,k)
    return c

def box(vertical=True,name="card",margin=18,gap=12):
    w=QFrame();w.setObjectName(name)
    l=(QVBoxLayout if vertical else QHBoxLayout)(w)
    l.setContentsMargins(margin,margin,margin,margin);l.setSpacing(gap)
    return w,l

def horizontal(*items):
    l=QHBoxLayout();l.setSpacing(9)
    for w in items:
        if w is None:l.addStretch()
        else:l.addWidget(w)
    return l

def table(cols):
    t=QTableWidget(0,len(cols))
    t.setHorizontalHeaderLabels(cols);t.verticalHeader().hide()
    t.horizontalHeader().setDefaultAlignment(A.AlignLeft|A.AlignVCenter)
    t.setShowGrid(False);t.setAlternatingRowColors(False);t.setWordWrap(False)
    t.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    t.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    t.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
    t.verticalHeader().setDefaultSectionSize(52)
    return t

def cell(text,color="",ident=None):
    item=QTableWidgetItem(str(text));item.setToolTip(str(text));item.setData(USER,ident)
    if color:item.setForeground(QColor(color))
    return item

def artwork(path,w,h):
    orig=QPixmap(str(path))
    out=QPixmap(w,h);out.fill(Qt.GlobalColor.transparent)
    painter=QPainter(out);painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    clip=QPainterPath();clip.addRoundedRect(QRectF(0,0,w,h),7,7);painter.setClipPath(clip)
    painter.fillRect(0,0,w,h,QColor("#24324b"))
    if not orig.isNull():
        scaled=orig.scaled(w,h,Qt.AspectRatioMode.KeepAspectRatio,Qt.TransformationMode.SmoothTransformation)
        painter.drawPixmap((w-scaled.width())//2,(h-scaled.height())//2,scaled)
    painter.end()
    return out

def mark(name):
    pm=QPixmap(96,96);pm.fill(Qt.GlobalColor.transparent)
    p=QPainter(pm);p.setRenderHint(QPainter.RenderHint.Antialiasing);p.scale(4,4)
    pen=QPen(QColor("#5c60a7"),1.65,Qt.PenStyle.SolidLine,Qt.PenCapStyle.RoundCap,Qt.PenJoinStyle.RoundJoin);p.setPen(pen)
    if name=="logo":
        p.setPen(Qt.PenStyle.NoPen);p.setBrush(QColor(MAIN));p.drawRoundedRect(0,0,24,24,7,7)
        for n,v in enumerate((6,12,8,16,6)):
            p.setBrush(QColor("#b7fff1" if n==3 else "#ffffff"))
            p.drawRoundedRect(QRectF(4+n*3.5,12-v/2,2.1,v),1,1)
    if name=="items":
        for x in (3,13):
            for y in (3,13):p.drawRoundedRect(x,y,8,8,2,2)
    if name=="shop":
        p.drawRoundedRect(4,7,16,14,3,3);p.drawArc(8,3,8,10,0,180*16)
    if name=="image":
        p.drawRoundedRect(2,3,20,18,3,3);p.drawEllipse(6,7,3,3)
        p.drawPolyline([QPointF(3,18),QPointF(8,13),QPointF(11,16),QPointF(16,10),QPointF(22,17)])
    if name=="change":
        p.drawRoundedRect(5,2,14,20,3,3)
        for y in (7,12,17):p.drawLine(9,y,15,y)
    if name=="history":
        p.drawEllipse(3,3,18,18);p.drawLine(12,7,12,12);p.drawLine(12,12,16,14)
    p.end();return QIcon(pm)

def path_for(ws,key):
    return ws.assets/(key+".png") if re.fullmatch("[a-z0-9_-]{1,32}",key or "") else Path()

def boost(w):
    w.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Preferred)
    return w

def price(x):
    return f"{cost(x):,} C" if x["shop"]!="none" else "非売品"

class Preview(QFrame):
    def __init__(self,ws):
        super().__init__();self.ws=ws;self.setObjectName("preview")
        l=QVBoxLayout(self);l.setContentsMargins(14,14,14,14);l.setSpacing(7)
        self.pic=label();self.pic.setAlignment(A.AlignCenter)
        self.title=boost(label("","sub"));self.tier=label();self.cost=label()
        l.addWidget(self.pic)
        l.addWidget(self.title)
        l.addLayout(horizontal(self.tier,None,self.cost))
    def show_row(self,x):
        size=min(236,max(180,self.width()-30))
        self.pic.setPixmap(artwork(path_for(self.ws,x["asset"]),size,130))
        self.title.setText(self.title.fontMetrics().elidedText(x["icon"]+"  "+x["name"],Qt.TextElideMode.ElideRight,size));self.title.setToolTip(x["name"])
        self.pic.setToolTip(x["description"])
        self.tier.setText(model.RARITY_JA[x["rarity"]]+(f'  −{x["discount"]}%' if x["discount"] else ""))
        self.tier.setStyleSheet(f'color:#{model.COLORS[x["rarity"]]:06x};')
        self.cost.setText(price(x));self.cost.setStyleSheet("font-size:18px;font-weight:bold;color:#93ead8")

class Drop(QPushButton):
    def __init__(self,fn):
        super().__init__("＋  画像を選択・ドロップ")
        self.setStyleSheet("border:1px dashed #a89deb;background:#f2f1ff;color:#5646b8;padding:11px")
        self.setAcceptDrops(True);self.fn=fn;self.setAutoDefault(False)
        self.clicked.connect(self.open)
    def open(self):
        names,_=QFileDialog.getOpenFileNames(self,"素材を登録","","画像 (*.png *.jpg *.jpeg *.webp)")
        if names:self.fn(names)
    def dragEnterEvent(self,e):
        if e.mimeData().hasUrls() and all(u.isLocalFile() for u in e.mimeData().urls()):e.acceptProposedAction()
    def dropEvent(self,e):
        self.fn([u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()]);e.acceptProposedAction()

def number(high,low=0):
    w=QSpinBox();w.setRange(low,high);w.setGroupSeparatorShown(True);return w

def value(w):
    if isinstance(w,QComboBox):return w.currentData()
    if isinstance(w,QSpinBox):return w.value()
    if isinstance(w,QCheckBox):return w.isChecked()
    if isinstance(w,QPlainTextEdit):return w.toPlainText()
    return w.text().strip()

class Editor(QDialog):
    def __init__(self,parent,row=None,copying=False):
        super().__init__(parent)
        self.ws=parent.ws
        self.create=not row or copying
        self.old=row;self.setWindowTitle("Hibiki Manager")
        self.resize(860,762);self.setMinimumSize(790,560)
        root=QVBoxLayout(self);root.setContentsMargins(22,18,22,16)
        root.addWidget(label("複製して作成" if copying else "新規アイテム" if not row else "アイテム編集","title"))
        pane=QHBoxLayout();root.addLayout(pane,1)
        scroll=QScrollArea();scroll.setWidgetResizable(True);pane.addWidget(scroll,1)
        sheet=QWidget();sheet.setObjectName("sheet");scroll.setWidget(sheet)
        form=QGridLayout(sheet);form.setContentsMargins(16,14,16,14);form.setHorizontalSpacing(12);form.setVerticalSpacing(6)
        side,l=box();side.setFixedWidth(280);pane.addWidget(side)
        l.addWidget(label("Discord 表示見本","caption"))
        self.preview=Preview(self.ws);l.addWidget(self.preview)
        x=dict(row or dict(code="",name="",icon="◇",description="",category="collection",rarity=0,
                     shop="regular",asset="gem_01",price=1000,discount=0,salvage=20,level=1,prestige=0,
                     selling=True,recyclable=True,droppable=False,retired=False))
        if copying:
            x.update(code="",name=x["name"]+"（複製）",retired=False)
            if x["shop"]=="limited":
                x["shop"]="regular"
                if x["category"]=="season":x["category"]="collection"
        types={k:v for k,v in model.CATEGORIES.items() if k!="role" and (k!="season" or not self.create)}
        limited=not self.create and x["code"] in self.ws.data["events"]
        shops={k:v for k,v in model.SHOPS.items() if k!="limited" or limited}
        self.f=dict(code=QLineEdit(),name=QLineEdit(),description=QPlainTextEdit(),icon=QLineEdit(),
                 category=combo(types),rarity=combo(dict(enumerate(model.RARITY_JA))),price=number(10**8,1),
                 salvage=number(10**8),discount=number(99),level=number(100,1),prestige=number(10**6),
                 shop=combo(shops),asset=combo({s:s for s in self.ws.images()}))
        for k in ["selling","recyclable","droppable","retired"]:self.f[k]=QCheckBox(FIELDS[k])
        for k,w in self.f.items():
            if isinstance(w,QComboBox):w.setCurrentIndex(w.findData(x[k]))
            elif isinstance(w,QSpinBox):w.setValue(x[k])
            elif isinstance(w,QCheckBox):w.setChecked(x[k])
            elif isinstance(w,QPlainTextEdit):w.setPlainText(x[k]);w.setFixedHeight(64)
            else:w.setText(x[k])
        self.f["code"].setReadOnly(not self.create);self.f["code"].setPlaceholderText("半角英小文字・数字・_・-")
        self.f["category"].setEnabled(self.create);self.f["shop"].setEnabled(not limited)
        for i,(k,k2) in enumerate([("name","code"),("description",None),("category","rarity"),("shop","icon"),("price","discount"),("salvage","level"),("prestige",None)]):
            for j,key in enumerate((k,k2)):
                if not key:continue
                form.addWidget(label(dict(code="アイテム ID",price="価格（C）",discount="割引率（%）",salvage="分解価格（C）").get(key,FIELDS.get(key)),"caption"),i*2,j)
                form.addWidget(self.f[key],i*2+1,j,1,2 if key=="description" else 1)
        for j,key in enumerate(("selling","droppable","recyclable","retired")):
            form.addWidget(self.f[key],14+j//2,j%2)
        form.setColumnStretch(0,1);form.setColumnStretch(1,1);form.setRowStretch(16,1)
        l.addWidget(label("画像素材","caption"));l.addWidget(self.f["asset"])
        self.edge=combo({n:f"長辺 {n} px まで" for n in [1200,960,512,1600]})
        l.addWidget(self.edge);l.addWidget(Drop(self.import_image))
        self.meta=label("","caption",True);l.addWidget(self.meta)
        if limited:l.addWidget(label("販売期間は既存の限定設定を維持","caption",True))
        l.addStretch()
        self.save_btn=button("作成する" if self.create else "下書きを保存",self.apply,"primary")
        self.msg=label("","bad",True);root.addLayout(horizontal(self.msg,None,button("取り消す",self.reject),self.save_btn))
        self.timer=QTimer(self);self.timer.setSingleShot(True);self.timer.timeout.connect(self.check)
        for w in self.f.values():
            sig=(w.currentIndexChanged if isinstance(w,QComboBox) else w.valueChanged if isinstance(w,QSpinBox)
                 else w.toggled if isinstance(w,QCheckBox) else w.textChanged)
            sig.connect(self.dirty)
        self.check()

    def dirty(self):
        self.save_btn.setEnabled(False);self.timer.start(160)

    def import_image(self,paths):
        try:
            if len(paths)!=1:raise ValueError("1枚ずつ選択してください。")
            key=self.ws.register(paths[0],self.edge.currentData())
            w=self.f["asset"]
            if w.findData(key)<0:w.addItem(key,key)
            w.setCurrentIndex(w.findData(key))
        except Exception as e:QMessageBox.warning(self,"画像登録",str(e))

    def check(self,commit=False):
        try:
            x={k:value(w) for k,w in self.f.items()}
            self.preview.show_row(x)
            self.meta.setText(f'割引後  {cost(x):,} C　・　{state(x)}')
            if not x["code"]:raise ValueError("新しいアイテム ID を入力してください。")
            if self.create:self.ws.edit({},x,commit)
            else:self.ws.edit({x["code"]:{k:x[k] for k in FIELDS}},commit=commit)
        except Exception as e:
            self.msg.setText(guidance(e)[:180]);self.msg.show();self.save_btn.setEnabled(False);return False
        self.msg.hide();self.save_btn.setEnabled(True);self.result_code=x["code"]
        return True

    def apply(self):
        if self.check(True):self.accept()


class Bulk(QDialog):
    def __init__(self,parent,codes):
        super().__init__(parent);self.ws=parent.ws;self.codes=codes
        self.setWindowTitle("一括編集" if len(codes)>1 else "商品設定");self.resize(510,340)
        l=QVBoxLayout(self);l.setContentsMargins(22,22,22,22);l.setSpacing(13)
        l.addWidget(label(f"{len(codes)} 件を一括編集" if len(codes)>1 else "商品設定","title"))
        self.fields=combo({k:FIELDS[k] for k in ("discount","price","salvage","selling","recyclable","droppable","retired","level","prestige","rarity","shop")})
        self.fields.addItem("価格を増減（%）","percent")
        self.val=QStackedWidget()
        self.widgets={}
        for k in [self.fields.itemData(i) for i in range(self.fields.count())]:
            if k=="percent":w=number(100,-90);w.setSuffix(" %")
            elif k=="shop":w=combo({s:v for s,v in model.SHOPS.items() if s!="limited"})
            elif k=="rarity":w=combo(dict(enumerate(model.RARITY_JA)))
            elif k in ("selling","recyclable","droppable","retired"):w=combo({True:"有効",False:"無効"})
            else:w=number(dict(discount=99,level=100,prestige=10**6).get(k,10**8),int(k in ("price","level")))
            self.widgets[k]=w;self.val.addWidget(w)
            (w.currentIndexChanged if isinstance(w,QComboBox) else w.valueChanged).connect(self.update_diff)
        self.preview=QPlainTextEdit();self.preview.setReadOnly(True)
        self.fields.currentIndexChanged.connect(self.val.setCurrentIndex)
        self.fields.currentIndexChanged.connect(self.update_diff)
        l.addLayout(horizontal(self.fields,self.val));l.addWidget(self.preview)
        l.addLayout(horizontal(None,button("取り消す",self.reject),button("下書きを保存",self.apply,"primary")))
        self.update_diff()
    def update_diff(self):
        k=self.fields.currentData();v=value(self.widgets[k])
        if k=="percent":
            self.patches={c:{"price":(self.ws.get(c)["price"]*(100+v)+50)//100} for c in self.codes}
            self.preview.setPlainText("\n".join(f'{self.ws.get(c)["name"]}　{self.ws.get(c)["price"]:,} → {p["price"]:,} C' for c,p in self.patches.items()))
            return
        self.patches={code:{k:v} for code in self.codes}
        self.preview.setPlainText("\n".join(f'{self.ws.get(c)["name"]}　{display(k,self.ws.get(c)[k])} → {display(k,v)}' for c in self.codes))
    def apply(self):
        try:self.ws.edit(self.patches)
        except Exception as e:QMessageBox.warning(self,"変更できません",guidance(e));return
        self.accept()

class Manager(QMainWindow):
    pages=["アイテム","ショップ","画像素材","変更と出力","保存履歴","コンテンツ設定","接続・公開","運用管理","ホーム"]
    def __init__(self,ws):
        super().__init__();self.ws=ws;self.setWindowTitle("Hibiki Manager");self.setWindowIcon(mark("logo"))
        self.resize(1320,830);self.setMinimumSize(1060,680)
        shell,l=box(False,"page",0,0);self.setCentralWidget(shell)
        side,self.nav=box(True,"side",15,7);side.setFixedWidth(191);l.addWidget(side)
        badge=label();badge.setPixmap(mark("logo").pixmap(36,36))
        names=QVBoxLayout();names.setSpacing(0);names.addWidget(label("Hibiki","brand"));names.addWidget(label("Manager","caption"))
        h=horizontal(badge);h.addLayout(names);h.addStretch();self.nav.addLayout(h)
        self.nav.addSpacing(4);self.nav.addWidget(label("  コンテンツ","small"))
        self.links=[None]*len(self.pages)
        for i in (8,0,1,2,5,3,4,6,7):
            s=self.pages[i]
            if i==3:self.nav.addSpacing(4);self.nav.addWidget(label("  更新管理","small"))
            b=button("  "+s,lambda n=i:self.go(n),"nav")
            b.setIcon(mark(["items","shop","image","change","history","change","shop","history","logo"][i]));b.setIconSize(QSize(20,20))
            b.setCheckable(True);self.nav.addWidget(b);self.links[i]=b
        self.nav.addStretch()
        self.bundle=button("星の航路 ＋50",self.import_set)
        self.nav.addWidget(self.bundle)
        self.nav.addWidget(button("定義を読み込む",self.import_file,"quiet"))
        self.nav.addWidget(button("保存先を開く",lambda:os.startfile(str(self.ws.root)),"quiet"))
        self.nav.addSpacing(4)
        content,layout=box(True,"page",23,17);l.addWidget(content,1)
        self.title=label("","title");self.num=label("","tag");self.valid=label("","ok")
        self.save_top=button("下書きを保存",self.save)
        layout.addLayout(horizontal(self.title,self.num,None,self.valid,self.save_top))
        self.stack=QStackedWidget();layout.addWidget(self.stack,1)
        self.info=label("","caption")
        self.diff_link=button("変更を確認",lambda:self.go(3),"quiet")
        layout.addLayout(horizontal(self.info,None,self.diff_link))
        self.build_items();self.build_gallery();self.build_review();self.build_history()
        from studio19 import Forms,Link
        self.forms=Forms(self);self.link=Link(self)
        self.stack.addWidget(self.forms);self.stack.addWidget(self.link)
        from operations import Operations
        self.ops=Operations(self);self.stack.addWidget(self.ops)
        from home23 import Home
        self.home=Home(self);self.stack.addWidget(self.home)
        self.idx=-1;self.go(0)
        if ws.error:QTimer.singleShot(100,lambda:QMessageBox.warning(self,"下書き",ws.error))
    def import_set(self):
        from atelier import add
        from datetime import datetime
        from bot.activity.model import JST
        now=datetime.now(JST)
        month=f"{now.year+(now.month==12)}-{now.month%12+1:02}"
        prompt=f"新作50件を下書きに追加します。限定5件の販売月は {month}（日本時間）です。"
        if QMessageBox.question(self,"星の航路",prompt)!=QMessageBox.StandardButton.Yes:return
        try:add(self.ws,month)
        except Exception as e:return self.warn(e)
        self.go(0);self.search.setText("voyage_")
    def closeEvent(self,event):
        if self.link.job or self.ops.job:event.ignore()
        else:super().closeEvent(event)

    def resizeEvent(self,event):
        super().resizeEvent(event)
        if hasattr(self,"grid"):
            self.grid.setColumnHidden(1,self.width()<1170)

    def build_items(self):
        page,l=box(True,"page",0)
        self.stack.addWidget(page)
        self.search=QLineEdit();self.search.setPlaceholderText("名前・ID で検索");self.search.setClearButtonEnabled(True)
        self.cat=combo({None:"すべての分類",**{k:v for k,v in model.CATEGORIES.items() if k!="role"}})
        self.rare=combo({None:"全レアリティ",**dict(enumerate(model.RARITY_JA))})
        self.sort=combo({"base":"登録順","name":"名前順","price":"価格の安い順","high":"価格の高い順","rarity":"レアリティ順"})
        self.add_btn=button("＋  新規作成",lambda:self.editor("new"),"primary")
        from batch23 import batch
        self.series=button("一括作成",lambda:batch(self,self.idx==1))
        self.bulk=button("一括編集",self.batch)
        self.tabs=QTabBar();self.tabs.setExpanding(False);self.tabs.setDrawBase(False)
        for s in ("すべて","常設","日替わり","期間限定","販売停止"):self.tabs.addTab(s)
        l.addWidget(self.tabs)
        l.addLayout(horizontal(self.search,self.cat,self.rare,self.sort,self.series,self.bulk,self.add_btn))
        split=QSplitter();split.setHandleWidth(14);l.addWidget(split,1)
        panel,pl=box(margin=9,gap=3);split.addWidget(panel)
        self.grid=table(["アイテム","分類","レアリティ","価格","店舗"])
        self.grid.setIconSize(QSize(50,39));self.grid.verticalHeader().setDefaultSectionSize(63)
        self.grid.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        head=self.grid.horizontalHeader()
        for i,width in [(1,103),(2,101),(3,96),(4,91)]:
            head.setSectionResizeMode(i,QHeaderView.ResizeMode.Fixed);head.resizeSection(i,width)
        head.setMinimumSectionSize(89)
        self.grid.setMinimumWidth(535)
        self.grid.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        pl.addWidget(self.grid)
        self.grid.itemSelectionChanged.connect(self.selected)
        self.grid.itemDoubleClicked.connect(lambda item:self.pricing() if item.column()==3 else self.editor("edit"))
        self.grid.setToolTip("価格をダブルクリックで価格変更。その他の列で詳細編集。")
        pane,d=box(margin=16,gap=10);pane.setFixedWidth(278);split.addWidget(pane)
        split.setCollapsible(0,False);split.setCollapsible(1,False)
        self.preview_type=label("Discord 表示見本","caption")
        self.status=label("","tag")
        d.addLayout(horizontal(self.preview_type,None,self.status))
        self.preview=Preview(self.ws);d.addWidget(self.preview)
        self.preview.pic.setCursor(Qt.CursorShape.PointingHandCursor)
        self.preview.pic.setToolTip("クリックで拡大")
        self.preview.pic.mousePressEvent=lambda _:self.zoom()
        self.id_text=label("","small");self.id_text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        d.addWidget(self.id_text)
        self.detail=label("","",True);self.detail.setMaximumHeight(77);d.addWidget(self.detail)
        self.props=label("","caption",True);d.addWidget(self.props)
        d.addStretch()
        self.edit_btn=button("編集",lambda:self.editor("edit"),"primary")
        self.clone=button("複製",lambda:self.editor("copy"))
        self.sale=button("販売停止",self.toggle_sale)
        self.quick=button("価格変更",self.pricing)
        d.addLayout(horizontal(self.clone,self.edit_btn));d.addLayout(horizontal(self.quick,self.sale))
        self.search.textChanged.connect(self.refresh)
        for w in (self.cat,self.rare,self.sort,self.tabs):w.currentIndexChanged.connect(self.refresh) if w!=self.tabs else w.currentChanged.connect(self.refresh)

    def build_gallery(self):
        page,l=box();self.stack.addWidget(page)
        self.size=combo({n:f"長辺 {n} px まで" for n in [1200,960,512,1600]})
        self.unused=QCheckBox("未使用のみ")
        l.addLayout(horizontal(Drop(self.import_images),self.size,None,self.unused))
        self.gallery=QListWidget();self.gallery.setViewMode(QListWidget.ViewMode.IconMode)
        self.gallery.setMovement(QListWidget.Movement.Static);self.gallery.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.gallery.setGridSize(QSize(180,145));self.gallery.setIconSize(QSize(154,101))
        l.addWidget(self.gallery,1)
        self.refs=label("","caption",True);self.refs.setMaximumHeight(75);self.refs.setMinimumWidth(380)
        self.assign=button("使用先を選択",self.choose_target,"primary")
        l.addLayout(horizontal(self.refs,None,self.assign))
        self.gallery.currentItemChanged.connect(self.image_detail);self.unused.toggled.connect(self.show_gallery)

    def build_review(self):
        page,l=box();self.stack.addWidget(page)
        self.hash_label=label("","caption",True);self.hash_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        l.addWidget(self.hash_label)
        self.diffs=table(["アイテム","項目","変更前","変更後"]);l.addWidget(self.diffs,1)
        self.notice=QPlainTextEdit();self.notice.setReadOnly(True);self.notice.setMaximumHeight(128)
        l.addLayout(horizontal(label("更新告知文","sub"),None,button("コピー",lambda:QApplication.clipboard().setText(self.notice.toPlainText()),"quiet")))
        l.addWidget(self.notice)
        self.out=button("更新候補 ZIP を出力",self.export,"primary")
        l.addLayout(horizontal(label("オフライン候補 ・ 署名前","caption"),None,self.out))

    def build_history(self):
        page,l=box();self.stack.addWidget(page)
        self.records=table(["保存日時","基準版","変更件数","SHA-256（先頭）"])
        self.records.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        l.addWidget(self.records)
        self.revert=button("選択した版を復元",self.restore,"primary")
        l.addLayout(horizontal(label("保存前の下書きを自動保管","caption"),None,self.revert))
        self.records.itemSelectionChanged.connect(lambda:self.revert.setEnabled(bool(self.records.selectedItems())))

    def go(self,n):
        before=self.idx;self.idx=n
        self.save_top.setVisible(n not in (5,6,7,8))
        for i,b in enumerate(self.links):b.setChecked(i==n)
        self.title.setText(self.pages[n]);self.stack.setCurrentIndex(max(0,n-1))
        if n<2:
            self.tabs.setVisible(n==1)
            self.preview_type.setText("ショップ表示見本" if n else "Discord 表示見本")
            self.series.setText("価格・確率" if n else "一括作成")
            self.add_btn.setText("＋  商品追加" if n else "＋  新規作成")
            if before!=n:
                self.search.clear();self.cat.setCurrentIndex(0);self.rare.setCurrentIndex(0);self.tabs.setCurrentIndex(0)
            self.refresh()
        elif n==2:self.show_gallery()
        elif n==3:self.review()
        elif n==4:self.show_history()
        elif n==5:self.num.setText("8 分野");self.forms.draw()
        elif n==6:self.num.setText("SSH");self.link.refresh()
        elif n==8:
            self.num.setText("概要");self.home.timer.start(50)
        elif n==7:self.num.setText("保守");self.ops.fetch()
        self.summary()

    def summary(self):
        self.bundle.setVisible(not any(x["code"].startswith("voyage_") for x in self.ws.items))
        count=sum(1 for _ in self.ws.changes())
        self.diff_link.setVisible(self.idx not in (3,7,8))
        self.info.setVisible(self.idx!=8)
        self.diff_link.setText(f"変更を確認  {count} 件  →")
        self.info.setText(f'基準版  r{self.ws.base["revision"]}    /    SHA-256  {self.ws.base_hash[:12]}…')
        self.info.setToolTip(self.ws.base_hash)
        try:self.ws.compile();msg="検証済み";kind="ok"
        except Exception as e:msg="要確認";kind="bad";self.info.setText(str(e)[:76])
        self.valid.setText(msg);self.valid.setObjectName(kind)
        self.valid.style().unpolish(self.valid);self.valid.style().polish(self.valid)
    def refresh(self,*args,focus=None):
        if self.idx not in (0,1):return
        term=self.search.text().strip().casefold()
        def matches(x):
            if self.idx==1:
                tab=self.tabs.currentIndex()
                if x["shop"]=="none" or (tab==4 and x["selling"] and not x["retired"]):return False
                if tab in (1,2,3) and x["shop"]!=("regular","daily","limited")[tab-1]:return False
            return (term in (x["name"]+x["code"]).casefold() and self.cat.currentData() in (None,x["category"])
                    and self.rare.currentData() in (None,x["rarity"]))
        rows=[x for x in self.ws.items if matches(x)]
        order=self.sort.currentData()
        if order!="base":rows.sort(key=lambda x:cost(x) if order in ("price","high") else x[order],reverse=order in ("high","rarity"))
        self.num.setText(str(len(rows))+" 件")
        self.grid.blockSignals(True);self.grid.setUpdatesEnabled(False);self.grid.clearSelection()
        self.grid.setRowCount(len(rows));target=0
        for r,x in enumerate(rows):
            if x["code"]==focus:target=r
            title=cell(x["name"],ident=x["code"]);title.setToolTip(x["name"]+"  /  "+x["code"])
            title.setIcon(QIcon(artwork(path_for(self.ws,x["asset"]),50,39)))
            shop=model.SHOPS[x["shop"]] if state(x)=="販売予定" else state(x)
            for j,item in enumerate((title,cell(display("category",x["category"]),"#677288"),
                          cell(display("rarity",x["rarity"]),["#58667d","#13785b","#2465b6","#7943ac","#996307","#b33468"][x["rarity"]]),
                          cell(price(x)),cell(shop,"#b03551" if shop in ("廃止","販売停止") else "#526381"))):
                self.grid.setItem(r,j,item)
        self.grid.setUpdatesEnabled(True);self.grid.blockSignals(False)
        if rows:self.grid.selectRow(target)
        self.selected()

    def codes(self):
        return [self.grid.item(i.row(),0).data(USER) for i in self.grid.selectionModel().selectedRows()]

    def zoom(self):
        codes=self.codes()
        if len(codes)!=1:return
        x=self.ws.get(codes[0])
        dlg=QDialog(self);dlg.setWindowTitle("Discord 表示見本")
        v=QVBoxLayout(dlg)
        card,l=box(True,"preview",22,14);v.addWidget(card)
        pic=label();pic.setPixmap(artwork(path_for(self.ws,x["asset"]),620,320));l.addWidget(pic)
        for s in [x["name"]+"   /   "+model.RARITY_JA[x["rarity"]]+"   /   "+price(x),x["description"],f'Lv.{x["level"]}  ・  転生 {x["prestige"]} 回  ・  '+state(x)]:
            line=label(s,"",True);line.setStyleSheet("color:#f4f6ff;font-size:17px");line.setMaximumWidth(620);l.addWidget(line)
        v.addWidget(button("閉じる",dlg.accept));dlg.exec()
    def selected(self):
        codes=self.codes();self.bulk.setEnabled(len(codes)>1)
        self.bulk.setToolTip("Ctrl または Shift で複数行を選択")
        for b in (self.edit_btn,self.clone,self.sale,self.quick):b.setEnabled(len(codes)==1)
        self.preview.setVisible(len(codes)==1)
        if len(codes)!=1:
            self.id_text.setText(f"{len(codes)} 件選択" if codes else "該当するアイテムはありません")
            for w in (self.props,self.detail,self.status):w.clear()
            return
        x=self.ws.get(codes[0]);self.preview.show_row(x);self.status.setText(state(x))
        self.id_text.setText(x["code"]);self.detail.setText(x["description"]);self.detail.setToolTip(x["description"])
        terms=[display("shop",x["shop"]),f'Lv.{x["level"]} 以上',f'転生 {x["prestige"]} 回以上']
        lines=["  ・  ".join(terms)]
        if x["discount"]:lines.append(f'通常 {x["price"]:,} C　{ x["discount"] }% 引き')
        lines.append(("分解 "+display("salvage",x["salvage"]) if x["recyclable"] else "分解不可")+("　・　ドロップ対象" if x["droppable"] else ""))
        if x["code"] in self.ws.data["events"]: lines.append("既存の限定期間を維持")
        self.props.setText("\n".join(lines))
        self.sale.setEnabled(x["shop"]!="none" and not x["retired"])
        self.sale.setText("販売停止" if x["selling"] else "販売再開")
    def editor(self,action):
        codes=self.codes()
        if action!="new" and len(codes)!=1:return
        dlg=Editor(self,None if action=="new" else self.ws.get(codes[0]),action=="copy")
        if dlg.exec():
            if action!="edit":
                self.search.clear();self.cat.setCurrentIndex(0);self.rare.setCurrentIndex(0);self.tabs.setCurrentIndex(0)
            if self.idx==1 and self.ws.get(dlg.result_code)["shop"]=="none":self.go(0)
            self.refresh(focus=dlg.result_code);self.summary()
    def pricing(self):
        codes=self.codes()
        if len(codes)!=1:return
        dlg=Bulk(self,codes)
        dlg.fields.setCurrentIndex(dlg.fields.findData("price"))
        for k,w in dlg.widgets.items():
            if isinstance(w,QSpinBox) and k!="percent":w.setValue(self.ws.get(codes[0])[k])
        dlg.widgets["price"].selectAll()
        dlg.widgets["price"].setFocus()
        if dlg.exec():
            self.refresh(focus=codes[0]);self.summary()
    def batch(self):
        if Bulk(self,self.codes()).exec():self.go(self.idx)
    def toggle_sale(self):
        code=self.codes()[0];x=self.ws.get(code)
        try:self.ws.edit({code:{"selling":not x["selling"]}})
        except Exception as e:return self.warn(e)
        self.refresh(focus=code);self.summary()
    def warn(self,e):
        QMessageBox.warning(self,"確認してください",guidance(e))
    def save(self):
        if self.idx==5:return self.forms.save()
        try:self.ws.save()
        except Exception as e:return self.warn(e)
        self.go(self.idx);self.info.setText("下書きを保存しました　・　"+self.info.text())
    def import_file(self):
        name,_=QFileDialog.getOpenFileName(self,"基準定義または下書きを開く","","基準定義・下書き (*.csv *.json)")
        if name:self.load(name)
    def load(self,name):
        if QMessageBox.question(self,"読み込み","現在の下書きを履歴に残し、選択した内容に切り替えますか？")!=QMessageBox.StandardButton.Yes:return
        try:self.ws.load(name)
        except Exception as e:return self.warn(e)
        self.go(0)
    def import_images(self,paths):
        errors=[]
        for p in paths:
            try:self.ws.register(p,self.size.currentData())
            except Exception as e:errors.append(str(e))
        self.unused.setChecked(False);self.show_gallery()
        if errors:self.warn(ValueError("\n".join(errors)))
    def show_gallery(self):
        self.gallery.clear()
        for key in self.ws.images():
            ids=self.ws.refs(key)
            if self.unused.isChecked() and ids:continue
            name=self.ws.get(ids[0])["name"] if ids else "未使用"
            item=QListWidgetItem(QIcon(artwork(path_for(self.ws,key),154,101)),name)
            item.setToolTip(key);item.setData(USER,key);self.gallery.addItem(item)
        self.num.setText(f"{self.gallery.count()} 枚")
        self.gallery.setCurrentRow(0);self.image_detail()
    def image_detail(self):
        item=self.gallery.currentItem();self.assign.setEnabled(bool(item))
        if not item:self.refs.setText("素材なし");return
        key=item.data(USER);refs=self.ws.refs(key)
        text=key+"　・　"+("、".join(self.ws.get(c)["name"]+" ("+c+")" for c in refs) or "未使用")
        self.refs.setText(text);self.refs.setToolTip(text)
    def choose_target(self):
        key=self.gallery.currentItem().data(USER)
        dlg=QDialog(self);dlg.setWindowTitle("画像を差し替え");l=QVBoxLayout(dlg)
        picker=combo({x["code"]:x["name"]+"  /  "+x["code"] for x in self.ws.items})
        l.addWidget(picker);l.addWidget(button("このアイテムに使用",dlg.accept,"primary"))
        if dlg.exec():
            try:self.ws.edit({picker.currentData():{"asset":key}})
            except Exception as e:return self.warn(e)
            self.image_detail();self.summary()

    def review(self):
        changes=list(self.ws.changes())
        self.num.setText(f"{len(changes)} 件");self.diffs.setRowCount(0)
        for x,old,diff in changes:
            for k,b,a in diff:
                r=self.diffs.rowCount();self.diffs.insertRow(r)
                for j,t in enumerate((x["name"]+"  /  "+x["code"],k,b,a)):self.diffs.setItem(r,j,cell(t,MAIN if j==3 else ""))
        self.hash_label.setText(f'基準 r{self.ws.base["revision"]}　→　候補 r{self.ws.data["revision"]}　　 SHA-256  '+digest(encode(self.ws.data)))
        self.notice.setPlainText(self.ws.notice() if changes else "変更はありません。")
        try:self.ws.compile();self.out.setEnabled(bool(changes))
        except Exception:self.out.setEnabled(False)
    def export(self):
        name,_=QFileDialog.getSaveFileName(self,"候補を保存",str(self.ws.root/f'Hibiki-r{self.ws.data["revision"]}-{stamp()}.zip'),"ZIP (*.zip)")
        if not name:return
        try:sha=self.ws.export(name)
        except Exception as e:return self.warn(e)
        QMessageBox.information(self,"出力完了",f"更新候補を保存しました。\n{name}\n\nSHA-256\n{sha}")
    def show_history(self):
        import json
        self.records.setRowCount(0)
        for f in sorted(self.ws.history.glob("*.json"),reverse=True):
            try:
                obj=json.loads(f.read_bytes());prior={x["code"]:x for x in obj["base"]["items"]}
                count=sum(prior.get(x["code"])!=x for x in obj["draft"]["items"])
                count+=sum(obj["base"][k]!=v for k,v in obj["draft"].items() if k not in ("revision","items"))
                s=f.stem;dt=f"{s[:4]}/{s[4:6]}/{s[6:8]}  {s[9:11]}:{s[11:13]}:{s[13:15]}"
                row=(dt,"r"+str(obj["base"]["revision"]),str(count)+" 件",obj["digest"][:16])
            except Exception:continue
            r=self.records.rowCount();self.records.insertRow(r)
            for j,t in enumerate(row):self.records.setItem(r,j,cell(t,ident=str(f)))
        self.num.setText(f"{self.records.rowCount()} 件")
        self.revert.setEnabled(False)
        if self.records.rowCount():self.records.selectRow(0)
    def restore(self):
        if self.records.selectedItems():self.load(self.records.selectedItems()[0].data(USER))

def theme(app):
    from PySide6.QtGui import QFontDatabase
    if not QFontDatabase.families():
        fonts=Path(os.environ.get("SystemRoot","C:/Windows"))/"Fonts"
        for name in ("YuGothM.ttc","YuGothB.ttc","meiryo.ttc"):
            QFontDatabase.addApplicationFont(str(fonts/name))
    app.setStyle("Fusion")
    app.setStyleSheet(STYLE)

def main():
    test=sys.argv[1:]==["--self-test"]
    if test:os.environ["QT_QPA_PLATFORM"]="offscreen"
    app=QApplication([sys.argv[0]])
    theme(app)
    tmp=tempfile.TemporaryDirectory() if test else None
    root=Path(tmp.name) if test else Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.GenericDataLocation))/"HibikiManager"
    root.mkdir(exist_ok=True,parents=True)
    lock=QLockFile(str(root/"workspace.lock"))
    if not lock.tryLock(100):
        QMessageBox.information(None,"Hibiki Manager","既に起動中です。");return 1
    try:
        w=Manager(Workspace(root));w.show()
        if test:
            app.processEvents()
            if w.grid.rowCount()!=39:return 2
            from atelier import add
            add(w.ws,"2027-01")
            if len(w.ws.items)!=89:return 3
            w.ws.edit({"background_1":{"price":1200}})
            for i in range(9):w.go(i);app.processEvents()
            w.go(5);w.forms.try_plan()
            if w.forms.fields[4][2].value()!=74520:return 5
            if "転生" not in w.forms.forecast.text():return 6
            for i in range(8):w.forms.tabs.setCurrentIndex(i);app.processEvents()
            w.ws.export(root/"test.zip")
            from secure_copy import save, decrypt
            import hashlib
            probe=(root/"test.zip").read_bytes()
            secret=os.urandom(20).hex()
            save(root/"test.hbk",secret,[probe],hashlib.sha256(probe).hexdigest())
            if decrypt(root/"test.hbk",secret)!=hashlib.sha256(probe).hexdigest():return 4
            return 0
        w.go(8)
        code=app.exec()
        if getattr(w,"next_exe",None):
            import subprocess
            lock.unlock()
            subprocess.Popen([str(w.next_exe)],cwd=w.next_exe.parent,env=dict(os.environ,PYINSTALLER_RESET_ENVIRONMENT="1"))
        return code
    finally:
        lock.unlock()
        if tmp:tmp.cleanup()

if __name__=="__main__":
    sys.exit(main())

