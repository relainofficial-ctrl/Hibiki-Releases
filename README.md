# Hibiki Beta.17

Discord での交流を育成・収集につなげるコミュニティBotです。Hibiki Manager v0.7.0 でコンテンツを編集し、署名付き更新を承認できます。

## 操作

常設パネルからマイページ、ミッション、ショップ、コレクション、ランキング、個人設定を開きます。本人の情報は本人専用の画面で表示します。管理画面はHibikiの権限設定、活動報酬、育成、経済、装飾、シーズン、常設パネル、保守に限定します。旧版の委任設定は使用中のカテゴリだけが有効です。

## 開発

Python 3.12 を使用します。Bot は requirements.txt、Manager は追加で desktop/requirements.txt を使用します。接続先と必要な権限は DISCORD_SETUP_GUIDE.md、配備は DEPLOYMENT_GUIDE.md、Manager は desktop/MANAGER_USER_GUIDE.md を参照してください。

```powershell
python -B -m unittest discover -s tests -v
python -B -m unittest discover -s desktop -v
```

## 更新

Beta.15 から直接更新可能な DB013 構成です。既存マイグレーションとコンテンツの識別子を維持します。旧テーブルは消去せず、起動時に旧集計用の在庫トリガーだけを退役させます。稼働状態の照合は4コマンドと16パネル専用機能を基準にします。Manager 経由の初回更新には独立した更新受付サービスが必要です。
