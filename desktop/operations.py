"""Manager operations page. No credentials, arbitrary remote commands or DB paths."""
import base64
import time
import hashlib
from pathlib import Path

from PySide6.QtCore import QThread, QTimer, Signal
from PySide6.QtWidgets import (QWidget,QVBoxLayout,QFileDialog,QInputDialog,QLineEdit,
                               QMessageBox,QProgressBar,QHeaderView,QTableWidgetItem)
from manager import label,button,box,horizontal,table
from connection import call,profile
from secure_copy import save,decrypt,BLOCK

STATES={"running":"通常稼働","draining":"受付停止・キュー処理中","paused":"メンテナンス中",
        "interrupted":"処理中断・受付停止中","hold":"安全停止・復旧確認が必要","making":"退避・復元検査中",
        "preview":"検査済み・Windows保全待ち","saved":"暗号化保全済み","committing":"初期化・検査中",
        "completed":"初期化完了・再開待ち"}
NAMES=dict(xp_ledger="XP",coin_queue="通貨",role_sync="ロール",
           achievement_queue="実績",drop_events="ドロップ",season_queue="シーズン",
           season_notifications="通知",mission_inputs="ミッション",deferred_missions="保留ミッション")


def command(state,action,index=0,receipt=None,proof=""):
    return dict(op="maintenance",body=dict(domain="hibiki-operations-v1",guild=state["guild"],
                action=action,proof=proof,index=index,time=int(time.time()),nonce=state["nonce"],
                digest=state.get("digest",""),archive=state.get("archive",""),
                receipt=state.get("receipt","") if receipt is None else receipt))


def transfer(conn,state,path,password,progress):
    proof=hashlib.sha256(state["nonce"].encode())
    def chunks():
        n=0
        while n*BLOCK<state["size"]:
            r=call(conn,command(state,"chunk",n))
            data=base64.b64decode(r["data"],validate=True)
            if len(data)!=min(BLOCK,state["size"]-n*BLOCK):
                raise ValueError("転送が中断しました")
            n+=1
            progress(min(99,n*BLOCK*100//state["size"]))
            proof.update(data)
            yield data
    receipt=save(path,password,chunks(),state["archive"])
    return call(conn,command(state,"saved",receipt=receipt,proof=proof.hexdigest()))


class Job(QThread):
    progress=Signal(int)
    def __init__(self,task):
        super().__init__()
        self.task=task

    def run(self):
        try:self.result=self.task(self.progress.emit)
        except Exception as exc:self.result=str(exc)[:120] if type(exc)==ValueError else "処理に失敗しました。保存先と接続を確認してください。"
        finally:self.task=None


class Operations(QWidget):
    def __init__(self,owner):
        super().__init__()
        self.owner=owner
        self.job=self.state=self.conn=None
        self.asking=False
        l=QVBoxLayout(self)
        l.setContentsMargins(0,0,0,0)
        head,h=box()
        l.addWidget(head)
        self.stage=label("未接続","brand")
        self.conn_label=label("接続・公開で登録した設定を使用します","caption")
        self.refresh=button("状態を取得",self.fetch)
        h.addLayout(horizontal(self.stage,None,self.refresh))
        h.addWidget(self.conn_label)
        self.queues=label("","",True)
        h.addWidget(self.queues)
        self.progress=QProgressBar()
        self.progress.hide()
        h.addWidget(self.progress)
        self.explain=label("","caption",True)
        h.addWidget(self.explain)
        self.summary=label("運用の流れ","sub",True)
        l.addWidget(self.summary)
        self.rows=table(["対象テーブル","処理","保全時の件数"])
        self.rows.horizontalHeader().setSectionResizeMode(0,QHeaderView.ResizeMode.Stretch)
        self.guide,steps=box()
        steps.addWidget(label("01    受付停止","sub"))
        steps.addWidget(label("VCの参加時間を確定し、残った処理が終わるまで待ちます。","caption",True))
        steps.addWidget(label("02    バックアップ","sub"))
        steps.addWidget(label("復元検査の後、暗号化したファイルをPCに保存します。","caption",True))
        steps.addWidget(label("03    全員リセット  ／  通常再開","sub"))
        steps.addWidget(label("初期化は一度だけ。保全だけで終える場合は通常再開を選びます。","caption",True))
        steps.addStretch()
        l.addWidget(self.guide,1)
        self.rows.hide()
        l.addWidget(self.rows,1)
        self.actions={}
        for k,v in [("pause","受付停止"),("cancel","消化を中断"),("prepare","バックアップ・検査"),("save","暗号化して保存"),
                    ("commit","全員リセット"),("resume","通常再開")]:
            self.actions[k]=button(v,lambda name=k:self.action(name),"quiet" if k!="commit" else "")
        self.actions["commit"].setStyleSheet("QPushButton:enabled{background:#ab3347;color:white}")
        l.addLayout(horizontal(*self.actions.values()))
        self.timer=QTimer(self)
        self.timer.timeout.connect(self.poll)
        self.timer.start(3000)
        self.retries=0
        self.buttons()

    def poll(self):
        if self.isVisible() and self.conn and (self.state or self.retries>0) and not self.job and not self.asking:
            self.fetch()

    def buttons(self):
        s=self.state or {}
        stage=s.get("stage")
        offline=s.get("offline",False)
        left=s.get("expires",0)-int(time.time())
        self.actions["cancel"].setVisible(stage=="draining")
        self.actions["pause"].setVisible(stage!="draining")
        allowed=dict(cancel=stage=="draining",pause=stage=="running" and s.get("online"),resume=offline and stage in ("paused","preview","saved","completed","interrupted"),
                     prepare=offline and stage in ("paused","preview","saved")  ,
                     save=offline and stage in ("preview","saved") and left>0,commit=offline and stage=="saved" and left>0 and not s["used"])
        for k,v in self.actions.items():v.setEnabled(bool(allowed[k]) and not self.job)
        self.refresh.setEnabled(not self.job)

    def fetch(self):
        if self.job or self.asking:return
        try:
            self.conn=profile(self.owner.link.profile_path)
        except Exception:
            self.state=self.conn=None
            self.rows.hide();self.guide.show()
            self.buttons()
            self.explain.setText("「接続・公開」で接続先を登録してください。")
            return
        p=self.conn
        self.run(lambda _:call(p,{"op":"operations"}))

    def run(self,task):
        self.job=job=Job(task)
        self.buttons()
        self.progress.setRange(0,0)
        self.progress.setVisible(not self.state or self.asking or self.state["stage"] in ("draining","making","committing"))
        def update(n):
            self.progress.setRange(0,100)
            self.progress.setValue(n)
        job.progress.connect(update)
        def done():
            self.job=None
            self.progress.hide()
            if isinstance(job.result,dict):
                self.retries=4
                self.display(job.result)
            else:
                self.retries=max(0,self.retries-1)
                self.stage.setText("再確認が必要です")
                self.explain.setText(job.result+"　状態を取得してから再操作してください。")
                self.state=None
                self.rows.hide();self.guide.show()
            job.deleteLater()
            self.buttons()
        job.finished.connect(done)
        job.start()

    def display(self,s):
        old=self.state
        self.state=s
        self.stage.setText(STATES[s["stage"]])
        self.progress.setVisible(s["stage"] in ("draining","making","committing"))
        self.conn_label.setText(f'{self.conn["host"]}   /   {s["guild"]}    {s["version"]}    r{s["revision"]}    '+("Discord接続中" if s["online"] else "Discord停止中"))
        q=s["queues"]
        self.queues.setText(f"未処理  {sum(q.values()):,} 件　"+"　".join(f"{NAMES[k]} {v}" for k,v in q.items() if v))
        note=s.get("error","")
        if s["stage"] in ("saved","preview"):
            left=max(0,s["expires"]-s["clock"])
            note=(f'期限まで {left//60}:{left%60:02}　装飾ロール確認候補 {s["roles"]} 件（自動解除なし）'
                  if left else "期限切れ。再度バックアップ・検査を行ってください。")

        if s.get("used"):note+="　全員リセット実施済み"
        if s.get("receipt"):note+="　保全済み "+s["receipt"][:10]
        self.explain.setText(note or "メンテナンス中は新しい活動と報酬の受付を停止します。")
        rows=s.get("tables",{})
        self.rows.setVisible(bool(rows))
        self.guide.setVisible(not rows)
        title="運用の流れ"
        if rows:
            title="　".join(f"{k}  {sum(n for n,op in rows.values() if op==k):,} 行" for k in ["初期化","維持","再生成"])
        self.summary.setText(title)
        if old is None or old.get("tables")!=rows:
            self.rows.setRowCount(len(rows))
            for i,(k,(n,op)) in enumerate(sorted(rows.items(),key=lambda r:r[1][1])):
                for j,v in enumerate([k,op,f"{n:,}"]):self.rows.setItem(i,j,QTableWidgetItem(v))
        self.buttons()

    def action(self,name):
        if not self.state or self.job or self.asking:return
        self.asking=True
        try:
            s,p=self.state,self.conn
            target=f'{p["host"]} / {s["guild"]}'
            if name=="save":
                path,_=QFileDialog.getSaveFileName(self,"新しい保全ファイル",f'Hibiki-{s["guild"]}-{s["job"][:8]}.hbk',"暗号化保全 (*.hbk)")
                if not path:return
                password,ok=QInputDialog.getText(self,"暗号化","保全用パスワード（12文字以上・別途保管）",QLineEdit.EchoMode.Password)
                if not ok:return
                again,ok=QInputDialog.getText(self,"確認","もう一度入力してください",QLineEdit.EchoMode.Password)
                if not ok:return
                if password!=again or len(password)<12:
                    QMessageBox.warning(self,"暗号化","入力が異なるか短すぎます。")
                    return
                self.run(lambda progress:transfer(p,s,path,password,progress))
            elif name=="commit":
                path,_=QFileDialog.getOpenFileName(self,"保全ファイルを再確認","","暗号化保全 (*.hbk)")
                if not path:return
                password,ok=QInputDialog.getText(self,"復元検査","保全用パスワード",QLineEdit.EchoMode.Password)
                if not ok:return
                phrase="RESET "+s["guild"]+" "+s["digest"][:8]
                value,ok=QInputDialog.getText(self,"全員リセットの最終承認",target+"\n"+self.summary.text()+
                    "\n全員の成績と所持品を初期化します。元に戻せません。\n承認する場合のみ次を入力してください。\n"+phrase)
                if not ok or value!=phrase:return
                def final(_):
                    with Path(path).open("rb") as f:
                        if hashlib.file_digest(f,"sha256").hexdigest()!=s["receipt"]:raise ValueError("別の保全ファイルです")
                    if decrypt(path,password)!=s["archive"]:raise ValueError("保全内容が異なります")
                    return call(p,command(s,"commit"))
                self.run(final)
            else:
                text={"cancel":"処理を中断して受付停止を維持します。","pause":"活動受付を停止し、処理完了後にDiscord接続を閉じます。",
                      "resume":"現在の保守計画を終了して通常稼働に戻します。",
                      "prepare":"バックアップと復元検査を開始します。以前の承認は無効になります。"}[name]
                if QMessageBox.question(self,"運用管理",target+"\n"+text,QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,
                                        QMessageBox.StandardButton.No)==QMessageBox.StandardButton.Yes:
                    self.run(lambda _:call(p,command(s,name)))
        finally:self.asking=False
