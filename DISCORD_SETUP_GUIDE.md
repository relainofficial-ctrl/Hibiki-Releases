# Discord実接続の準備

1. 専用の検証用Discordサーバーとアプリを用意し、Developer PortalのBot設定で Server Members Intent と Message Content Intent を有効にします。Guilds、Guild Members、Guild Moderation、Guild Messages、Guild Voice States、Message Content をコード側で要求します。Presenceは不要です。[Gatewayの公式説明](https://docs.discord.com/developers/events/gateway) も参照してください。
2. サーバーインストールのスコープに bot と applications.commands を指定します。BotにAdministratorを与えません。利用者のコマンド使用とBotのチャンネル閲覧、送信、埋め込み、ファイル添付、履歴閲覧を必要な場所だけ許可します。音声接続、録音、音声解析は行いません。
3. 検知の監査には監査ログ閲覧、装飾ロールの同期にはロール管理と対象より上のBotロールが必要です。装飾ロールに権限を設定しません。テスト段階でキック・BAN・タイムアウト・削除権限は付与しません。定期レポート先は管理者とBotのみが閲覧可能な通常テキストチャンネルです。
4. 開発者モードでサーバーIDを確認します。端末で `sudoedit /etc/discord-bot/bot.env` を使って DISCORD_TOKEN、GUILD_ID、BOT_NAME を設定します。トークンをチャット・コマンド引数・ログ・リポジトリへ入力しません。LIVE_MODERATION_VERIFIED は 0 を維持します。環境ファイルの所有者はroot、モードは0600です。サーバーIDはインストール時と一致させます。
5. Botを対象サーバーへ招待します。同一トークンの他プロセスが停止していることを確認します。起動すると対象サーバーの同じアプリのコマンドを同期します。専用アプリを使用してください。
6. 管理者・一般ユーザーの両方で [実機チェックリスト](LIVE_TEST_CHECKLIST.md) を実施します。通常コマンドは本人向け、運用・分析は実行者かつ管理者だけが操作できます。更新通知は初期ONで所有者DMを使用します。DM拒否時は管理パネルを確認します。

本運用への切り替えは実機検証後に別途判断します。既存設定が本運用でも、環境側の許可がない起動では処罰を抑止します。解除前にDBの既存設定と権限を確認してください。
