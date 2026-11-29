# LinkedIn Games リマインダー

Discord で LinkedIn Games の結果を共有しているサーバー向けの非公式 Bot です。ゲームが切り替わってから画像が見つからないときだけ、指定した一人に声をかけます。

> 🎮 @通知先 LinkedIn Games の結果を共有しませんか？ 遊び終わったら、結果画面のスクリーンショットをここに貼ってください。

ゲームの一日はロサンゼルスの午前 0 時に始まります（日本では夏時間中は 16 時、冬時間中は 17 時）。Bot が確認するのは **日本時間の 22 時、翌朝 8 時、翌日 15 時**。開始時刻ちょうどを含め、対象チャンネルで誰かが画像を添付すると、そのゲーム日の残りの通知は止まります。画像だけの投稿も対象です。本文だけの投稿、リンクのプレビュー、Bot や Webhook の投稿は数えません。

## 手元で試す

1. [Discord の設定手順](docs/discord.md) に沿って Bot を招待し、トークン、対象チャンネルの ID、通知したい人のユーザー ID を用意します。
2. チェックアウトしたリポジトリの直下で Bash を開きます。Python 3.11 または 3.12 とタイムゾーンデータを使います。次のコマンドが `OK` を返せば準備完了です。

   ```bash
   python3 -c 'from zoneinfo import ZoneInfo; ZoneInfo("America/Los_Angeles"); ZoneInfo("Asia/Tokyo"); print("OK")'
   ```

   `ZoneInfoNotFoundError` が出たら、同じシェルで `python3 -m venv .venv && source .venv/bin/activate && python3 -m pip install tzdata` を実行してください。

3. 次のコマンドで実際のチャンネルを一度読みます。トークンの入力は画面に表示されません。`STATE_DB` は書き込み可能な SQLite ファイルの保存先です。

   ```bash
   set +x
   read -rsp 'Bot トークン: ' DISCORD_BOT_TOKEN && echo
   read -rp 'チャンネル ID: ' DISCORD_CHANNEL_ID
   read -rp '通知先ユーザー ID: ' DISCORD_USER_ID
   export DISCORD_BOT_TOKEN DISCORD_CHANNEL_ID DISCORD_USER_ID
   mkdir -p .state
   export STATE_DB="$PWD/.state/reminder.sqlite3"
   python3 reminder.py --dry-run
   ```

| 初回の出力 | 意味 |
| --- | --- |
| `image-found` | 今回のゲーム日の画像が見つかりました。 |
| `would-remind` | 画像はまだなく、今は通知する時間帯です。 |
| `no-image-outside-slot` | 画像はまだなく、今は通知する時間帯の外です。 |

dry-run は何時でも試せます。メッセージの送信や通知済みの記録は行いません。たとえば、テスト用チャンネルに人が画像を添付してもう一度実行すると、`image-found` を確認できます。試し終えたら `unset DISCORD_BOT_TOKEN` でトークンを環境から外してください。

## 定時運用と開発

- [Kubernetes・Argo CD で定時実行する](docs/deployment.md)
- [GitHub Actions の CI とコンテナのリリース](docs/release.md)
- Bot を用意せずに判定をテストするには、リポジトリ直下で `python3 -m unittest -v` を実行してください。
- [ライセンス（MIT）](LICENSE)
