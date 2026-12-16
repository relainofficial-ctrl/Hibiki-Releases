"""Content forms and the operator review screen."""
from copy import deepcopy
from datetime import datetime,timedelta
from PySide6.QtCore import QThread,Signal,QDateTime,Qt
from PySide6.QtWidgets import (QWidget,QDialog,QVBoxLayout,QGridLayout,QLineEdit,QDateTimeEdit,QFileDialog,
    QMessageBox,QTabBar,QScrollArea,QComboBox,QHeaderView,QPlainTextEdit)
from manager import label,button,combo,horizontal,box,number,value,cell,table,MAIN
from bot.exchange import LABELS,changed,delta,proposal,restart,fingerprint,require
from bot.activity.model import JST
from bot.shop.model import RARITY_JA
from connection import profile,call,adopt,recover

from PySide6.QtGui import QPainter,QPen,QColor,QPolygonF
from PySide6.QtCore import QPointF
from bot.growth.model import thresholds,UNIT
from balance import MODELS,settings,forecast,display as comparison,PLAN

TABS=["育成・経済","ドロップ","ミッション","実績・称号","ランキング","イベント","シーズン","表示設定"]
class CurveChart(QWidget):
    def __init__(self):
        super().__init__()
        self.setMinimumHeight(148)
        self.setAccessibleName("レベル別の必要累計XP")
        self.lines=[]
    def compare(self,base,after):
        self.lines=[thresholds(*p[-2:]) for p in (base,after)]
        self.update()
    def paintEvent(self,event):
        if not self.lines:return
        p=QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        try:
            xmax=self.width()-14
            floor=self.height()-27
            great=max(v[-1] for v in self.lines)
            for index in (0,24,49,74,99):
                x=14+int(index*(xmax-14)/99)
                p.setPen(QColor("#e0e8f2"))
                p.drawLine(x,30,x,floor)
                p.setPen(QColor("#455a79"))
                p.drawText(min(xmax-35,max(0,x-16)),floor+20,f"Lv.{index+1}")
            for k,line in enumerate(self.lines):
                color=QColor(["#71839d","#5646c9"][k])
                p.setPen(color)
                p.drawText(10+k*210,20,("基準" if not k else "編集後")+f"　{line[-1]//UNIT:,} XP")
                pen=QPen(color,3)
                if not k:pen.setStyle(Qt.PenStyle.DashLine)
                p.setPen(pen)
                p.drawPolyline(QPolygonF([QPointF(14+j*(xmax-14)/99,floor-(floor-33)*v/great) for j,v in enumerate(line)]))
        finally:
            p.end()


class Forms(QWidget):
    def __init__(self,owner):
        super().__init__()
        self.owner=owner
        self.ws=owner.ws
        l=QVBoxLayout(self);l.setContentsMargins(0,0,0,0)
        self.tabs=QTabBar();self.tabs.setExpanding(False)
        self.tabs.setStyleSheet('QTabBar::tab{padding:10px 9px}')
        for name in TABS:self.tabs.addTab(name)
        l.addWidget(self.tabs)
        card,layout=box();l.addWidget(card)
        self.help=label("","caption",True)
        layout.addLayout(horizontal(self.help,None,button("取り消す",self.draw),button("下書きを保存",self.save,"primary")))
        self.scroll=QScrollArea();self.scroll.setWidgetResizable(True);self.scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        layout.addWidget(self.scroll)
        self.tabs.currentChanged.connect(self.draw)

    def line(self,name,widget,hint=""):
        row=self.grid.rowCount()
        self.grid.addWidget(label(name,"",True),row,0)
        self.grid.addWidget(widget,row,1)
        self.grid.addWidget(label(hint,"caption",True),row,2)
    def field(self,name,obj,key,hint="",opts=None):
        v=obj[key]
        if type(v)is bool:opts={True:"有効",False:"無効"}
        if opts is not None:
            w=combo(opts);w.setCurrentIndex(w.findData(v))
        elif type(v)is int:
            w=number(10**9);w.setValue(v)
        else:w=QLineEdit(v)
        self.line(name,w,hint)
        self.fields.append((obj,key,w))
        return w
    def heading(self,name):
        self.grid.addWidget(label(name,"tag"),self.grid.rowCount(),0,1,3)
    def draw(self,*args):
        self.doc=d=deepcopy(self.ws.data)
        self.fields=[]
        page=QWidget();page.setStyleSheet("QWidget{background:white} QLineEdit,QSpinBox,QComboBox,QDateTimeEdit{padding:7px;border:1px solid #dbe2ed;border-radius:7px}")
        g=self.grid=QGridLayout(page);g.setHorizontalSpacing(22);g.setVerticalSpacing(10)
        for i,s in enumerate((3,5,3)):g.setColumnStretch(i,s)
        tab=self.tabs.currentIndex()
        self.help.setText(["育成速度と購買力の比較","100 基点 = 1%　　レアリティ合計 10,000 基点","報酬は次の対象期間から適用","実績の既達成記録は維持します。","指標名と一覧のカテゴリを編集","日本時間で開始・終了を指定。終了時刻を含みません。","開催中の条件を維持し、次のシーズンから適用","確認・危険操作の文言は保護されます。"][tab])
        f=self.field
        if tab==0:
            x=d["growth"]
            self.curve=list(x["curves"][str(x["current"])])
            self.mode=combo({k:f"{k}　{a}件・{b}分 / 日" for k,(a,b) in MODELS.items()})
            self.mode.setCurrentIndex(self.mode.findData("標準"))
            self.bonus=combo({True:"全報酬を受取",False:"活動のみ"})
            self.plan_btn=button("Beta.15 案を試す",self.try_plan)
            g.addLayout(horizontal(self.mode,self.bonus,self.plan_btn),0,0,1,3)
            self.forecast=label("","",True)
            self.forecast.setStyleSheet("background:#edf4ff;color:#203766;padding:11px;border-radius:8px;font-size:15px")
            g.addWidget(self.forecast,1,0,1,3)
            self.heading(f"基準 r{self.ws.base['revision']} → 編集中　・　転生は Lv.100 到達時")
            for name,obj,labels in (("活動 XP",x["xp"],("XP / 件","XP / 分")),
                                    ("活動通貨",x["coins"],("C / 件","C / 分")),
                                    ("転生条件",self.curve,("必要 XP","初期係数"))):
                row=g.rowCount()
                g.addWidget(label(name),row,0)
                for k,unit in enumerate(labels):
                    w=number(10**8 if obj is self.curve and k==0 else 100000)
                    w.setButtonSymbols(w.ButtonSymbols.NoButtons)
                    w.setValue(obj[k]);w.setSuffix("  "+unit)
                    g.addWidget(w,row,k+1)
                    self.fields.append((obj,k,w))
                    w.valueChanged.connect(self.project)
            self.mode.currentIndexChanged.connect(self.project)
            self.bonus.currentIndexChanged.connect(self.project)
            self.chart=CurveChart()
            g.addWidget(self.chart,g.rowCount(),0,1,3)
            self.project()
            self.heading("新しい曲線は新規参加・次の転生から。価格はショップで変更できます。")
        elif tab==1:
            x=d["drops"]
            f("有効化",x,"enabled")
            for k,n in zip(("message","voice","cap"),("有効メッセージ","有効VC 10分","1日の上限")):f(n,x,k,"個" if k=="cap" else "基点")
            self.heading("ドロップ後のレアリティ")
            for i,n in enumerate(RARITY_JA):f(n,x["weights"],i,"基点")
        elif tab==2:
            for k,n in zip(("check","day","week","month"),("デイリー受取","デイリー","週間","シーズン")):
                for j,u in enumerate(("XP","通貨")):f(n,d["missions"][k],j,u)
            self.heading("条件をまとめて調整")
            factor=number(300,10);factor.setValue(100);factor.setSuffix(" %")
            bases=[]
            def scale():
                for t,w in bases:w.setValue(max(1,(t*factor.value()+50)//100))
            self.line("達成条件の倍率",factor)
            self.line("基準値を変更",button("全条件に反映",scale))
            self.heading("テンプレート")
            for t in d["templates"]:
                f("名称",t,"title",t["code"]);bases.append((t["base"],f("基準値",t,"base",t["metric"])))
        elif tab==3:
            names={t["code"]:t["ja"] for t in d["titles"]}
            self.selector=combo({i:x["code"]+"  ・  "+names[x["reward"]["title"]] for i,x in enumerate(d["achievements"])})
            self.selector.setEditable(True)
            self.selector.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
            self.selector.completer().setFilterMode(Qt.MatchFlag.MatchContains)
            self.line("実績・称号",self.selector,"称号名で検索")
            self.sample=label("","sub",True)
            self.line("Discord 表示見本",self.sample)
            self.detail=QWidget();self.grid.addWidget(self.detail,g.rowCount(),0,1,3)
            sub=QGridLayout(self.detail)
            def pick(i):
                if i<0:return
                while sub.count():sub.takeAt(0).widget().deleteLater()
                self.fields=[]
                self.grid=sub
                x=d["achievements"][i];r=x["reward"]
                f("達成条件",x,"goal",x["metric"])
                f("報酬 XP",r,"xp","上限 100");f("報酬通貨",r,"coins","上限 50")
                f("報酬アイテム",r,"item",opts={"":"なし",**{v["code"]:v["name"] for v in d["items"] if not v["retired"] and v["shop"]!="limited" and v["category"] not in ("season","prestige")}})
                t=next(x for x in d["titles"] if x["code"]==r["title"])
                self.heading("報酬称号　"+t["code"])
                for k,n in zip(("ja","en","description","color"),("称号名","英語名","説明","テーマ色")):f(n,t,k)
                f("レアリティ",t,"rarity",opts=dict(enumerate(RARITY_JA)))
                def sample():
                    a=[value(w) for _,_,w in self.fields]
                    self.sample.setText(f"「{a[4]}」　{RARITY_JA[a[-1]]}　・　目標 {a[0]:,}　／　{a[1]} XP　{a[2]} C")
                for _,_,w in self.fields:
                    (w.currentIndexChanged if isinstance(w,QComboBox) else w.textChanged).connect(sample)
                sample()
                self.grid=g
            self.selector.currentIndexChanged.connect(pick);pick(0)
        elif tab==4:
            self.group_widgets={}
            for group,keys in d["groups"].items():
                self.heading(group)
                for metric in keys:
                    f("表示名",d["ranking"],metric,metric)
                    w=combo({k:k for k in d["groups"]});w.setCurrentText(group)
                    self.group_widgets[metric]=w;self.line("カテゴリ",w)
        elif tab==5:
            options={x["code"]:x["name"]+"   /   "+x["code"] for x in d["items"] if not isinstance(d["events"].get(x["code"]),str) and (x["category"]!="season" or x["code"].startswith("voyage_"))}
            self.product=combo(options);self.line("商品",self.product)
            self.schedule=combo({"keep":"変更なし","book":"期間限定で販売","regular":"期間を解除し常設へ"})
            self.line("販売方式",self.schedule)
            self.dates=[]
            for name in ("開始","終了"):
                w=QDateTimeEdit();w.setCalendarPopup(True);w.setDisplayFormat("yyyy/MM/dd  HH:mm")
                self.line(name,w,"日本時間");self.dates.append(w)
            def load_dates():
                self.schedule.setCurrentIndex(0)
                today=datetime.now(JST).replace(hour=0,minute=0,second=0,microsecond=0)
                e=d["events"].get(self.product.currentData(),{})
                for i,k in enumerate(("start","end")):
                    dt=datetime.fromtimestamp(e[k],JST) if e else today+timedelta(days=(1,8)[i])
                    self.dates[i].setDateTime(QDateTime(dt.replace(tzinfo=None)))
            self.product.currentIndexChanged.connect(load_dates);load_dates()
            def duration(days):
                self.schedule.setCurrentIndex(1)
                self.dates[1].setDateTime(self.dates[0].dateTime().addDays(days))
            self.line("販売日数",button("開始から 7 日間",lambda:duration(7)))
            self.line("",button("開始から 30 日間",lambda:duration(30)))
            self.heading("予約一覧")
            for code,event in d["events"].items():
                tv="月間固定" if event=="month" else "年間固定" if event=="year" else "  ～  ".join(datetime.fromtimestamp(event[k],JST).strftime("%Y/%m/%d %H:%M") for k in ("start","end"))
                self.line(next(x["name"] for x in d["items"] if x["code"]==code),label(tv),code)
        elif tab==6:
            x=d["season"]
            for k,n in zip(("enabled","name","color","days","minimum"),("開催","名称","テーマ色","最低活動日数","最低XP")):f(n,x,k)
            for i in range(6):f("到達報酬 "+str(i+1),x["goals"],i,"XP")
            for i in range(3):f("限定商品 "+str(i+1),x["prices"],i,"通貨")
            prices=[w for obj,key,w in self.fields if obj is x["prices"]]
            def scale_prices():
                for w in prices:w.setValue((w.value()*110+50)//100)
            self.line("限定商品の価格",button("3 商品を 10% 引き上げ",scale_prices))
            for i in range(12):
                f(f"{i+1}月の名称",d["months"],i);f("テーマ色",d["palette"],i)
        else:
            x=d["ui"]
            self.heading("配色")
            for k,n in zip(("navy","card","white","dim","accent","mint","embed"),("背景","カード","文字","補助文字","強調","成功","埋め込み")):f(n,x,k,"#RRGGBB")
            for k,n in zip(("actions","layouts","controls"),("機能名","パネル名","ボタン")):
                self.heading(n)
                for key,v in x[k].items():
                    if key in {"analytics","モデレーション","定期レポート・設定","検知履歴","検知履歴の絞り込み","検知条件・設定を編集","違反履歴"}:continue
                    if k=="controls" and any(s in key for s in "適用 削除 購入 分解 権限 更新 確認 転生 実行 停止 取消 退会 付与 変更 解除".split()):continue
                    f(self.ws.base["ui"][k][key],x[k],key)
        g.setRowStretch(g.rowCount(),1)
        g.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.scroll.setWidget(page)
    def try_plan(self):
        for (_,_,widget),v in zip(self.fields,PLAN):
            widget.setValue(v)
    def project(self,*_):
        if self.tabs.currentIndex()!=0:return
        args=(self.mode.currentData(),self.bonus.currentData())
        try:
            old=forecast(self.ws.base,settings(self.ws.base),*args)
            new=forecast(self.doc,[value(w) for _,_,w in self.fields],*args)
            self.chart.compare(settings(self.ws.base),[value(w) for _,_,w in self.fields])
            self.forecast.setText(comparison(old,new))
        except ValueError as e:
            self.chart.lines=[];self.chart.update()
            self.forecast.setText(str(e))
    def save(self):
        d=self.doc
        try:
            for obj,k,w in self.fields:obj[k]=value(w)
            tab=self.tabs.currentIndex()
            if tab==0:
                x=d["growth"]
                forecast(d,[value(w) for _,_,w in self.fields])
                if self.curve!=x["curves"][str(x["current"])]:
                    baseline=self.ws.base["growth"]
                    x["curves"]=deepcopy(baseline["curves"])
                    x["current"]=baseline["current"]
                if self.curve!=x["curves"][str(x["current"])]:
                    x["current"]=max(map(int,x["curves"]))+1
                    x["curves"][str(x["current"])]=list(self.curve)
            elif tab==4:
                groups={k:[] for k in d["groups"]}
                for k,w in self.group_widgets.items():groups[w.currentData()].append(k)
                require(all(0<len(v)<=25 for v in groups.values()),"各カテゴリは1～25件です")
                d["groups"]=groups
            elif tab==5:
                code=self.product.currentData();action=self.schedule.currentData()
                item=next(x for x in d["items"] if x["code"]==code)
                if action=="book":
                    times=[int(w.dateTime().toPython().replace(tzinfo=JST).timestamp()) for w in self.dates]
                    require(times[0]<times[1],"終了は開始より後に設定してください")
                    require(not item["retired"],"廃止済みの商品は予約できません")
                    item["shop"]="limited";item["selling"]=True
                    d["events"][code]=dict(start=times[0],end=times[1])
                elif action=="regular":
                    require(item["category"]!="season","シーズン商品は期間限定です")
                    d["events"].pop(code,None);item["shop"]="regular"
            self.ws.replace(d)
        except Exception as e:return self.owner.warn(e)
        self.owner.summary();self.draw();self.help.setText("下書き保存済み")


class Job(QThread):
    def __init__(self,p,req):
        super().__init__();self.p=p;self.req=req
    def run(self):
        try:self.result=call(self.p,self.req)
        except Exception as e:self.result=e

class Link(QWidget):
    def __init__(self,owner):
        super().__init__()
        self.owner=owner;self.ws=owner.ws
        self.p=self.remote=self.job=None
        l=QVBoxLayout(self);l.setContentsMargins(0,0,0,0)
        card,v=box();l.addWidget(card)
        self.address=label("接続設定なし","sub")
        self.status=label("未接続","tag")
        self.profile_path=self.ws.root/"connection.json"
        self.quick=button("再接続",self.reconnect)
        self.quick.setVisible(self.profile_path.is_file())
        v.addLayout(horizontal(self.address,self.status,None,button("設定を選択",self.configure),self.quick))
        self.line=label("公開鍵と接続先を含む JSON を選択してください。","caption",True)
        v.addWidget(self.line)
        self.plan=label("","caption",True)
        self.pull=button("採用版を基準にする",self.use)
        self.send=button("差分を承認して公開",self.approve,"primary")
        l.addLayout(horizontal(self.plan,None,self.pull,self.send))
        self.diffs=table(["対象","項目","採用版","下書き"])
        l.addWidget(self.diffs,1)
        card,v=box();l.addWidget(card)
        self.history=combo({})
        self.section=combo({k:n for k,n in LABELS.items() if k!="events"})
        self.target=combo({})
        self.section.currentIndexChanged.connect(lambda:self.target.setVisible(self.section.currentData()=="items"))
        self.undo=button("復旧案を作成",self.restore)
        self.compare=button("版を比較",self.compare_version)
        v.addLayout(horizontal(label("公開履歴","sub"),self.history,self.compare,self.section,self.target,None,self.undo))
        self.note=label("復旧案は選択した項目だけを下書きに戻します。","caption",True)
        v.addWidget(self.note)
        self.refresh()
    def reconnect(self):
        try:self.p=profile(self.profile_path)
        except Exception as e:return self.owner.warn(e)
        self.remote=None
        self.address.setText(self.p["host"]+"  /  "+self.p["guild"])
        self.fetch()
    def configure(self):
        file,_=QFileDialog.getOpenFileName(self,"接続設定を開く","","接続設定 (*.json)")
        if not file:return
        try:
            from bot.exchange import atomic,raw
            p=profile(file)
            if QMessageBox.question(self,"接続先を登録",f'{p["host"]}  /  {p["guild"]}\n接続先と公開鍵を保存しますか？')!=QMessageBox.StandardButton.Yes:return
            atomic(self.profile_path,raw(p))
            self.quick.setVisible(True)
            self.p=p
        except Exception as e:return self.owner.warn(e)
        self.remote=None
        self.address.setText(self.p["host"]+"  /  "+self.p["guild"])
        self.fetch()
    def request(self,req,callback,failure=None):
        if not self.p or self.job:return
        self.setEnabled(False);self.owner.centralWidget().setEnabled(False)
        self.status.setText("通信中…")
        self.job=Job(self.p,req)
        def done():
            result=self.job.result
            self.job.deleteLater();self.job=None
            self.setEnabled(True);self.owner.centralWidget().setEnabled(True)
            try:
                if isinstance(result,Exception):raise result
                callback(result)
            except Exception as e:
                if failure:return failure(e)
                self.remote=None;self.status.setText("要確認")
                self.line.setText(str(e)[:120] if type(e)==ValueError else "通信または検証に失敗しました。")
                self.note.setText("反映の有無は採用版を再取得して確認してください。")
                self.refresh()
        self.job.finished.connect(done)
        self.job.start()
    def fetch(self):
        self.request({"op":"read","revision":0},self.received)
    def received(self,r):
        if r["digest"]==fingerprint(self.ws.data):
            adopt(self.ws,r)
            self.owner.summary()
        self.remote=r
        self.quick.setText("採用版を更新")
        self.status.setText("VPS 接続済み")
        self.line.setText("Bot "+("稼働中" if r["online"] else "接続待ち")+"   /   "+r["version"]+"   /   採用 r"+str(r["revision"])+"   /   "+r["digest"][:16]+("   再起動待ち" if r["pending"] else "")+("   拒否履歴あり" if r["rejected"] else ""))
        self.history.clear()
        for n,h,t in r["history"]:
            if n<r["revision"]:self.history.addItem(f"r{n}  ・  {t} UTC",n)
        self.refresh()
    def refresh(self):
        w=self.ws;r=self.remote
        self.diffs.setRowCount(0)
        self.target.clear()
        for x in w.items:self.target.addItem(x["name"],x["code"])
        self.pull.setEnabled(bool(r));self.send.setEnabled(False)
        self.compare.setEnabled(bool(r and self.history.count()))
        self.undo.setEnabled(bool(r and self.history.count() and w.base_hash==r["digest"]))
        if not r:self.plan.setText("採用版との比較");return
        a=r["definition"];b=w.data
        for k,rows in delta(a,b).items():
            for key,x,y in rows:
                i=self.diffs.rowCount();self.diffs.insertRow(i)
                for j,v in enumerate((LABELS[k],key,x,y)):self.diffs.setItem(i,j,cell(v,MAIN if j==3 else ""))
        if w.base_hash!=r["digest"]:self.plan.setText("基準版の競合　・　採用版を取り込んでください");return
        if not self.diffs.rowCount():self.plan.setText("採用版と同じ内容です");return
        self.plan.setText("再起動時に一括反映" if restart(a,b) else "再起動不要　・　報酬設定は新しい対象期間から")
        self.send.setEnabled(not r["pending"] and r["online"])
    def use(self):
        if QMessageBox.question(self,"採用版","現在の下書きを履歴に保存し、採用版に置き換えますか？")!=QMessageBox.StandardButton.Yes:return
        try:adopt(self.ws,self.remote)
        except Exception as e:return self.owner.warn(e)
        self.refresh();self.owner.summary()
    def compare_version(self):
        def finish(r):
            self.status.setText("VPS 接続済み")
            dlg=QDialog(self);dlg.resize(900,530)
            dlg.setWindowTitle("採用版との比較")
            layout=QVBoxLayout(dlg);t=table(["対象","項目",f"旧版 r{r['revision']}",f"採用 r{self.remote['revision']}"])
            layout.addWidget(t)
            for k,rows in delta(r["definition"],self.remote["definition"]).items():
                for key,x,y in rows:
                    i=t.rowCount();t.insertRow(i)
                    for j,v in enumerate((LABELS[k],key,x,y)):t.setItem(i,j,cell(v,MAIN if j==3 else ""))
            layout.addWidget(button("閉じる",dlg.accept));dlg.exec()
        self.request({"op":"read","revision":self.history.currentData()},finish)
    def restore(self):
        k=self.section.currentData();code=self.target.currentData()
        def finish(r):
            recover(self.ws,r,k,code)
            self.note.setText("復旧案を下書きに保存しました。公開前に差分を確認してください。")
            self.status.setText("VPS 接続済み")
            self.refresh();self.owner.summary()
        self.request({"op":"read","revision":self.history.currentData()},finish)
    def approve(self):
        w=self.ws
        try:
            w.compile()
            require(w.base_hash==self.remote["digest"] and self.remote["online"] and not self.remote["pending"],"採用版を再確認してください")
            body=proposal(self.p["guild"],w.base,w.data,w.assets)
        except Exception as e:return self.owner.warn(e)
        msg=f'{self.address.text()}\n採用 r{w.base["revision"]} → r{w.data["revision"]}　・　{self.diffs.rowCount()} 項目\n{self.plan.text()}\nSHA-256  {fingerprint(w.data)[:24]}\n\nバックアップ後に署名して公開し、必要な場合に Bot を再起動しますか？'
        if QMessageBox.question(self,"公開の最終確認",msg,QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,QMessageBox.StandardButton.No)!=QMessageBox.StandardButton.Yes:return
        home=self.owner.home
        target=fingerprint(w.data)
        current=self.remote
        chosen=dict(self.p)
        home.expect(current,target,w.data["revision"],current["version"])
        def published(r):
            if r["pending"]:
                require(r.get("pending_digest")==target and r.get("pending_hash"),"予約の照合に失敗しました。ホームで確認してください。")
                home.start(r,"restart")
            else:
                require(r["digest"]==target,"公開結果が一致しません。採用版を確認してください。")
                home.active(r)
        def submit():
            require(self.p==chosen and fingerprint(w.data)==target,"変更を検出しました。再確認してください。")
            def accepted(result):
                self.request({"op":"status"},published,home.err)
            self.request({"op":"publish","body":body},accepted,home.err)
        home.start(current,"backup",after=submit)

