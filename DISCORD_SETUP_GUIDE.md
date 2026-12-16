# Hibiki Beta.17 の接続

招待スコープは bot と applications.commands。Administrator は付与しません。基本権限はチャンネル閲覧、履歴閲覧、メッセージ送信、埋め込み、ファイル添付です。固定時だけ Pin Messages、装飾ロールを扱う場合だけ Manage Roles と適切な階層が必要です。旧版で付与した監査、処罰、投稿管理の権限は不要です。既存の付与状態は自動変更しません。

Gateway は Guilds、Guild Messages、Guild Voice States、Server Members、Message Content のみ。最後の2項目は開発者ポータルで有効にします。メンバー権限の再照合、装飾役職、VC参加状態、報酬の重複除外に使います。音声の接続や本文の永続保存は行いません。

対象サーバーに /admin、/menu、/help、/ping を同期します。残り16機能は本人用パネルから開きます。
