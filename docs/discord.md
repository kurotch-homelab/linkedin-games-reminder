# Discord の設定

1. [Developer Portal](https://discord.com/developers/applications) で **New Application** を選び、アプリ名を決めます。左側の **Bot** でトークンを発行し、パスワードマネージャーなどに保存してください。README の入力欄に使うのはこの Bot トークンです。
2. **Bot → Privileged Gateway Intents** の **Message Content Intent** をオンにして保存します。画像の添付情報もこの設定の対象です。REST API で履歴を読む場合にも必要で、認証済みアプリでは Discord の承認を受けてください。メンバー一覧やプレゼンスの Intent は使いません。[Discord の Intent 仕様](https://docs.discord.com/developers/events/gateway#message-content-intent)
3. **Installation** で **Guild Install** を選び、スコープに `bot` を指定します。インストールリンクを開き、管理するサーバーに Bot を追加します。対象のテキストチャンネルで、Bot に **チャンネルを見る**、**メッセージ履歴を読む**、**メッセージを送信** の 3 権限を付けます。チャンネルに個別の権限設定がある場合はそこで許可してください。[Discord の Bot 作成ガイド](https://docs.discord.com/developers/quick-start/getting-started)
4. Discord の **ユーザー設定 → 詳細設定 → 開発者モード** をオンにします。対象チャンネルのメニューで **チャンネル ID をコピー**、通知したいメンバーのプロフィールで **ユーザー ID をコピー** を選び、[手元で試す](../README.md#手元で試す) に戻ります。

設定の確認に失敗したら、`Discord HTTP 401` はトークン、`403` または `missing channel permissions` は対象チャンネルでの Bot の権限、`enable Message Content Intent` は Intent の設定を確認してください。hikari の RESTApp は実行のたびに REST API で Bot 自身のメンバー情報、サーバーのロール、チャンネルの権限上書きを取得し、履歴を読む前に実効権限を計算します。Gateway への常時接続は不要です。履歴を読む権限がないと、投稿があっても Discord が空の一覧を返すことがあるためです。[Discord の権限計算](https://docs.discord.com/developers/topics/permissions#permission-overwrites)・[メッセージ履歴の取得](https://docs.discord.com/developers/resources/message#get-channel-messages)
