import os,time
from pathlib import Path
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QWidget,QVBoxLayout,QMessageBox,QFileDialog,QProgressBar
from manager import label,box,horizontal,button
from connection import profile
from packages import package,install_manager,CURRENT
from bot.exchange import require,atomic,raw,parse

STEPS={"idle":"待機中","accepted":"承認済み","backup":"バックアップを作成中","prepare":"復元検査・事前テスト",
       "stop":"Bot を停止中","restore":"最終バックアップと復元検査","probe":"データ照合・起動試験",
       "done":"処理完了","interrupted":"中断","failed":"失敗"}
ERROR={"approval":"承認鍵が不一致です。登録した公開鍵を確認してください。",
       "stale":"承認の期限切れか処理済みです。時刻と最新状態を確認してください。",
       "automatic":"自動適用または予約が有効です。運用設定を確認してください。",
       "data":"データの不一致を検出しました。旧版の稼働を確認してください。",
       "maintenance":"保守中です。運用管理で確認してください。",
       "pending":"再起動待ちの内容が変わりました。状態を更新してください。",
       "busy":"別の処理が進行中です。終了後に再確認してください。",
       "disk-low":"空き容量が不足しています。バックアップの保管先を確認してください。",
       "restore":"バックアップの復元検査に失敗しました。保存先を確認してください。",
       "content":"公開内容が変更されました。採用版を再取得してください。",
       "source":"Bot の版が変わりました。再取得してください。",
       "preflight":"事前テストで停止しました。更新版のテスト結果を確認してください。",
       "journal":"復旧待ちです。再送せず保守担当者が更新履歴を確認してください。",
       "check-live":"処理が中断しました。再送前に採用版と稼働を確認してください。"}

def approve(parent,title,msg):
    return QMessageBox.question(parent,title,msg,QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,
                                 QMessageBox.StandardButton.No)==QMessageBox.StandardButton.Yes

def request(info,state,kind,package_data=None):
    require(info["online"] and not state["busy"] and info["guild"]==state["guild"],"稼働状況を更新してください")
    source=info["version"]
    target,h,files=source,"",[]
    if kind=="upgrade":
        d,h,files=package_data
        target=d["version"]
    if kind=="restart":h=info["pending_hash"]
    require(bool(info["pending"])==(kind=="restart"),"公開予約を確認してください")
    b=dict(approval="hibiki-rollout-v1",guild=info["guild"],stamp=int(time.time()),kind=kind,
           source=source,target=target,hash=h,seq=state["seq"]+1,revision=info["revision"],digest=info["digest"])
    return dict(op="rollout",body=b,files=files)

class Home(QWidget):
    def __init__(self,owner):
        super().__init__()
        self.owner=owner
        self.link=owner.link
        self.info=self.state=None
        self.after=None
        self.deadline=0
        self.receipt=owner.ws.root/"expected23.json"
        v=QVBoxLayout(self)
        v.setContentsMargins(0,0,0,0)
        v.setSpacing(14)
        panel,l=box(margin=24);v.addWidget(panel)
        self.live=label("未接続","title")
        self.summary=label("","caption",True)
        self.ident=label("","sub")
        l.addLayout(horizontal(self.live,None,button("状態を更新",self.refresh)))
        l.addWidget(self.ident);l.addWidget(self.summary)
        l.addLayout(horizontal(button("接続・公開",self.open_link,"primary"),button("アイテムを編集",lambda:owner.go(0)),
                     button("運用管理",lambda:owner.go(7)),None))
        card,l=box(margin=24);v.addWidget(card)
        self.status=label("更新履歴","sub",True)
        self.detail=label("","caption",True)
        self.progress=QProgressBar()
        self.progress.setRange(0,0);self.progress.setVisible(False)
        self.up=button("Bot を更新",self.upgrade,"primary")
        self.restart=button("公開予約を反映",self.restart_pending)
        l.addLayout(horizontal(self.status,None,self.restart,self.up))
        l.addWidget(self.progress);l.addWidget(self.detail)
        foot,l=box();v.addWidget(foot)
        l.addLayout(horizontal(label("Hibiki Manager   "+CURRENT,"sub"),None,button("Manager を更新",self.update_self)))
        v.addStretch()
        self.timer=QTimer(self);self.timer.setSingleShot(True);self.timer.timeout.connect(self.refresh)
        self.reset()
    def reset(self):
        self.info=None
        self.up.setEnabled(False);self.restart.hide()
    def open_link(self):
        self.owner.go(6)
        if not self.link.p:self.link.configure()
        else:self.link.fetch()
    def err(self,e):
        self.reset()
        self.after=None
        self.progress.hide()
        self.live.setText("状態未確認")
        self.status.setText("通信・確認待ち")
        self.detail.setText(ERROR.get(str(e),str(e)[:150])+"　再送せず「状態を更新」で確認してください。")
        if self.deadline>time.monotonic():self.timer.start(5000)
    def refresh(self):
        L=self.link
        if L.job or self.owner.ops.job:
            self.timer.start(3000);return
        self.reset()
        self.summary.setText(f"制作中   {len(self.owner.ws.items)} アイテム　・　基準 r{self.owner.ws.base['revision']}")
        if not L.p:
            if not L.profile_path.exists():
                self.ident.setText("オフラインで編集できます");return
            try:L.p=profile(L.profile_path)
            except Exception as e:return self.err(e)
            L.address.setText(L.p["host"]+"  /  "+L.p["guild"])
        self.ident.setText(L.p["host"])
        L.request({"op":"rollout_status"},self.observe,self.err)
    def observe(self,s):
        self.state=s
        self.reset()
        self.status.setText(STEPS[s["stage"]]+("　#"+str(s["seq"]) if s["seq"] else ""))
        self.progress.setVisible(s["busy"])
        self.detail.setText(("復元検査済み　"+s["backup"] if s.get("backup") else "")+
            ("　"+ERROR.get(s["error"],s["error"]+"　運用履歴を確認してください。") if s.get("error") else ""))
        if s["busy"]:
            self.live.setText("更新中")
            self.timer.start(4000);return
        if s["stage"]=="done" and s.get("kind") in ("restart","upgrade") and self.deadline:
            self.deadline=max(self.deadline,s.get("updated",0)-time.time()+time.monotonic()+150)
        if self.after:
            seq,callback=self.after
            self.after=None
            if s["seq"]==seq and s["stage"]=="done":
                callback();return
        self.link.request({"op":"status"},self.active,self.err)
    def active(self,r):
        self.info=r
        self.live.setText(("稼働中" if r["online"] else "接続待ち")+"   "+r["version"])
        self.ident.setText(f"{self.link.p['host']}    ・    公開 r{r['revision']}"+("    再起動待ち" if r["pending"] else ""))
        self.up.setEnabled(r["online"] and not r["pending"])
        self.restart.setVisible(bool(r.get("pending_hash")))
        if not r["online"] and time.monotonic()<self.deadline:
            self.timer.start(4000);return
        if self.receipt.exists():
            expected=parse(self.receipt.read_bytes())
            if expected["guild"]==r["guild"] and expected["host"]==self.link.p["host"]:
                if r["online"] and not r["pending"] and all(expected[k]==r[k] for k in ("version","digest","revision")):
                    self.detail.setText("反映を確認しました　"+self.detail.text())
                    self.receipt.unlink()
                    self.deadline=0
                    if self.link.remote:self.link.fetch()
                else:self.detail.setText(self.detail.text()+"　予定の版と稼働状態が一致していません。")
    def expect(self,r,digest,revision,version):
        atomic(self.receipt,raw(dict(host=self.link.p["host"],guild=r["guild"],version=version,digest=digest,revision=revision)))
    def start(self,r,kind,pack=None,after=None):
        self.owner.go(8)
        self.timer.stop()
        self.reset()
        self.status.setText("更新を確認中")
        def send(s):
            q=request(r,s,kind,pack)
            if after:self.after=(q["body"]["seq"],after)
            self.deadline=time.monotonic()+150
            self.link.request(q,self.observe,self.err)
        self.link.request(dict(op="rollout_status"),send,self.err)
    def restart_pending(self):
        r=self.info
        if approve(self,"公開予約を反映",f'{self.link.p["host"]}　r{r["revision"]+1}　{r["pending_digest"][:16]}\nバックアップ後に Bot を再起動しますか？'):
            self.expect(r,r["pending_digest"],r["revision"]+1,r["version"])
            self.start(r,"restart")
    def upgrade(self):
        file,_=QFileDialog.getOpenFileName(self,"署名付き Bot 配布物","","ZIP (*.zip)")
        if not file:return
        try:
            r=self.info
            pack=package(Path(file),r["version"])
            d=pack[0]
            if approve(self,"Bot 更新の承認",f'{self.link.p["host"]}　{r["version"]} → {d["version"]}\n{d["notes"][:240]}\n\nバックアップ・復元検査後に更新し、再起動しますか？'):
                self.expect(r,r["digest"],r["revision"],d["version"])
                self.start(r,"upgrade",pack)
        except Exception as e:self.owner.warn(e)
    def update_self(self):
        file,_=QFileDialog.getOpenFileName(self,"署名付き Manager 配布物","","ZIP (*.zip)")
        if not file:return
        try:
            exe=install_manager(Path(file),self.owner.ws.root/"versions",
                    lambda d:approve(self,"Manager 更新の承認",f'{CURRENT} → {d["version"]}\n起動検査後に新版を開きますか？'))
            if exe:
                QMessageBox.information(self,"更新先",str(exe)+"\n次回もこのファイルから起動してください。")
                self.owner.next_exe=exe
                self.owner.close()
        except FileNotFoundError:self.owner.warn(ValueError("ZIP と同じ場所に .zip.json と .zip.sig を置いてください。"))
        except Exception as e:self.owner.warn(e)
