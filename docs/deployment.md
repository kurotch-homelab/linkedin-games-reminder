# Kubernetes で定時実行する

Kubernetes 1.27 以降を使います。先に[ローカルで dry-run](../README.md#手元で試す) を済ませてください。CronJob は初期状態では停止しており、手動で作る Job も dry-run で動きます。

1. [リリース手順](release.md) にある Actions の Summary から `ghcr.io/…@sha256:…` を取得します。環境用のチェックアウトで [CronJob の image](../deploy/cronjob.yaml) をその値に変更します。ローカルクラスタなら、別途ビルドした `linkedin-games-reminder:local` を各ノードにロードして使えます。
2. [設定ファイル](../deploy/kustomization.yaml) の `DISCORD_CHANNEL_ID` と `DISCORD_USER_ID` に Discord からコピーした ID を指定します。実際の値は環境ごとに管理してください。非公開イメージを使う環境だけ、Pod にそのレジストリ用の `imagePullSecrets` を追加します。
3. SQLite のファイルロックが使える永続ボリュームを用意します。サンプルの PVC は既定の StorageClass を使います。次の例は Bash 用です。作成済みの namespace を指定し、そこに Bot トークンを登録します。

   ```bash
   read -rp 'Namespace: ' NS
   set +x
   read -rsp 'Bot トークン: ' reminder_token && echo
   printf '%s' "$reminder_token" | kubectl -n "${NS:?}" create secret generic linkedin-games-reminder --from-file=DISCORD_BOT_TOKEN=/dev/stdin
   unset reminder_token
   ```

4. リポジトリ直下で `kubectl kustomize deploy` の出力を確認します。直接管理する場合は `kubectl -n "$NS" apply -k deploy` で反映します。Argo CD を使う場合は、[Application の例](../examples/argocd-application.yaml) のリポジトリ URL・コミット・パス・namespace を環境用の値に合わせ、差分を確認して手動 Sync します。
5. 停止中の CronJob から確認用 Job を作ります。

   ```bash
   job="linkedin-games-check-$(date +%s)"
   kubectl -n "$NS" create job "$job" --from=cronjob/linkedin-games-reminder
   kubectl -n "$NS" wait --for=condition=complete "job/$job" --timeout=5m
   kubectl -n "$NS" logs "job/$job"
   ```

6. 判定を確認したら、CronJob の `args` を `["--send"]`、`suspend` を `false` に変更して反映します。起動は日本時間の 22:00・08:00・15:00 で、遅延は 10 分まで許容します。

## 再試行と記録

Bot は履歴を 100 件ずつ読み、権限や取得に問題があれば送信前に停止します。送信直前に「チャンネル・ゲーム日・時刻」の組を SQLite に保存するため、応答が途切れても同じ枠では再送しません。hikari の接続エラー・5xx 応答の自動再試行を無効にし、送信には枠ごとに固定した nonce を付けます。Discord が 429 で送信を拒否した場合は、hikari が待機後に同じ nonce で試行することがあります。`slot-already-claimed` はその枠がすでに確保されたことを示します。実際に送信が届いたかはチャンネルで確認してください。PVC を削除するとこの記録も消えます。

送信モードで一度見つけた画像は、投稿が後で削除されても、そのゲーム日の通知を止めます。最初の確認前に削除された画像や、履歴を読んでから送信するまでの間に投稿された画像は見逃す場合があります。
