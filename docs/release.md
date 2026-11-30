# CI とコンテナのリリース

**ビルドを担当するのは GitHub Actions です。** [CI ワークフロー](../.github/workflows/ci.yml) は PR ごとに単体テストを行い、Kustomize の出力を Kubernetes 1.27 のスキーマで検証します。同じソースから Linux/amd64 と Linux/arm64 のイメージを作り、ネットワークを切ったコンテナ内で CLI と単体テストを実行します。PR のビルドに Discord トークンやレジストリへの書き込み権限は使いません。

## 手元で同じイメージを作る

Python 3.11 または 3.12 の pip3、GNU tar、GNU install、[crane v0.22.1](https://github.com/google/go-containerregistry/releases/tag/v0.22.1) を用意します。リポジトリ直下で次を実行すると、固定 digest の Python イメージにアプリ・ライセンスと対象 CPU 用の依存パッケージを加えた tar ができます。

```sh
PLATFORM=linux/amd64 sh build-image.sh /tmp/reminder.tar
docker load -i /tmp/reminder.tar
docker run --rm --network none linkedin-games-reminder:local python -B /app/reminder.py --help
```

arm64 用は `PLATFORM=linux/arm64` を指定します。コンテナを実行するには同じアーキテクチャのホストかエミュレーターが必要です。

## GHCR に公開する

1. 所有者が PR をレビューしてマージし、リポジトリの公開範囲を public にしたあと、既定ブランチに含まれるレビュー済みコミットに新しい `vX.Y.Z` タグを付けます。
2. そのタグを指定して GitHub の **Releases → Draft a new release → Publish release** から正式版を公開します。[リリースワークフロー](../.github/workflows/release.yml) は公開イベントで起動し、タグの形式・対象コミット・既定ブランチの履歴を検証します。タグだけを push してもイメージは公開されません。
3. タグのソースで CI を再実行し、テストした二つのイメージを GHCR に送ります。`packages: write` を使うのは最後の公開 Job だけです。公開先は `ghcr.io/<所有者>/<リポジトリ>:vX.Y.Z`、このリポジトリでは `ghcr.io/kurotch-homelab/linkedin-games-reminder` です。
4. **Actions → Publish release to GHCR → Summary** でタグとマルチアーキテクチャイメージの digest を確認し、環境の [CronJob](../deploy/cronjob.yaml) に `ghcr.io/…@sha256:…` を設定してください。GHCR パッケージの公開範囲はリポジトリと別に確認します。

依存関係を更新するときは、[requirements.in](../requirements.in) を編集して `uv pip compile --universal --python-version 3.11 --generate-hashes --no-header requirements.in -o requirements.txt` でロックファイルを再生成します。ローカル、CI、リリースイメージで同じバージョンとハッシュを使います。
