# Hibiki 移行計画 ｜ beta.7

## 現在の境界

Windows版を継続使用します。移行の予行はプロジェクト直下で `python -m ops.transfer rehearse data/live-test` を使います。実行中のDBからオンラインバックアップを取得し、一時DBへの復元・整合性検査・外部キー検査・全テーブルの件数と双方向の差分・WALを確認して一時領域を破棄します。稼働中に取得したコピーは本番移行に使えません。

## 承認後の作業

1. クラウドのホスト鍵を別経路で照合し、読み取り専用検査を行います。配備の承認後、配備ガイドに従い署名を検証し、専用アカウントと停止状態のサービスを準備します。同名パス、ユーザー、ユニットが既存なら中断します。既存サービスを停止しません。Linux側ではまだ認証情報と切替許可を設定しません。
2. **Windows停止と本番切替の明示承認後**に検証Botを正常停止し、自動起動元を確認します。停止していない場合は進めません。Windowsで次を実行します。

```powershell
python -m ops.transfer freeze data/live-test --dest data/handoff-final
Get-FileHash data/handoff-final/bot.sqlite3 -Algorithm SHA256
```

検証版のセッションロックを取得できない場合は失敗します。取得後に handoff.lock を残し、beta.7の bot.live からの再接続を拒否します。失敗時もフラグが残る場合があります。手動で旧版を起動しないでください。ホスト間でファイルロックは共有されないため、Discord Developer Portalで旧トークンを無効化し、新しいトークンはLinuxのroot専用 bot.env だけに設定します。Windowsには渡しません。

3. 最終出力の bot.sqlite3 と transfer.json は個人データです。照合済みSSH経由で新規の専用ディレクトリに転送し、所有者discordupdate、ディレクトリ0700、ファイル0600に設定します。元のSHA-256と受信側の値を別に照合します。Git、配布物、チャットには含めません。設定・活動・XP・通貨・所持品・ミッション・実績・称号・シーズン素材・公開設定・常設パネルとメッセージIDはDB内、標準素材は署名済みZIP内です。自動更新設定は移行せずOFFを保持します。
4. 以下は新規インストールが完了し、Botと両タイマーが停止中であることを確認した後の例です。GUILD_IDには同一サーバーのIDを指定します。作業中に旧世代を削除しません。

```bash
set -eu
cd /opt/discord-bot/current
root=/var/lib/discord-bot
dest=$root/stores/import-beta7
test ! -e /etc/discord-bot/cutover-approved
test ! -e "$dest"
sudo -u discordupdate .venv/bin/python -B -m ops.transfer stage "$root/handoff-final" --dest "$dest" --guild "$GUILD_ID"
sudo -u discordupdate .venv/bin/python -B -c 'from ops.common import Layout; from ops.update import smoke; import sys; l=Layout(); smoke(l,l.target(l.current),l.stores/"import-beta7",sys.argv[1])' "$GUILD_ID"
sudo -u discordupdate .venv/bin/python -B -c 'from ops.common import Layout; l=Layout(); l.point(l.live,l.stores/"import-beta7")'
```

5. Windows停止、旧トークン無効化、対象サーバー、移行検証、検知のみ、更新OFF、切替承認の全項目を確認します。管理者が sudoedit /etc/discord-bot/bot.env で認証情報を設定し、root所有0600を確認します。空の許可ファイルを sudo install -m 0600 /dev/null /etc/discord-bot/cutover-approved で作成してから配備ガイドの起動操作を行います。4コマンドと17のパネル専用機能、永続ボタン、投稿ID、役割、ログ、バックアップ、復元試験を照合します。パネルは新規作成しません。

## 障害時

切替前は未使用世代を隔離し、失敗原因を確認します。起動後に障害があれば当該Botと両タイマーだけを停止し、新しいDBを必ず保存します。書込み発生後に古いWindows DBへ戻すことは禁止します。最新DBから別世代へ復元・比較し、互換性がなければ保守を継続します。Windows再開も別承認とLinux停止、トークン再発行、最新データの照合後に限ります。起動ロックはその時点で解除します。
