# LinkedIn Games リマインダー

Discord の `#linkedin-games` で、ゲーム開始から人の画像添付がまだ見つからないときに Katsunori さんに通知します。ゲーム日はロサンゼルスの現地日付で、開始は現地の午前 0 時です。日本では通常、夏時間は 16:00、冬時間は 17:00。切替日も、その日の午前 0 時に有効だったオフセットで計算します。

| 日本時間の確認枠 | 対象 |
| --- | --- |
| 22:00 | その日の夕方に始まったゲーム |
| 翌 08:00 | 同じゲーム |
| 翌 15:00 | 同じゲームの最後の確認 |

開始ちょうどの投稿も含め、対象チャンネルの履歴を新しい順に 100 件ずつ読みます。誰か一人でも画像を添付していれば、そのゲーム日の残りの通知を止めます。画像だけの投稿も対象です。本文、リンクのプレビュー、画像以外の添付、Bot・Webhook の投稿は対象外です。画像は添付の MIME タイプで判定し、タイプの省略時はファイル名の画像拡張子を使います。

## Discord の準備

1. Discord Developer Portal で専用の Application と Bot を作ります。Bot → Privileged Gateway Intents で **Message Content Intent** を有効にします。承認が必要な規模の Bot は承認を取得してください。この設定は REST API の添付情報にも必要です。
2. Guild Install のスコープを `bot` にしてサーバーへ招待します。対象チャンネルの Bot ロールに「チャンネルを見る」「メッセージ履歴を読む」「メッセージを送信」の 3 権限を与えます。他のチャンネルへのアクセスは不要です。
3. Discord の「詳細設定 → 開発者モード」をオンにします。`#linkedin-games` のメニューから「チャンネル ID をコピー」、Katsunori さんのプロフィールから「ユーザー ID をコピー」を選びます。非公開の環境別 Kustomize overlay で [設定](deploy/kustomization.yaml) の `DISCORD_CHANNEL_ID` と `DISCORD_USER_ID` にそれぞれ設定してください。通知でメンションを許可するのはこのユーザー ID だけです。

Discord 公式仕様の [Message Content](https://docs.discord.com/developers/events/gateway#message-content-intent)、[チャンネル権限](https://docs.discord.com/developers/resources/channel#get-channel-member-permissions)、[履歴と投稿](https://docs.discord.com/developers/resources/message#get-channel-messages) を参照してください。

## コンテナのビルドと承認後のリリース

PR・ブランチへの push ではイメージを公開しません。ビルドには GNU tar と [crane](https://github.com/google/go-containerregistry/releases)（検証版 v0.22.1）を使用します。公式 Python 3.12 slim-bookworm の固定 digest に `reminder.py` のみを追加し、非 root で動く Linux/amd64 イメージをローカルの tar に書き出して検証します。別アーキテクチャには `PLATFORM=linux/arm64` などを指定し、実行ノードと揃えてください。

```sh
sh build-image.sh /tmp/linkedin-games-reminder.tar
```

HomeLab のビルド・テストは上記コマンドを `orca-work run` で Kubernetes Job に渡します。ビルド時の GitHub 認証は不要です。ベースイメージの digest は更新時にレビューしてください。

所有者が非公開 PR をレビューしリリースを承認した後に、マージ済みコミットにリリースタグ（初版の例は `v0.1.0`）を付けます。そのタグのソースからビルドし、リリース担当者が GHCR のパッケージ書き込み権限でログインして、検証済み tar を明示的に公開します。資格情報はパスワード入力または標準入力から渡してください。

```sh
crane auth login ghcr.io -u "$GITHUB_USER"
crane push /tmp/linkedin-games-reminder.tar ghcr.io/kurotch-homelab/linkedin-games-reminder:v0.1.0
crane digest ghcr.io/kurotch-homelab/linkedin-games-reminder:v0.1.0
```

リリースタグは使い回さず、環境の GitOps PR でタグと公開後のイメージ digest を指定します。リポジトリやパッケージの公開範囲は所有者が別途管理します。

## HomeLab への設定と確認

Kubernetes 1.27 以降、`kubectl` の Kustomize、SQLite のファイルロックに対応した永続ストレージ（既定の StorageClass または PVC への明示指定）が必要です。実行イメージは前節で作成する GHCR パッケージです。非公開パッケージの pull には対象 namespace のレジストリ Secret `ghcr-pull` を使います。読み取り専用の資格情報を環境側で設定してください。

1. 利用する namespace に `linkedin-games-reminder` という Secret を用意します。キーは `DISCORD_BOT_TOKEN` です。HomeLab のシークレット管理経路を使用してください。以下は権限のある管理者が Bash から対話入力する例です。あらかじめ `NS` に対象 namespace を設定し、シェルのトレースを無効にしてください。

   ```bash
   set +x
   read -rsp 'Discord Bot token: ' reminder_token && echo
   printf '%s' "$reminder_token" | kubectl -n "${NS:?}" create secret generic linkedin-games-reminder --from-file=DISCORD_BOT_TOKEN=/dev/stdin
   unset reminder_token
   ```

2. 承認済みのリリースタグとイメージが揃ったら、[Application の例](examples/argocd-application.yaml) を HomeLab の GitOps PR でレビューします。Argo CD に非公開リポジトリの読み取り権限を設定し、環境の AppProject・namespace・設定済み overlay を指定します。Sync は手動で、CronJob は初期状態で停止しています。`kubectl kustomize deploy` で ConfigMap・PVC・CronJob の生成を確認できます。初期値の `args: []` は dry-run です。Secret の中身を Git に入れたり Job ログに出したりする必要はありません。
3. dry-run の CronJob が反映されたら、停止設定を維持したまま次の単発 Job で確認します。

   ```bash
   verification_job="linkedin-games-check-$(date +%s)"
   kubectl -n "${NS:?}" create job "$verification_job" --from=cronjob/linkedin-games-reminder
   kubectl -n "$NS" wait --for=condition=complete "job/$verification_job" --timeout=5m
   kubectl -n "$NS" logs "job/$verification_job"
   ```

   `image-found` は画像あり、`would-remind` は対象枠で画像なし、`no-image-outside-slot` は枠外で画像なしです。dry-run は通知枠や画像発見を記録しません。失敗時は Job ログの HTTP ステータス、Bot の権限、Intent、ID、PVC の書き込み権限を確認します。
4. 結果を確認したら、環境側で [CronJob](deploy/cronjob.yaml) の `suspend` を `false`、`args` を `["--send"]` に変更する GitOps PR で通知を有効にします。CronJob は日本時間の各枠の正時に起動し、開始遅延の許容は 10 分です。手動の送信モードは 22・08・15 時台のみ動作します。

送信時は「🎮 @Katsunori 今日ぶんの LinkedIn ミニゲーム、まだならひと息ついでに。リザルトもここへどうぞ。」と表示されます。表示名は Discord の設定に従います。

## 再実行と障害時の扱い

PVC の SQLite にチャンネル ID・ゲーム日・通知枠を記録します。送信直前にその枠を確保するため、同じ枠で Job が重なったり Discord の送信応答が途切れたりしても再通知を抑えます。`slot-already-claimed` は枠の確保済みを示します。送信が届いたか不明な場合や送信が拒否された場合、その枠は欠送になる可能性があります。次の枠は通常どおり判定します。PVC を消すと重複防止記録も消えます。

履歴取得・権限確認が失敗した場合は送信前に異常終了し、再試行で履歴を読み直します。送信モードで確認した画像は、後で削除されてもそのゲーム日が終わるまで記録されます。確認前に削除された画像や、履歴取得から送信までの間の投稿は検知できない場合があります。

オフラインテストは Python 標準ライブラリの `unittest` を使います。HomeLab ではリポジトリを Job 入力に置き、`orca-work run` 経由で `python3 -B -m unittest discover -v -s <Job内のソースディレクトリ>` を実行します。テストは Discord に接続しません。
