"""Offline layout proofs using fictional metrics."""
from pathlib import Path
from .metrics import Report
from .periods import window
from .charts import base,draw,label,encode,MUTED,COLORS

DOCS=Path("docs")


def screen(path,title,tag,metrics,rows,footer):
    im,d=base(title,"SAMPLE   /   2026.12",tag)
    for j,(name,value) in enumerate(metrics):
        x=110+314*j
        label(d,x,235,name,25,MUTED)
        label(d,x,305,value,43,COLORS[j%2],290,True)
    d.line((100,370,1340,370),fill="#344562",width=2)
    for n,(name,value) in enumerate(rows):
        x=104+(n%3)*426
        y=403+(n//3)*100
        d.rounded_rectangle((x,y,x+390,y+78),16,fill="#24344C")
        label(d,x+19,y+37,name,25,width=260)
        label(d,x+368,y+37,value,21,COLORS[0],120,anchor="rm")
    label(d,70,789,footer,24,MUTED)
    (DOCS/(path+".png")).write_bytes(encode(im))


def main():
    from bot.extensions.navigation import GROUPS
    screen("admin-dashboard-preview","管理パネル","運用状況",
        [("Discord","接続中"),("稼働時間","12日 04h"),("SQLite","正常"),("未処理","0 件")],
        [("システム","12 / 12"),("モデレーション","テスト中"),("活動統計","ON"),
         ("レベル・転生","ON"),("経済","ON"),("ミッション","ON"),("ショップ・アイテム","ON"),
         ("活動分析","開く ›"),("運用・更新","手動承認")],"管理カテゴリ抜粋　 /　 ホーム　　 戻る　　 更新")
    screen("user-menu-preview","メニュー","MEMBER   /   QUICK ACCESS",
        [("プロフィール","/profile"),("ランキング","/rank"),("毎日の報酬","/daily"),("所持品","/inventory")],
        [(k,"開く ›") for k in GROUPS],"利用できる機能を選択　 /　 自分にのみ表示")
    screen("settings-preview","個人設定","PREFERENCES   /   PRIVACY",
        [("統計の公開範囲","自分のみ"),("プロフィール","非公開"),("通知","OFF"),("自動転生","OFF")],
        [("プロフィール設定","開く ›"),("統計の公開範囲","変更 ›"),("通貨設定","開く ›"),
         ("育成通知","変更 ›"),("ミッション通知","変更 ›"),("シーズン設定","開く ›"),
         ("表示形式","説明付き"),("公開プレビュー","確認 ›"),("通知を一括OFF","確認 ›")],
        "公開済みの画像は後から完全には回収できません。")
    screen("analytics-overview","活動分析　/　概要","ANALYTICS   /   7 DAYS",
        [("総メンバー","1,428 人"),("有効活動者","684 人"),("総投稿","9,355 件"),("有効VC","827 時間")],
        [("メンバー","＋2.1%"),("有効活動者","＋4.6%"),("有効投稿","7,838 件"),
         ("発行量","94,260 C"),("消費量","76,400 C"),("純増加","17,860 C"),
         ("検知","56 件"),("比較期間","前の7日"),("最低人数","5 人")],"集計例　 /　 数値・グラフは架空データ")
    r=Report(window("custom",1800000000,("2026-12-01","2026-12-07")),5,"day")
    def days(values):
        return {f"2026-12-0{i}":v for i,v in enumerate(values,1)}
    r.charts={"activity":{"有効活動者（人）":days([210,247,198,283,344,427,382])},
        "economy":{"発行":days([12000,12600,11200,14300,15000,15400,13760]),
                   "消費":days([7800,8300,7100,10300,12500,17800,12600])},
        "levels":{"人数":dict(zip([f"{n+1}–{n+10}" for n in range(0,100,10)],[230,263,217,187,142,128,96,67,56,42]))},
        "moderation":{"検知件数":days([6,9,5,7,10,11,8])},
        "heatmap":{"投稿（件）":{(i,h):int(5+(17+i*3)*(max(0,7-abs(h-20))+.4*max(0,4-abs(h-12)))+
                    (i*h)%17) for i in range(7) for h in range(24)}}}
    for key in r.charts:
        name="growth" if key=="levels" else key
        (DOCS/f"analytics-{name}.png").write_bytes(draw(r,key))


if __name__=="__main__":
    main()
