# セットアップガイド

## 前提条件

- Docker と Docker Compose v2
- 初期化スクリプトを個別実行する場合は Python 3.12+
- ローカル開発・テストを行う場合は mise 2026.11.14 以降。Python、Node.js、uv はルートの `mise.toml` で固定し、npm は Node.js 同梱版を使用します。
- 結合テストを行う場合は runn

## Docker Compose で起動

```bash
cp .env.example .env
```

`.env` の `REDMINE_SECRET_KEY_BASE` を十分に長いランダム値へ変更し、プロビジョニングを含む初期化スクリプトを実行します。

```bash
./scripts/init.sh
```

`scripts/init.sh` はRails bootstrapでトラッカー・ロール・ワークフローを準備した後、`scripts/init_redmine.py`で必要なリソースを確認します。通常実行は旧フィールドやチケットを削除しません。トラッカー ID 用の環境変数は不要です。

`HTTP_PROXY` / `HTTPS_PROXY` が設定された環境にも対応しています。リモート Redmine へは環境のプロキシを利用し、`localhost` およびループバック IP への初期化通信は認証情報をプロキシへ送らず直接接続します。

旧要否フィールドの破壊的移行は通常初期化と分離されています。実行前に[バックアップ・停止時間・復旧手順](redmine.md#初期化)を確認してください。

```bash
./scripts/init.sh --tracker-migration
```

## アクセス先

| サービス | URL |
|---|---|
| ポータル | http://localhost:3001 |
| Backend API / Swagger UI | http://localhost:8000/docs |
| Backend health | http://localhost:8000/health |
| Redmine | http://localhost:3000 |
| Grafana Alloy status | http://localhost:12345 |

ポータルには Redmine アカウントでログインします。Redmine の初期管理者は初回ログイン後にパスワード変更が必要です。

Alloyの外部OTLP/HTTP転送先は `.env` の `EXTERNAL_OTLP_ENDPOINT` で指定します。既定の `.invalid` URLは設定漏れを明示するためのプレースホルダーなので、実際の可観測性基盤のベースURLへ変更してください。

## ローカル開発

```bash
mise install
mise run setup
mise exec -- uv run --locked uvicorn backend.app:app --reload --host 0.0.0.0 --port 8000
```

Frontend:

```bash
mise exec -- npm --prefix frontend run dev
```

Vite の開発サーバーは `/api` を `http://localhost:8000` へプロキシします。

### ツール・依存関係の更新

新しいバージョンを選ぶ際は、公開から7日以上経過した安定版を使います。
mise は `minimum_release_age = "7d"`、uv は `exclude-newer = "7 days"`、
npm は `frontend/.npmrc` の `min-release-age=7` を使います。
mise の完全固定バージョンは設定による待機期間の対象外なので、固定値を変えるときは公式公開日を確認し、
Dockerfile と `frontend/package.json` の対応するバージョンも揃えます。

```bash
mise exec -- uv lock --upgrade
mise exec -- npm --prefix frontend update --package-lock-only --ignore-scripts
mise run setup
mise run test
```

ロックファイルの変更をレビューし、導入時はロック済み依存関係を再現します。
この待機期間は Redmine などのコンテナタグや Helm チャートには適用されません。

## テスト

```bash
# バックエンド単体・APIテスト、フロントエンドテストと本番ビルド
mise run test
```

ブラウザーE2Eを初めて実行する場合は、ブラウザーをインストールします。

```bash
make e2e-install
```

E2Eでは `.env` の `TEST_SALES_USERNAME/PASSWORD`、`TEST_SUPPORT_USERNAME/PASSWORD`、`TEST_ADMIN_USERNAME/PASSWORD` を読み込みます。対応する `E2E_<ROLE>_USERNAME/PASSWORD` を実行環境へ設定すると、その値を優先します。検証ユーザーを作成するには `ENABLE_TEST_USERS=true` で Redmine 初期化を実行してください。

```bash
# 機能観点ごとのE2E（フルシナリオを除く）
make e2e-focused

# 業務フロー全体のE2E
make e2e-full

# Backend、Frontend、ビルド、フルE2Eを一括実行
make regression
```

詳細なテスト選択基準は [テストガイド](testing.md) を参照してください。

Docker Compose 一式が起動済みの場合:

```bash
runn
```

## セッションと Cookie

Backend はログインした利用者の Redmine API キーを Redis に6時間保存します。ブラウザーには API キーを返さず、`HttpOnly` セッション Cookie のみを設定します。

- ローカル HTTP: `SESSION_COOKIE_SECURE=false`
- 本番 HTTPS: `SESSION_COOKIE_SECURE=true`
- 別 Origin の Frontend を許可する場合: Backend の `CORS_ORIGINS` をカンマ区切りで設定

Kubernetes/Helmfile環境の構築、環境別テストユーザー、Traefik、バックアップと破棄は[Helmfileデプロイガイド](helmfile.md)を参照してください。

## 検証ユーザー

初期化時に検証ユーザーを作成する場合だけ、`.env` で `ENABLE_TEST_USERS=true` とし、すべての `TEST_*_USERNAME`、`TEST_*_PASSWORD`、`TEST_*_EMAIL` を設定します。本番環境では必ず無効のままにしてください。

## トラブルシューティング

```bash
docker compose ps
docker compose logs backend
docker compose logs redmine
docker compose logs redis
```

- Backend が起動しない: `.env` の `REDMINE_API_KEY` と `REDMINE_PROJECT_ID` を確認する。
- ログインできない: Redmine の REST API が有効で、対象ユーザーが API キーを利用できるか確認する。
- ローカルで Cookie が保存されない: `SESSION_COOKIE_SECURE=false` を確認する。
- 回答者一覧に表示されない: プロジェクトメンバーのロール名が `サポート担当者` か確認する。
