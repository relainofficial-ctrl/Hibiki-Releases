# リリース・更新・切り戻し

## 公開担当者の作業

1. [セキュリティ確認](SECURITY_CHECKLIST.md) の署名鍵、保護タグ、release環境の承認者を設定します。初期配備用に信頼済みのソースと公開鍵を別経路で検証します。
2. bot/__init__.py の版、テストの期待値、RELEASE_NOTES.md を更新します。対象変更をコミットしてレビューします。ローカル生成は次のコマンドです。Git追跡対象の許可リストからファイルを読み込むため、レビュー済みのクリーンな作業ツリーを使います。

```bash
python3.12 -m ops.release --output release-out --tag v0.1.0-beta.1
```

3. 本番署名をオフラインで行う場合は、保護された端末で同じコマンドに `--sign /保護場所/release-private.pem` を付けます。秘密鍵の中身をコマンドに渡しません。署名済みのmanifestと配布ファイルを次の手順で検査します。

```bash
cd release-out
openssl pkeyutl -verify -rawin -pubin -inkey /信頼済み/release.pub -in manifest.json -sigfile manifest.sig
sha256sum -c SHA256SUMS
```

4. GitHubへの公開が承認された後、対象タグのpushで .github/workflows/release.yml が起動します。Ubuntu・Windowsテスト、依存関係検査、Linuxのユニット検査、ZIP展開テストが通過した場合のみ公開ジョブで署名し、GitHub Releasesへ4ファイルを公開します。betaはプレリリースとして扱います。CIは今回未実行です。

## 運用担当者の操作

- `/admin` →「運用・更新」で現在版、署名確認済みの最新版、更新内容、確認時刻、予約、障害履歴、バックアップ、ストレージを確認します。所有者へのDMは初期ON。Stableは正式版のみ、Betaはベータと正式版が対象です。初期設定はStable、自動適用OFF、時間帯03時〜05時 JSTです。
- 「設定」でチャンネル、時刻、自動適用、通知を変更します。変更時は予約を解除します。「更新要求・予約」で対象版を指定し、日時欄が空なら次回確認時、入力時は指定日時以降に実行します。承認は表示した版に限定し、より新しい版へ自動で読み替えません。手動承認は自動適用時間帯に制約されません。
- タイマーは5分間隔で起動し、通常のリリース照会は30分間隔です。設定変更や適用時刻には再確認します。[GitHub Releases API](https://docs.github.com/en/rest/releases/releases) の直近最大100件から対象を選びます。非公開リポジトリと独自配布URLには対応しません。
- 更新用サービスが固定のGitHubリポジトリから署名済みmanifestを取得し、公開鍵とSHA-256で検証します。DiscordからURL、パス、コマンドは指定できません。

## 切替手順と中断

1. 配布物の真正性・空き容量を確認し、排他ロックを取得。稼働中のオンラインバックアップ、新版専用ディレクトリへの展開、venv、依存関係検査、複製DBの移行試験、全テストを行います。この間は旧版が稼働します。
2. 管理側が永続ジャーナルに停止要求を書き、非rootランチャーがBotを正常停止します。停止応答を取得後、最終バックアップを作成し、新しいDB世代だけを移行します。別の使い捨てコピーでモジュール・コマンドの起動を確認します。
3. current と live を順に切り替え、保守用プロセスでDB・Gateway・対象ギルドを確認します。保守中のGatewayには報酬やモデレーションの処理を登録しません。成功時だけジャーナルを消し、通常処理を起動します。停止中に受信しなかった活動は加算しません。
4. 停止前の検証失敗では現行版を維持します。停止後の移行・起動前検査・接続確認の失敗時は、旧版と移行前の旧DB世代に戻します。進行中の電源断はジャーナルを検知し、次の更新タイマーで復旧します。同じ版・設定で適用失敗を繰り返さず、原因解消後に再承認します。
5. 更新確定後の異常はsystemdで新版の再起動を試みます。通常起動で書き込みが始まった可能性があるため、この段階では自動で過去のDBに戻しません。通常のコマンド同期は保守用プロセスの終了後です。

## 自動復旧ができない場合

```bash
sudo systemctl status discord-bot.service discord-bot-update.service
sudo journalctl -u discord-bot-update.service -n 40 --no-pager
sudo readlink -f /opt/discord-bot/current /var/lib/discord-bot/live
sudo ls -la /var/lib/discord-bot/control
```

専用タイマーを停止し、更新サービスの終了を確認します。保守ジャーナルは手で削除しません。ランチャーを起動した状態で、未確定の更新だけを再度復旧するには次を実行します。

```bash
mgr=/usr/local/lib/discord-bot
sudo -u discordupdate "$mgr/python" -I -B "$mgr/ops/entry.py" recover
```

旧DBの整合性検査不合格、停止応答なし、鍵やリンクの不一致があれば、そのまま保守を維持します。データとログを保全し、[復元手順](BACKUP_RECOVERY_GUIDE.md) に従って判断します。手動復旧手順の変更が必要な場合はジャーナルを含めて管理者が再確認します。固定の更新プログラム、systemd、信頼鍵は自動更新対象外です。変更時は運用者が別途レビューし、サービス保守時間に反映します。
