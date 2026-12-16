from copy import deepcopy
from decimal import Decimal
from PySide6.QtWidgets import QDialog,QVBoxLayout,QGridLayout,QPlainTextEdit,QMessageBox,QDoubleSpinBox
from manager import label,button,horizontal,number,model, guidance
from bot.exchange import require

def series(ws,code,lines):
    doc=deepcopy(ws.data)
    source=ws.get(code)
    require(not source["retired"] and source["shop"]!="limited","販売終了品・期間限定品は個別に作成してください")
    rows=[r.strip() for r in lines.splitlines() if r.strip()]
    require(1<=len(rows)<=100,"1〜100 行で入力してください")
    used={x["code"] for x in doc["items"]}
    for i,line in enumerate(rows,1):
        fields=[s.strip() for s in line.split(",")]
        require(len(fields)==3 and fields[2].isascii() and fields[2].isdigit(),f"{i} 行目の ID、名前、価格を確認してください")
        key,name,price=fields
        require(key not in used and name,f"{i} 行目の ID が重複しているか、名前が空です")
        used.add(key)
        doc["items"].append(dict(source,code=key,name=name,price=int(price)))
    ws.compile(doc)
    return doc

def adjust(ws,rates,weights):
    require(len(rates)==len(weights)==6 and sum(weights)==10000,"抽選確率の合計を 100% にしてください")
    doc=deepcopy(ws.data)
    doc["drops"]["weights"]=weights
    for x in doc["items"]:
        if x["selling"] and not x["retired"] and x["shop"]!="none":
            x["price"]=(x["price"]*(100+rates[x["rarity"]])+50)//100
    ws.compile(doc)
    return doc

def batch(owner,shop):
    ws=owner.ws
    dlg=QDialog(owner);dlg.setMinimumWidth(540)
    dlg.setWindowTitle("レアリティ別の調整" if shop else "一括作成")
    layout=QVBoxLayout(dlg)
    if shop:
        grid=QGridLayout();layout.addLayout(grid)
        for i,s in enumerate(("レアリティ","販売価格の増減","ドロップ内訳")):grid.addWidget(label(s,"sub"),0,i)
        rates=[];weights=[]
        for i,t in enumerate(model.RARITY_JA):
            r=number(900,-99);r.setSuffix(" %")
            w=QDoubleSpinBox();w.setRange(0,100);w.setDecimals(2);w.setSuffix(" %");w.setValue(ws.data["drops"]["weights"][i]/100)
            grid.addWidget(label(t),i+1,0);grid.addWidget(r,i+1,1);grid.addWidget(w,i+1,2)
            rates.append(r);weights.append(w)
        total=label("","caption");layout.addWidget(total)
        def values():return [int(Decimal(str(w.value()))*100) for w in weights]
        def refresh():total.setText(f"全店舗の販売中商品が対象　・　抽選合計 {sum(values())/100:.2f}%")
        for w in weights:w.valueChanged.connect(refresh)
        refresh()
        def doc():return adjust(ws,[x.value() for x in rates],values())
    else:
        codes=owner.codes()
        if len(codes)!=1:return owner.warn(ValueError("複製元を 1 件選択してください"))
        layout.addWidget(label(ws.get(codes[0])["name"]+" の画像・条件・販売設定を引き継ぎます。","sub",True))
        layout.addWidget(label("1 行に ID,名前,価格 を入力してください"))
        lines=QPlainTextEdit();lines.setPlaceholderText("sky_01,星空,1800\nsky_02,夜明け,2000");layout.addWidget(lines)
        def doc():return series(ws,codes[0],lines.toPlainText())
    def apply():
        try:
            d=doc()
            diff=[f'{x["name"]}　{y["price"]:,} → {x["price"]:,} C' for x,y in zip(d["items"],ws.items) if x!=y]
            diff.extend(f'追加　{x["name"]}　{x["price"]:,} C' for x in d["items"][len(ws.items):])
            if ws.data["drops"]!=d["drops"]:diff.append("抽選内訳を変更")
            require(diff,"変更がありません")
            if QMessageBox.question(dlg,"下書きに保存",f"変更 {len(diff)} 件\n"+"\n".join(diff[:10]))!=QMessageBox.StandardButton.Yes:return
            ws.replace(d);dlg.accept()
        except Exception as e:QMessageBox.warning(dlg,"入力を確認",guidance(e))
    layout.addLayout(horizontal(None,button("取り消す",dlg.reject),button("変更を確認",apply,"primary")))
    if dlg.exec():owner.go(owner.idx)
