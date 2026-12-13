# システムアーキテクチャ

## Backend のレイヤー構成

BackendはDDDを基礎に、内側の業務概念がFastAPI・Redis・Redmineへ依存しない構造にしています。

```text
backend/
├── domain/
│   ├── models/             # Ticket、SessionDataなどの業務モデル
│   └── services/           # 優先度変更などの業務ポリシー
├── application/
│   ├── schemas/            # APIのINPUT / OUTPUT契約
│   ├── presenters/         # ドメインモデルから公開OUTPUTへの変換
│   ├── ports.py            # 認証、メンバー照会、セッションの契約
│   ├── identity.py         # 認証とロール確認
│   ├── faq.py              # FAQ の契約と業務処理
│   ├── tickets.py          # チケットとステータスの契約
│   ├── ticket_queries.py   # 公開範囲、一覧、回答者キュー
│   └── ticket_commands.py  # 作成、更新、状態遷移と反映確認
├── infrastructure/
│   ├── redmine/            # Redmine JSONとの変換（腐敗防止層）
│   ├── session_store.py    # Redisセッション
│   └── telemetry.py        # 標準構成のログとトレース
├── presentation/api/       # HTTP固有の応答・エラー処理
├── bootstrap.py            # FastAPI の組み立てとライフサイクル
├── app.py                  # 標準の連携先を選ぶ ASGI エントリーポイント
└── auth.py                 # 旧import向け互換ファサード
```

依存方向は `presentation → application → domain`、`infrastructure → application/domain` です。`app.py` はComposition Rootとして具象アダプターを組み立てます。Redmineのissue JSONは `infrastructure/redmine/mappers.py` でドメインの `Ticket` へ変換し、support専用フィールドの公開可否はapplication presenterで制御します。

HTTP契約は [Backend API仕様](api.md) にまとめています。PydanticのINPUT/OUTPUTスキーマを全ルートへ明示しているため、`/openapi.json`、`/docs`、`/redoc` と文書の型定義は同じ実装を正とします。

## 外部連携の差し替え

標準起動では `backend.app:app` が Redmine、Redis、OpenTelemetry を組み立てます。
別構成では `backend.bootstrap` の `Providers` に各実装を渡し、`create_app(providers)` を呼びます。
このファクトリーは Redmine の環境変数や OTLP エクスポーターを必要としません。
外部通信なしで起動する例は [test_bootstrap.py](../tests/test_bootstrap.py) にあります。

- `sessions` と `statuses` はアプリ単位で用意します。起動時にステータスを読み込み、起動失敗時も終了時もセッションストアを閉じます。
- `authenticator` と `members` は独立して交換できます。照会不能時は `IntegrationError` を送出し、権限を確認できない操作を拒否します。
- `tickets` と `faqs` は `SessionData` を受け取り、その利用者用のリポジトリを返す非同期コンテキストマネージャーです。リクエストをまたいで利用者キーを共有しません。
- チケットの履歴はアダプターでフィールド名をポータルのキーに変換します。公開項目とサポート専用の変更履歴はプレゼンターで制御します。

## 実行構成

```text
Browser
  └─ Frontend (React/nginx, :3001)
       └─ /api
            └─ Backend (FastAPI, :8000)
                 ├─ Redmine REST API (:3000)
                 │    └─ PostgreSQL 15
                 ├─ Redis 7.4 (session)
                 └─ OTLP/HTTP (:4318, localhost)
                      └─ OpenTelemetry Collector (same Pod sidecar)
                           └─ OTLP/HTTP
                                └─ Grafana Alloy (gateway Pod)
                                     └─ OTLP/HTTP
                                          └─ External observability backend
```

nginx は `/api/*` を Backend に転送します。Frontend が Redmine API を直接呼ぶことはありません。

## 認証

1. Frontend が Redmine のユーザー名とパスワードを Backend の `POST /auth/login` へ送信する。
2. Backend が Redmine の `GET /users/current.json` で認証する。
3. Redmine が返した利用者 API キーを、6時間の有効期限付きで Redis に保存する。
4. ブラウザーにはランダムなセッション ID を `HttpOnly` Cookie で返す。
5. 以降の Redmine 操作には、セッション内の利用者 API キーを使用する。

本番環境では HTTPS を終端し、`SESSION_COOKIE_SECURE=true` に設定します。

## チケット処理

- 一覧は Redmine の Issues API を `limit` / `offset` 付きで取得する。
- 通常一覧は画面初期表示時に全ページを取得し、ステータス絞り込みと20件単位のページングをブラウザー内で行う。サポート担当者は手動で再取得できる。
- 回答者向け一覧は、未完了チケットを取得後、「未割り当て」または「サポート担当者に割り当て済み」に絞る。表示ページ内の journals を並行取得して前回のサポート対応者を求め、個別の履歴取得に失敗した場合も一覧自体は返す。
- 「自分が対応する」操作では、担当者をログインユーザーに設定し、同時に「対応中」へ変更する。
- 詳細では journals を取得し、コメントとフィールド変更を監査ログへ整形する。
- 再質問・追加質問で「対応待ち」へ戻す際は担当者を解除し、共有キューへ戻す。
- 優先度の選択肢は Redmine の列挙値を正とし、作成・詳細画面で共通利用する。
- 作成時の `inquiry`、`report`、`customer_visit` はそれぞれ問い合わせ、報告書、客先同行トラッカーへ解決する。報告書渡し済みは `report`、予定・担当者アサイン済みは `customer_visit` でのみサポート担当者に公開する。客先同行では同行方法を必須入力とし、開始希望日時2件と予定会議時間は任意入力とする。営業担当者は作成時だけ訪問希望情報を設定でき、以後は読み取り専用、サポート担当者は更新可能とする。

## 可観測性

FastAPI のリクエストと httpx による Redmine API 呼び出しを OpenTelemetry で計測します。Backend はトレースとPythonログをOTLP/HTTPで同一PodのCollectorへ送り、Collectorは別PodのGrafana Alloyへ、Alloyは外部の可観測性基盤へ転送します。

Backendのログレベルは既定でDEBUGです。Sidecar CollectorではINFO（severity number 9）未満を除外しますが、ログ属性 `ticket.portal.debug_enabled=true` が付いたレコードだけはDEBUGでも通過します。将来バックエンドで対象ログへ属性を付ける場合は、次のように指定できます。

```python
logger.debug(
    "diagnostic details",
    extra={"ticket.portal.debug_enabled": True},
)
```

属性名はHelm valuesの `observability.debugLogFlagAttribute` で変更できます。ヘルスチェックは `GET /health` で、設定値を含まないliveness応答のみを返します。

## デプロイ

Docker Composeによるローカル実行に加え、Helmfileでint/dev/stg/prd環境へデプロイできます。

Kubernetesでは環境ごとに`support-ticket-portal-<env>` Namespaceを使用します。PortalとRedmineのホスト名は`<namespace-prefix>-<env>-<feature>.<domain>`から生成します。Traefikは環境別設定により、環境専用ControllerをHelmfileで同時管理する方式と、既存Controllerを利用する方式を切り替えられます。

PortalとRedmineのIngressは常時作成します。int/devではAPI検証用のBackend Ingressも作成し、Swagger UIとReDocを公開します。stg/prdではBackend Ingressを作成しません。通常業務はPortalを利用し、Redmineの直接操作が必要な管理作業では環境別Redmine URLを利用します。

int/dev/stgのテストユーザー名はHelmfile環境名から`<env>-admin`、`<env>-support`、`<env>-sales`として生成します。パスワードだけをGit管理外の環境別secretファイルからKubernetes Secretへ渡します。prdではテストユーザーを無効化します。

OpenTelemetry設定は実行方式ごとに分離しています。Docker Composeは `deploy/docker/otel-collector.yaml` と `deploy/docker/alloy.alloy` を参照し、Kubernetesは `deploy/chart/templates/observability.yaml` が生成するConfigMapを参照します。
