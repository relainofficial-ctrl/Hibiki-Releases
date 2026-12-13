# バックアップと障害復旧

## 定期処理

日本時間0・6・12・18時にバックアップタイマーを実行します。停止中に経過した実行時刻はPersistentタイマーで復帰時に補います。停止していた時刻のDBは再現しません。直近4点、日別14、ISO週別8、月別12の各最新分の和集合を保持します。手動、更新準備前、正常停止後の最終バックアップは通常の自動削除対象外です。旧リリース・旧DBも自動削除しません。空き容量を監視してください。

[SQLiteオンラインバックアップAPI](https://docs.python.org/3.12/library/sqlite3.html#sqlite3.Connection.backup) を使い、書き込み中のDBから整合したコピーを作ります。元のWALとSHMを稼働中に分割コピーしません。SQLiteのintegrity_check、foreign_key_check、サーバーID、ファイル別SHA-256を照合後に保存します。DBはサーバー設定、プロフィール、所持品、実績・称号、シーズン画像、各キューと台帳を含みます。固定素材は assets、運用設定は settings.json、版とハッシュは index.json に保存します。認証用bot.envは含みません。ハッシュは破損検出用です。

## 手動作成と一時復元

```bash
sudo systemctl start discord-bot-backup.service
sudo systemctl status discord-bot-backup.service
sudo ls -lt /var/lib/discord-bot/backups
mgr=/usr/local/lib/discord-bot
sudo -u discordupdate "$mgr/python" -I -B "$mgr/ops/entry.py" manual
sudo -u discordupdate "$mgr/python" -I -B "$mgr/ops/entry.py" restore-test /var/lib/discord-bot/backups/対象名
```

restore-test はバックアップ配下の一時ディレクトリだけに展開して検査します。成功時は保存元の版を出力します。DB本体とliveリンクは変更しません。定期バックアップ時にも実施します。

## データ復旧の判断

1. 原因と最終処理時刻を記録し、対象Botの両タイマーを止めます。進行中の更新、control/transaction.json の有無を確認し、更新中なら先に [更新中断手順](UPDATE_ROLLBACK_GUIDE.md) に従います。異常DBを上書きしません。
2. Botを停止し、現行リリースとliveの実体、DB・WAL・SHMを含むディレクトリ全体を別名で保全します。空き不足時は別の保護済み媒体を使います。設定と鍵は個別に保管します。
3. 目的の版、サーバーID、復旧点、欠落する可能性のある期間を確認します。復旧候補を一時復元し、同じ版のコードと組み合わせてテストします。バックアップ以降のユーザー活動がある場合は差分の照合と運用者の承認まで本番を切り替えません。
4. 復元先は新規の /var/lib/discord-bot/stores/復旧名 に限定します。検証済みの単独DBを bot.sqlite3 として配置します。所有者 discordupdate、グループ discordbot、ディレクトリ0770、DB0660。古いWAL・SHMは混ぜません。固定素材は信頼済みの該当リリースと照合します。更新予約は引き継ぐ前に確認し、自動更新はOFFにします。
5. 停止中にだけ新規リンクを作り、確認済みのリリースとDB世代へ切り替えます。下記は復旧承認後の例です。リンク先の実体を確認してから実行してください。

```bash
sudo -u discordupdate ln -s /var/lib/discord-bot/stores/復旧名 /var/lib/discord-bot/live.restore
sudo -u discordupdate mv -T /var/lib/discord-bot/live.restore /var/lib/discord-bot/live
sudo -u discordupdate ln -s /opt/discord-bot/releases/対象版 /opt/discord-bot/current.restore
sudo -u discordupdate mv -T /opt/discord-bot/current.restore /opt/discord-bot/current
```

6. 起動後にサーバーID、DB検査、経験値と通貨の台帳、報酬受取、ロール同期、シーズン配布、定期レポートの送信済み識別子を確認します。過去のDBに戻すと外部に送信済みの通知や付与イベントが再処理される可能性があります。状態照合完了までタイマーを再開しません。

旧版の既存DBを初回移行する場合は、元サービスを停止する作業の許可を別途得てから一貫したコピーを作り、元データを保全します。新規配備で作成した空DBを上書きせず、上記の新しい世代にコピーし、複製側でのみ移行を確認してください。

## 障害対応

- ディスク空きが512 MiB未満になると監視プロセスがBotを停止します。容量を確保後、原因を記録し、必要なら対象ユニットだけ reset-failed して起動します。
- 終了コード2は認証・設定を確認します。通常の異常終了時は15秒後に再起動し、300秒に5回までに制限します。Discord再接続と未処理キュー再開には既存の処理を使います。
- バックアップが同一サーバー内だけにある場合、サーバー消失に対応できません。完成済みのフォルダごと暗号化し、別ホストやオブジェクトストレージへ複製できる構成です。外部への送信処理・認証情報は未設定です。
