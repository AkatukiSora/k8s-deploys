# Kubernetes のバックアップ対象と復旧判定

2026-12-31 の Git、Argo CD、PVC、定期実行結果、PostgreSQL のカタログを照合した。
**主要アプリの永続データは概ね妥当な選択。** 優先して補うのは、ファイルと DB の整合性試験、
外部の鍵と設定を取り戻せることの確認、保管期間の明文化。ノード増設と etcd snapshot は前提にしない。
[空クラスタからの復旧](../recovery/README.md)を参照する。

## PostgreSQL

日次の Barman base backup と WAL を復旧元にする。8 件とも当日 10〜11 時台（日本時間）の
Backup が completed。表の DB と所有者は各 primary の pg_database を読み取り、アプリの接続先と照合した。
物理バックアップは DB クラスタ全体を含む。初期化専用の空の app DB を見て復旧成功と判断しない。

| Namespace / Cluster | 確認する DB / 所有者 | 通常の bootstrap | 復旧時の確認 |
| --- | --- | --- | --- |
| authentik / authentik-postgres | authentik / app | recovery | ユーザー、MFA、OIDC、署名用の鍵と Secret の整合 |
| bunkasai-ticket / bunkasai-ticket-postgres | app / app | initdb | 外部 Git の版、managed role、チケットとジョブ |
| coder / coder-postgres | coder / app | recovery | テンプレート、ワークスペース定義、連携認証 |
| immich-postgres / immich-postgres | immich / immich | recovery | PostgreSQL 17 と VectorChord、ライブラリと実ファイル |
| monitoring / grafana-postgres | grafana / app | recovery | ユーザー、手動ダッシュボード、データソースの復号・疎通 |
| nextcloud / nextcloud-postgres | nextcloud / nextcloud | initdb | ファイル、共有、アプリ設定、暗号化を使う場合の鍵 |
| personal-os / personal-os-postgres | personal_os / personal_os_migrator | initdb | runtime ロール権限と [隔離復元試験](../apps/personal-os/README.md) |
| vikunja / vikunja-postgres | vikunja / app | recovery | プロジェクト、タスク、添付ファイル |

- Immich 以外は調査時 PostgreSQL 18。イメージを省略した Cluster がある。再構築前に operator の
  デフォルトとバックアップのメジャー、必要な拡張を確かめる。新メジャーへの更新は復旧と分ける。
- ObjectStore の retentionPolicy は Personal OS のみ 7d。他 7 件は未指定。
  最古の復旧可能時刻の報告値は Personal OS が 12/24、Bunkasai が 11/17、他が 7 月。
  この値から将来の保持期間や全 WAL の連続性は保証できない。B2 lifecycle と実際の
  復旧要件を突き合わせるまでは一括で保持期間を短縮しない。
- 監視の「30 時間」は日次 base backup の遅延閾値。WAL の欠落時間や許容データ損失時間とは別に扱う。
  直近の成功時刻、WAL の滞留、保管先カタログ、実際の隔離復元を組み合わせる。

## ファイルと時系列データ

全 6 ReplicationSource は 6 時間ごと、日次 7・週次 5・月次 6、prune 間隔は 7 日。
当日の 6 件はすべて `Successful`。直近の mover の結果では 5 件が snapshot を保存し、
Vikunja は空ディレクトリのためバックアップをスキップした。6 時間ごとの全世代が残る設定ではない。
復旧時は Restic repository ごとの snapshot 一覧から選ぶ。6 件の時刻は揃っていない。

| 対象 | PVC と方式 | 判定・復旧試験 |
| --- | --- | --- |
| Immich | immich-library、100Gi RBD Snapshot | 維持。撮影原本と DB の件数、複数年代の再生を確認 |
| Nextcloud | nextcloud-nextcloud、500Gi CephFS Direct | 維持。稼働中のコピーでファイルの世代が混在し得る。最優先で DB と一緒に試験し、必要なら取得時の書き込み停止や CephFS snapshot を検討 |
| Vikunja | vikunja-data、10Gi RBD Snapshot | 将来の添付に備え維持。初回添付後に snapshot 保存と実ファイルの復元を確認 |
| Hermes | hermes-data、40Gi RBD Snapshot | 維持。履歴、設定、鍵を含み得るため復元先のアクセスも制限 |
| InfluxDB | influx-db-influxdb2、50Gi RBD Snapshot | 維持。実データ、組織・バケット、外部クライアントからの認証を確認 |
| Prometheus | prometheus-db、50Gi RBD Snapshot | 障害前の推移が必要なら維持。復旧速度・費用を優先する際は最初に省略を検討できる。ルール・ダッシュボードは Git で復元可能 |

Snapshot から取得する場合もデータベースや TSDB の整合性は別途確認する。Ceph 内の
VolumeSnapshot と Nextcloud のアップグレード前スナップショットだけでは Ceph 全損には対応できない。
アップグレード前 Job は同名の前回分を消してから作成するため、外部保管の成功を事前に確認する。

Vikunja の 7 月の RD は `Successful` でも対象 snapshot がなく、データを復元しなかった。
12 月の照合では DB の files と task_attachments は 0 件。背景・アバター・エクスポート・
カバーの参照も 0 件だった。現在の未使用状態と整合するが、7 月のデータの有無は遡って断定できない。
[空の PVC を使える条件](../recovery/README.md#vikunja-の空-pvc-を使う条件)を復旧時点ごとに確認する。

### InfluxDB の管理者認証

調査時点では 2.1.2 の chart が `influx-db-influxdb2-auth` を生成し、初期パスワードと
トークンの指定は空。2 回のオフライン展開で両キーの値が異なることを確認した。
Argo CD は調査時に Synced / Healthy だった。実機で同じ値が有効か、履歴中に変化したかは未確認。
[Helm の乱数生成と Argo CD の差分](https://argo-cd.readthedocs.io/en/stable/user-guide/helm/#random-data)
に注意し、管理アクセスと既存クライアントの資格情報をクラスタ外で確認する。
再生成された初期値を復元後のログインに使えるとは限らない。

将来 `adminUser.existingSecret` に移す場合は、まず動作確認済みの管理経路を残す。
別名の 1Password 管理 Secret に必要なキーを用意し、同期後に別途切り替える。
既存 DB に対して初期化を再実行しない。隔離復元で API の読み書きを確認するまでは
現在の認証情報を無効化しない。

## 保護対象から外したもの

調査時の 46 PVC は CNPG 24（保護 22、対象外 2）、上表の 6、VolSync のキャッシュ 10、
次の Redis 4、Alertmanager 1、Coder home 1。全 PV の reclaimPolicy は Delete。
RD 退役時に消える想定はこのうち復元用キャッシュ 4 件のみ。

| 対象 | 判断と、見直す条件 |
| --- | --- |
| fuzzy-octo-doodle-db | 開発中断中として現状維持。2 インスタンスとも外部バックアップなし。再開前にデータの価値、S3 オブジェクト、認証 Secret の提供元を再確認 |
| Coder の home | Git に push 済みで再作成可能なら対象外でよい。未送信コード、ローカル DB、個人鍵を唯一のコピーとして置く場合は再検討 |
| Nextcloud Redis | キャッシュ・ロックに限定するなら除外。セッション失効と実行中処理の確認を許容し、永続キューを追加したら再検討 |
| Alertmanager | 10Gi PVC に VolSync なし。Silence と通知履歴の消失、復旧時の再通知を許容するなら除外。長期の手動抑止は再登録手順を残す |
| VolSync cache | 元データを含むバックアップとしては数えない。再生成する。repository、保存先、暗号化パスワードは別途必須 |
| RGW | Kubernetes の OBC/OB は 0 件。バケットを直接使う外部クライアントのデータは PVC の一覧には現れない。利用開始時に別途保護を決める |

## クラスタ外に必要なもの

- 1Password への独立した管理者アクセスと復旧情報。Connect 資格情報、operator token、Talos の
  secrets、Restic の元のパスワードと URL、Barman/B2、CephX、OAuth・アプリ暗号化鍵を確認する。
  Secret 参照が Git にあっても値の消失やローテーション前の鍵は復旧できない。
- Sealed Secrets の復号鍵、または正規の値を再シールできる経路。既存の暗号文は新規鍵では復号できない。
  1Password と SealedSecret が同名を管理する開発中の S3 Secret は今回変更しない。
- Git と OCI へのアクセス、チャート、外部リポジトリ、必要なコンテナイメージ。
  Argo CD の再発行が必要な API token と利用者を確認し、SSO 復旧までローカル管理経路を維持する。
- Proxmox のブリッジ/VLAN、VM 構成とブート方式、Ceph の pool/FS、MON と管理経路。
  Cloudflare のアカウント復旧、Terraform state とアクセス手段も別系統で確認する。
- バックアップ置き場以外にある業務上の S3 オブジェクト、外部連携先でしか保持されない状態。
  カタログの存在と実データ復元を区別し、隔離試験時に証跡を残す。

## 試験と更新

2026-12-31 に隔離した Kubernetes 1.35 と S3 互換ストレージで、合成データを使って次を確認した。

- VolSync 0.16.0 では指定時刻以前の snapshot がないときも `Successful` となり、復元先は空だった。
  別の空 PVC で 2 世代のうち古い方を指定し、Restic の ID、内容、UID/GID 10000 を確認した。
  その RD を削除した後も復元先 PVC の UID とデータが維持され、従属キャッシュだけが消えた。
- CloudNativePG 1.30.1、Barman Cloud Plugin 0.16.0 と Personal OS の PostgreSQL 18 で、
  base backup 後の更新を 1 行だけ含む時点に復旧した。指定時刻より後の 1 行は含まれなかった。
  新しい prefix での WAL 保管と単発 Backup の完了、旧 prefix の件数と合計サイズの維持も確認した。

検証用のローカルボリュームと一時資格情報を使用した。実機の Ceph snapshot、B2、1Password、
実データの復元とアプリの動作は別途検証が必要。

初回は Nextcloud、Immich、Authentik を優先し、既存の Personal OS 試験と合わせて
旧アーカイブに書き込まない環境で実施する。障害前の取得時刻、復旧時刻、実測の停止時間、
件数・ログイン・読み書き結果、破棄した一時リソース、残課題を記録する。
DB メジャー、ストレージ、暗号鍵、保存先の変更後は再試験する。
バックアップ対象を増減するときは `recovery/points.example.yaml`、監視ルール、照合表を一緒に更新する。
