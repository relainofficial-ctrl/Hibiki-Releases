> 以下は旧版の運用資料です。Beta.17の直接更新には UPDATE24_RESULT.md と MIGRATION_PLAN.md を優先してください。

# Ubuntu / Debian 配備手順

Hibiki v0.1.0-beta.7。既存サービスから分離し、切替承認までインストールや起動は行いません。Windows検証版が稼働中の場合は [移行計画](MIGRATION_PLAN.md) を優先してください。

事前調査はホスト鍵照合後に一般ユーザーで bash deploy/preflight.sh を実行します。結果にはサービス名が含まれるため公開しないでください。

## 1　事前確認

- Ubuntu / Debian、systemd、x86_64 または aarch64、OpenSSL 3、Python 3.12、venv、CA証明書、tzdata、Noto Sans CJK が必要です。Pythonと仮想環境は /home や /root の外に置きます。
- 既存サービス、既存の discordbot / discordupdate ユーザー・グループ、同名のsystemdユニット、以下のディレクトリがないことを確認します。競合時は作業を止めます。旧版からの移行は [バックアップ・復元](BACKUP_RECOVERY_GUIDE.md) を参照してください。
- 空き容量はコード側800 MiBと安全域512 MiB、データ側はDB複数世代・素材・ログ・保守用の余裕が必要です。既存サービスへの影響を避けるため、導入前にCPU・メモリ・ディスクとaptの変更案を確認します。共有ホストのカーネル・CPU・ディスクは共有されます。
- 自動更新の配布元は匿名読み取り可能なGitHubの公開リポジトリです。外向きHTTPSを許可します。受信用ポートの追加は不要です。

```bash
cat /etc/os-release
uname -m
df -h /opt /var /tmp
command -v python3.12
python3.12 -I -c 'import sys,ssl,sqlite3,venv,ensurepip; print(sys.version,sqlite3.sqlite_version)'
openssl version
systemctl --version
apt-cache policy python3.12 python3.12-venv
apt-get -s install --no-upgrade --no-remove --no-install-recommends fonts-noto-cjk
```

Ubuntuではディストリビューションの署名済みリポジトリに候補がある場合に限り、変更案を確認後、バージョン指定の python3.12 と python3.12-venv を導入します。Debianでも対象版に候補があれば同様です。候補のないDebianやUbuntuでは別リリースのOSパッケージを混ぜず、公式CPython 3.12系の検証済みソースを専用prefixでビルドします。

```bash
# 検証済みソースの展開先で実施
./configure --prefix=/opt/cpython-3.12 --with-ensurepip=install
make -j2
sudo make altinstall
/opt/cpython-3.12/bin/python3.12 -I -c 'import ssl,sqlite3,venv,ensurepip'
```

[Python公式のUnix導入手順](https://docs.python.org/3.12/using/unix.html) に従い標準Python、alternatives、OS全体を変更しません。専用ビルドのセキュリティ更新は運用者が管理します。

## 2　信頼の準備

[署名管理](SECURITY_CHECKLIST.md) に従い公開鍵を配布経路とは別に照合し、root所有の安全な場所へ保存します。信頼済みのソースからインストーラー、ops、deployの内容をレビューします。未検証ZIPから取り出したスクリプトをrootで実行しないでください。

配布ディレクトリに discord-bot.zip、manifest.json、manifest.sig を置きます。同梱の公開鍵は照合用です。署名者から別経路で得た信頼済みの公開鍵で下記の検証を行い、成功後にのみ展開します。

```bash
cd /srv/release
set -eu
openssl pkeyutl -verify -pubin -rawin -inkey /srv/trust/release.pub -sigfile manifest.sig -in manifest.json
python3.12 -I - <<'PY'
import hashlib,json,pathlib
p=pathlib.Path('discord-bot.zip')
m=json.loads(pathlib.Path('manifest.json').read_bytes())
if m['version']!='v0.1.0-beta.7' or m['archive']!=p.name or hashlib.sha256(p.read_bytes()).hexdigest()!=m['sha256']:
    raise SystemExit('package rejected')
PY
test ! -e /srv/hibiki-verified
python3.12 -I -m zipfile -e discord-bot.zip /srv/hibiki-verified
cd /srv/hibiki-verified
```

正式な署名工程は [更新手順](UPDATE_ROLLBACK_GUIDE.md) に記載しています。

## 3　インストール

以下の絶対パス、リポジトリ、サーバーIDは例です。事前に別の検証環境で試してください。

```bash
bash -n deploy/install.sh
sudo bash deploy/install.sh /usr/bin/python3.12 /srv/release /srv/trust/release.pub OWNER/REPO v0.1.0-beta.7 123456789012345678
# 従来のトークンは入力しない
```

初回は実行専用アカウント2つ、専用ディレクトリを作成します。フォント不足時のみaptで fonts-noto-cjk の追加を求めます。署名・ハッシュ検証、venv、バイナリ依存の導入、pip check、SQLite初期化、一時DBでのモジュール起動、systemd検査を行い、ユニットを登録します。自動起動は無効のままです。切替承認ファイルの作成と有効化は移行後の別作業です。同一設定で完了済みの場合は再作成しません。構成が異なる場合や不完全なデータが残った場合は安全のため停止します。

| 場所 | 用途 |
| --- | --- |
| /opt/discord-bot/releases/版 | 本体・版ごとの .venv |
| /opt/discord-bot/current | 現行版へのリンク |
| /var/lib/discord-bot/stores/世代 | SQLiteとWAL |
| /var/lib/discord-bot/live | 使用中のDB世代へのリンク |
| /var/lib/discord-bot/backups | 更新ユーザー専用バックアップ |
| /var/lib/discord-bot/control | 更新側の状態・ロック・中断記録 |
| /var/lib/discord-bot/inbox | Bot側の承認設定・応答・障害メモ |
| /var/log/discord-bot | Botログ。2,000,000バイトで回転、5世代 |
| /etc/discord-bot | root専用 bot.env、公開鍵、固定リポジトリ、初期配布物 |
| /usr/local/lib/discord-bot | root管理の固定ランチャーと更新プログラム |

## 4　起動と確認

[Discord設定](DISCORD_SETUP_GUIDE.md) の完了後に実施します。

```bash
# 空のDBで新規起動する場合も、承認後にのみ認証情報と切替許可を設定します。
sudo systemctl enable --now discord-bot.service
sudo systemctl status discord-bot.service
sudo systemctl start discord-bot-backup.service
sudo systemctl enable --now discord-bot-backup.timer discord-bot-update.timer
systemctl list-timers 'discord-bot-*'
sudo journalctl -u discord-bot.service -n 40 --no-pager
```

運用担当者は [実機チェックリスト](LIVE_TEST_CHECKLIST.md) を記録します。systemdの実行中表示だけではDiscord接続を確認できません。起動失敗時は設定、権限、ディスク、ログを確認し、原因解消後に該当ユニットのみ reset-failed と start を実行します。停止は `sudo systemctl stop discord-bot.service` です。保守中は先に両タイマーを停止し、進行中の更新・バックアップの終了を確認します。
