> 以下は旧版の運用資料です。Beta.17の直接更新には UPDATE24_RESULT.md と MIGRATION_PLAN.md を優先してください。

# 運用前セキュリティ確認

## 信頼の設定

- [ ] レビュー済みの専用端末でEd25519鍵を作成。秘密鍵と復旧用コピーは制限された保管先に保護し、リポジトリ・サーバー・配布物に入れない
- [ ] 公開鍵を異なる経路で照合し、対象サーバーの /etc/discord-bot/release.pub をroot所有にする
- [ ] GitHubの release Environment に承認者を設定。署名用の RELEASE_ED25519_PEM は環境シークレット、公開鍵 RELEASE_PUBLIC_PEM は環境変数として登録。タグ作成・ワークフロー・本番環境の変更権限を限定
- [ ] GitHub ActionsからDiscordトークンを参照しない。配布依存と更新プログラムをレビュー。鍵漏洩時は更新タイマーを停止し、鍵を別経路で交換する

```bash
# 署名専用端末の、Git管理外にある空の保護ディレクトリ
umask 077
openssl genpkey -algorithm ED25519 -out release-private.pem
openssl pkey -in release-private.pem -pubout -out release.pub
openssl pkey -pubin -in release.pub -outform DER | openssl dgst -sha256
```

[OpenSSLの署名手順](https://docs.openssl.org/3.0/man1/openssl-pkeyutl/) に従い、manifest.json のバイト列をEd25519で検証します。SHA-256の照合は署名検証の後に行います。初回のインストーラーと運用プログラムも別途信頼できる入手元でレビューしてください。

## Linux

- [ ] git、Bot、更新、バックアップでrootログインを常用しない。discordbot と discordupdate はログイン不可・sudo権限なし。共通グループはこの2アカウントだけ
- [ ] /etc/discord-bot/bot.env はroot所有0600。トークンを表示するコマンド、画面共有、シェル履歴、デバッグログを避ける
- [ ] 更新用アカウントはコードとDBを扱う信頼境界に含む。Bot側からcurrent、署名鍵、制御領域、バックアップを書き換えられないことを確認
- [ ] サービスの保護、再起動制限、コアダンプ禁止、メモリ制限、ディスク余裕を確認。既存サービスのポート・ファイアウォールを変更しない
- [ ] 個人データを含むバックアップを暗号化・アクセス制限して別媒体に複製し、復元試験を実施

```bash
sudo stat -c '%a %U %G %n' /etc/discord-bot/bot.env /var/lib/discord-bot/backups
sudo -u discordbot test ! -w /opt/discord-bot
sudo -u discordbot test ! -w /var/lib/discord-bot/control
sudo -u discordupdate test ! -r /etc/discord-bot/bot.env
sudo systemd-analyze security discord-bot.service discord-bot-update.service
```

同一ホスト上で更新アカウントが侵害されるとコードやデータも影響を受けます。署名は正規の配布物を判別するための対策です。OSと依存関係の保守、権限管理、外部バックアップを併用してください。
