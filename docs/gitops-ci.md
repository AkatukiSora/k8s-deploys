# GitOps CI で検出する不備

[ワークフロー](../.github/workflows/gitops-ci.yaml) は実機の認証情報を使わない。
PR の root と子 Application、AppProject、外部 Git を含めた Helm / Kustomize の
展開結果をまとめて検証する。外部ブランチは PR 作成後にも変わるため、反映前に再確認する。

- [kubeconform](https://github.com/yannh/kubeconform) の strict 検査を行い、スキーマ欠落を許可しない。
  Kubernetes の OpenAPI と、実際に展開された CRD の served バージョンから照合する。
  Cilium のネットワークポリシーは operator が登録するため、operator がある場合のみ
  [対応するリリースの定義](https://github.com/cilium/cilium/tree/v1.20.5/pkg/k8s/apis/cilium.io/client/crds/v2)を使う。
- [参照の照合](../.github/scripts/check_dependencies.py) は PyYAML を使用する。
  Application の destination と CreateNamespace を考慮し、Namespace、AppProject の不足と、
  複数 Application による同じリソースの管理を検出する。
  Pod・コントローラ・CronJob の必須参照について ServiceAccount、Secret、ConfigMap、PVC を照合する。
  環境変数で指定したキーは Git に内容のある Secret / ConfigMap で照合する。
  CNPG のイメージカタログとロールの Secret、Barman の読取用・書込用 ObjectStore、
  S3 資格情報、VolSync の Restic 保存先、PVC、StorageClass、VolumeSnapshotClass も確認する。
  VolSync が起動時に監視する `snapshot.storage.k8s.io/v1` の VolumeSnapshot API は、
  Direct コピーだけを使う場合も必要。
- 例外は対象を限定する。開発休止中の `fuzzy-octo-doodle` の
  `Deployment/backend` が要求する `fuzzy-octo-doodle-auth` の `BETTER_AUTH_SECRET` は
  供給元がない間だけ警告する。開発再開時は供給元の定義と同期を確認し、例外を外す。
- 初期投入する 1Password の 2 Secret と Argo CD Redis の Secret / ServiceAccount は
  [復旧手順](../recovery/README.md)で確認する。OnePasswordItem、SealedSecret、Certificate、
  CNPG、証明書生成 Job などは生成元から名前を推定する。生成成功や外部のキーの中身は判定できない。
- スキーマ検証は Admission、AppProject の許可リスト、同期順、全 operator 固有の参照、
  実機の空き容量や復元成功を保証しない。カスタムリソースへの Kubernetes 独自の検証と
  未定義フィールドの pruning も API サーバー側で確認する。

Kubernetes 更新時は `talos/scripts/generate.sh` と Helm の既定バージョン
（`.github/scripts/render.py`）、CI の `KUBERNETES_VERSION` と
`KUBERNETES_OPENAPI_SHA256` を一緒に更新する。CI のスキーマ出力先は実行ごとに新しくする。
CI の差分概要はファイル別の変更量だけを出す。生のレンダリング結果には Secret が含まれるため、
ログや PR、公開アーティファクトに載せない。

単体テストは `python -m unittest discover -s tests -v` で実行できる。
全体の確認はワークフローの render、参照検査、kubeconform の手順を使う。
バックアップの設定を変えた場合は対象一覧の照合、復旧計画の生成と promtool のテストも実行する。
