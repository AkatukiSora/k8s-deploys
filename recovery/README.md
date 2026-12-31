# 空のクラスタからの復旧

対象は **新しく構築した空のクラスタ**。稼働中のクラスタや、元の PVC が残る環境には使わない。
etcd を復元せず、Talos と Git と外部バックアップから再構築する。
`apps-root.yaml` は最後に使う。最初に適用すると、一部 DB が initdb され、アプリが
復旧中の PVC をマウントし、定期バックアップが旧保存先に書き始める。
このディレクトリは Argo CD の管理対象外。通常の root に追加しない。

## 1. 復旧点と保管先を決める

- 旧クラスタの書き込みを止め、外部公開・ワーカー・バックアップ・prune の再開を防ぐ。
  クラスタが生きている場合はこの手順を開始せず、既存データを保全する。
  B2 の lifecycle と Restic の保持対象を確認し、選択した復旧点を保護する。
- [保護対象とクラスタ外の前提](../docs/k8s-backup-scope.md)を確認する。
  Git の復旧元 commit、外部 repo の revision、チャート、DB イメージ、選択した snapshot ID、
  base backup ID、WAL 終端、実際の復旧時刻を記録する。可変ブランチは事故時の版に固定する。
- 事故前の定義を使う。`restore-data` の退役以前の版は、[退役手順](../docs/retire-restore-data.md)
  に沿って旧アプリを除外した復旧用コピーを準備する。
  出力先はリポジトリ外の専用領域とする。Helm の生出力には Secret が含まれ得る。
  作成済みの出力先を再利用しない。

```bash
set -euo pipefail
umask 077
work=$(mktemp -d)
git rev-parse HEAD > "$work/revision"
python3 .github/scripts/render.py render . "$work/rendered"
cp recovery/points.example.yaml "$work/points.yaml"
```

`points.yaml` に新しい作業 ID と、実際に存在する復旧点を UTC の
`"YYYY-MM-DDTHH:MM:SSZ"` で記入する。Python 3.12 と PyYAML、Helm 3、Kustomize の
バージョンは [CI](../.github/workflows/gitops-ci.yaml) を参照する。

- Restic で各 repository の snapshot を列挙し、データ量、ホスト、取得時刻を確認する。
  [restoreAsOf](https://volsync.readthedocs.io/en/stable/usage/restic/index.html)
  は指定時刻以前の最新を選ぶ。各 PVC で選んだ **64 桁の snapshot ID** を作業記録に残す。
  実際に戻る snapshot の時刻を使って DB の PITR 時刻を決める。
  Immich、Vikunja、Nextcloud はファイルと DB の組で確認する。Nextcloud の Direct コピーは
  取得中にファイルが変化するため、時刻を合わせても完全な整合性は保証されない。
- Vikunja は 2026-12-31 時点でファイルがなく、VolSync が空のバックアップをスキップしていた。
  事故時にもファイル未使用で snapshot が存在しない場合に限り、`volumes.vikunja-data` に
  `empty-if-unreferenced` を指定できる。PVC と資格情報の参照だけを用意し、RD は作らない。
  復元した DB の照合が済むまで Vikunja は起動しない。ストレージへの接続失敗や
  repository の誤指定を「空」と扱わない。以後ファイルを使い始めた場合は通常の復元が必要。
- Barman で各クラスタの復旧元 serverName、PostgreSQL メジャー、完了した base backup、
  対象時刻までの連続した WAL を確認する。復旧可能範囲外の時刻は使わない。
  `prepare.py` は外部ストレージに接続しない。生成成功はバックアップの実在を保証しない。

```bash
python3 recovery/prepare.py "$work/rendered" "$work/points.yaml" "$work/plan"
find "$work/plan" -type f | sort
```

出力は 1Password 参照、PVC、停止状態の ReplicationDestination、ImageCatalog、
復旧元 ObjectStore、CNPG Cluster だけ。全ディレクトリへの一括 apply はしない。
新規生成物にアプリ Pod・Secret 本体・バックアップ実行主体がないことも確認する。

## 2. Talos とデータ復旧に必要な基盤

1. 必要なら空の VM を用意する。
   [Talos の新規構築](../talos/README.md#クラスタ全損時の新規構築)で Secure Boot、vTPM、ネットワーク、
   control plane と worker を再構築する。新規クラスタで Talos の bootstrap は一度だけ。
   管理端末の kubeconfig を新クラスタ専用とし、外部からの流入と旧クラスタからの書き込みを遮断する。
   `kubectl config current-context`、API の接続先、`kube-system` UID を台帳と照合する。
   CNI 導入前の Node は NotReady になり得る。
2. Ceph が残っているかを切り分ける。既存 PV が使える場合は新 PVC への復元と混在させない。
   新 Ceph の場合は FSID、MON、RBD pool、CephFS と subvolume group、CephX、CSI Secret、
   StorageClass、snapshot class を先に更新する。Proxmox の RGW と Kubernetes の CSI は別経路。
3. Talos は Flannel の設定を除去済みで kube-proxy を使用する。
   Cilium を最初に導入する。以下は調査時のバージョン。復旧元の `installs/` と必ず照合する。
   Pod が 10.245.0.0/16 から採番され、CoreDNS と API へ疎通できることを確認する。
4. Argo CD は既存の Redis と `argocd-secret` を維持する設定なので、初回のみ bootstrap values
   を重ねる。初期管理者の秘密は安全な経路で受け取り、ログや Git に出さない。
   既存の秘密を引き継ぐ場合は重ねず、これらと Redis の ServiceAccount を先に復旧する。

```bash
helm install cilium cilium --repo https://helm.cilium.io/ --version 1.20.5 \
  -n kube-system -f apps/cilium/values.yaml --wait --timeout 10m
kubectl wait node --all --for=condition=Ready --timeout=10m
kubectl -n kube-system rollout status deployment/coredns
helm install argocd argo-cd --repo https://argoproj.github.io/argo-helm --version 10.18.3 \
  -n argocd --create-namespace -f apps/argocd/values.yaml -f recovery/argocd-bootstrap.yaml \
  --wait --timeout 10m
kubectl -n argocd get deploy,statefulset
kubectl -n argocd get secret argocd-secret argocd-redis -o name
kubectl -n argocd get serviceaccount argocd-redis -o name
kubectl apply -f installs/argocd-projects.yaml
```

Argo CD のローカル管理経路を残す。Git と OCI の取得可否を確認する。Helm と Argo CD の
二重管理を避け、引き継ぎ後に Helm で uninstall しない。

5. `kubectl create namespace 1password` で Namespace を作り、`op-credentials` と `onepassword-token` をクラスタ外から
   [必要なキー名](../setup-template/1password-required-secrets.yaml)に合わせて安全に投入する。
   空欄のテンプレートはそのまま適用しない。Connect が使えない場合はここで止める。
6. 次の表の順で `kubectl apply -f installs/<ファイル>.yaml` を**一つずつ**実行する。
   各段階で Application の同期結果、CRD Established、Deployment/DaemonSet Ready を確認する。
   名前解決、外部オブジェクトストレージへの HTTPS と API 接続を維持する。
   復旧中は外部公開のない隔離ネットワークを使う。通常のアプリ、volsync-maintenance、
   Cloudflare Tunnel と全体の root はまだ作らない。

| ファイル | 次へ進む条件 |
| --- | --- |
| `1password` | Connect と operator が Ready。OnePasswordItem が Secret を作れる |
| `cert-manager` | webhook に到達でき、Certificate を発行できる |
| `external-snapshotter` → `ceph-csi` | VolumeSnapshot の v1 API、`csi-rbd-secret` と `csi-cephfs-secret`、両 CSI ドライバ、StorageClass を確認。VolSync は Direct でも起動時にこの API を監視する |
| `volsync` | RD/RS の CRD が Established。復元対象の RS が 0 件 |
| `cloudnative-pg-operator` → `plugin-barman-cloud` | operator、プラグイン、証明書、webhook が利用可能 |

## 3. 空の PVC にデータを戻す

新クラスタだけで実施する。対象 Namespace、PVC、Cluster、RD がすでにあれば中断して所有者を確認する。
以下の `create` は一度だけ行い、途中で失敗した場合は作成済みオブジェクトを照合してから未作成分のみ進める。
復旧計画に Namespace を含めず、同じ Namespace をまとめて削除する操作も行わない。

```bash
for ns in authentik bunkasai-ticket coder hermes immich immich-postgres influxdb monitoring nextcloud personal-os vikunja; do
  kubectl create namespace "$ns"
done
kubectl annotate namespace influxdb monitoring volsync.backube/privileged-movers=true
kubectl create -f "$work/plan/items"
kubectl get onepassworditems.onepassword.com -A
```

生成された Secret は名前、必要キーの有無、同期状態だけを確認する。復元元は可能なら読み取り専用の
資格情報にする。旧 prefix の削除権限を避け、保管先の lifecycle による失効も防ぐ。
復元計画を使うときだけ次へ進む。

両 StorageClass は `Immediate` が前提。別の環境で `WaitForFirstConsumer` を使う場合、
利用 Pod のない PVC は Pending のままになる。先に隔離した確認 Pod で空のボリュームを検査し、
その Pod を終了してから次へ進む。

```bash
kubectl get storageclass ceph-rbd ceph-cephfs
kubectl create -f "$work/plan/claims"
kubectl wait --for=jsonpath='{.status.phase}'=Bound -f "$work/plan/claims" --timeout=10m
kubectl create -f "$work/plan/destinations"
kubectl get replicationdestinations.volsync.backube -A
```

全 RD は `paused: true`。VolSync 0.16.0 では停止中も Job とキャッシュ PVC が作られ、
Job の表示は Running、RD の表示は SyncInProgress になり得る。Job の parallelism と
実行中 Pod がともに 0 であることを確認する。
各 PVC の UID、PV、容量、空であること、マウントしているアプリがないこと、
対応する RS がないことを確認する。Nextcloud は RWX の CephFS と UID/GID 33、Hermes は 10000、
InfluxDB と Prometheus は root mover を使う。以下は 1 件の例。作業 ID と対象を置換して
1 件ずつ進め、失敗したら自動再試行せず停止する。

管理端末の専用セッションで対象 PVC の Restic 接続設定を安全に読み込む。パスワードなどを
コマンドラインに書かない。保管先への書き込みと prune が停止していることを先に確認する。
[`restic snapshots`](https://restic.readthedocs.io/en/stable/045_working_with_repos.html)
の JSON は非公開の作業用ディレクトリに限定する。対象時刻で該当する snapshot がない、
ID が違う、同じ秒に複数候補がある場合は開始しない。

```bash
ns=immich
volume=immich-library
rd=restore-$volume
destination="$work/plan/destinations/$volume.yaml"
catalog="$work/$volume.snapshots.json"
read -r -p '記録した snapshot ID (64 桁) > ' snapshot
restic snapshots --no-lock --json > "$catalog"
run=$(python3 -c 'import sys,yaml;print(yaml.safe_load(open(sys.argv[1]))["run"])' "$work/points.yaml")
kubectl -n "$ns" get replicationdestination "$rd" -o json |
  python3 recovery/check_restic.py before "$destination" "$catalog" "$snapshot"
kubectl -n "$ns" get job "volsync-dst-$rd" -o json |
  jq -e '.spec.parallelism == 0 and (.status.active // 0) == 0'
kubectl -n "$ns" get pods -l "batch.kubernetes.io/job-name=volsync-dst-$rd" -o json |
  jq -e '.items | length == 0'
kubectl -n "$ns" patch replicationdestination "$rd" --type=json -p "$(
  jq -cn --arg run "$run" '[{op:"test",path:"/spec/paused",value:true},
    {op:"test",path:"/spec/trigger/manual",value:$run},{op:"replace",path:"/spec/paused",value:false}]'
)"
kubectl -n "$ns" wait --for=jsonpath='{.status.lastManualSync}'="$run" \
  "replicationdestination/$rd" --timeout=12h
kubectl -n "$ns" get replicationdestination "$rd" -o json |
  python3 recovery/check_restic.py after "$destination" "$catalog" "$snapshot"
```

**`Successful` だけではデータの復元を判定できない。** VolSync 0.16.0 は
`No eligible snapshots found` でも成功を返す。上の確認は `restoring snapshot` の短縮 ID も照合する。
ログの欠落や書式変更も停止条件とし、実際に選択された世代を別途確認する。

確認後に RD を再度停止する。mover が終了してから、読み取り専用の確認 Pod で件数・内容・所有者を
照合する。元の UID の PVC が RD の従属物でないことを確認し、完了した RD だけを個別に外す。
失敗時は部分復元 PVC を保持し、新規の空 PVC に対する再計画を行う。
`kubectl delete -f "$work/plan"` や Namespace 単位での片付けは禁止。

```bash
kubectl -n "$ns" patch replicationdestination "$rd" --type=merge -p '{"spec":{"paused":true}}'
# データと ownerReferences を確認した後に限る
kubectl -n "$ns" delete replicationdestination "$rd"
```

## 4. PostgreSQL を復元する

`catalogs/` は Immich の ImageCatalog。`archives/` は旧 prefix を参照する別名の ObjectStore。
[外部クラスタの serverName](https://cloudnative-pg.io/plugin-barman-cloud/docs/usage/) は復旧元の
名前に固定し、旧ストアに retentionPolicy を持たせない。`postgres/` には書き込み用 plugins と
ScheduledBackup を含めない。これは旧アーカイブへの書き込みと空チェックの衝突を避ける一時状態。
WAL が外部保管されない期間は短くし、空き容量を監視する。

```bash
kubectl create -f "$work/plan/catalogs"
kubectl create -f "$work/plan/archives"
# 最初の一つを確認した後、残りもファイル名を明示して実行する
kubectl create -f "$work/plan/postgres/authentik-postgres.yaml"
kubectl -n authentik wait --for=condition=Ready cluster.postgresql.cnpg.io/authentik-postgres --timeout=2h
kubectl get clusters.postgresql.cnpg.io -A
```

8 件それぞれ `readyInstances == spec.instances`、リカバリ時刻、DB 名・所有者、テーブル、
拡張、アプリ接続用ロールを確認する。[照合表](../docs/k8s-backup-scope.md)で実データを確認する。
物理復元は DB クラスタ全体を戻す。bootstrap の `app` は必ずしも実際に使われる DB 名ではない。
[CNPG の復旧時の認証情報](https://cloudnative-pg.io/docs/devel/recovery/)に従って、
昇格後のアプリ用ロールと Secret の対応を確認する。Immich は `immich` ロールを使用するため、
`app` の接続試験だけで完了にしない。両 Namespace の 1Password の参照先と復旧時点のパスワードを照合する。
旧 initdb の postInitApplicationSQL は再実行されない。Personal OS と Bunkasai の権限、
Immich の拡張と外部管理のログイン情報に注意する。過去の一括所有者変更を機械的に再実行しない。

### Vikunja の空 PVC を使う条件

`empty-if-unreferenced` を指定した場合は、復元済みの primary で以下の件数が 0 であることと、
事故前の利用状況が一致することを確認する。エラーや参照があれば起動を止め、復旧点と
保管先を再確認する。通常復元時は添付ファイルを実際に開いて照合する。

```bash
primary=$(kubectl -n vikunja get cluster.postgresql.cnpg.io vikunja-postgres -o jsonpath='{.status.currentPrimary}')
refs=$(kubectl -n vikunja exec "$primary" -c postgres -- psql -XAtq -v ON_ERROR_STOP=1 -d vikunja -c '
  BEGIN READ ONLY;
  SELECT (SELECT count(*) FROM files) + (SELECT count(*) FROM task_attachments)
       + (SELECT count(*) FROM projects WHERE background_file_id > 0)
       + (SELECT count(*) FROM users WHERE avatar_file_id > 0 OR export_file_id > 0)
       + (SELECT count(*) FROM tasks WHERE cover_image_attachment_id > 0);
  COMMIT;')
test "$refs" = 0
```

## 5. Git 管理へ引き継ぐ

1. **旧保存先のまま通常の root を適用しない。** 事故ごとに空の新しい書き込み prefix と
   必要な資格情報を準備し、全 8 件の通常 ObjectStore の destinationPath を Git で変更する。
   Bunkasai は外部 repo も対象。実際のバケット、prefix、serverName の組が旧アーカイブと
   分かれていることを確認する。旧 Restic repository もコピーを保全するか別の書き込み先に切り替える。
   一時的な切替用の版では RS を paused、ScheduledBackup を suspend とし、バックアップの
   自動開始と prune を止める。復元済み Cluster の bootstrap と Git の差分も照合し、
   initdb・再作成・PVC の削除や、既存のデータを上書きする差分があれば中断する。
   この段階では復旧済み 8 件の `spec.bootstrap` と `spec.externalClusters` を計画と一致させる。
   旧 prefix を指す reader は復旧元専用とし、`spec.plugins` の `barmanObjectName` は
   新しい書き込み先を指す通常の ObjectStore にだけ接続する。外部 repo も同じ条件で準備する。
2. 切替用の版から新 writer 用 ObjectStore と必要な Secret 参照、Cluster の WAL プラグインだけを
   先に反映する。旧 reader を維持し、書き込みの再開と新 prefix での最初の base backup、
   WAL の連続性を確認する。定期実行は止めているため、最初の base backup は各 ScheduledBackup の
   method と pluginConfiguration を使う単発 Backup として実行し、ステータスと保管先を照合する。
   バックアップが失敗した場合は公開を保留し、元データを保持する。
3. Git の版と外部 repo の参照を再確認する。監視 CRD、必要な Namespace とネットワーク許可、
   旧 Sealed Secrets の鍵または再暗号化したデータを整える。全体の Cilium ポリシー適用後に
   DNS・B2・API・1Password・PostgreSQL 接続を再確認する。Nextcloud の PreSync が使う
   VolumeSnapshot と CNPG Backup、Coder 用の gVisor、[Admission 制御](../docs/kyverno-migration.md)
   も先に確認する。Authentik を先頭に、アプリを個別に起動し検証する。外部公開は最後。
4. 一時的な root mover 用 annotation は monitoring から外す。influxdb は通常の RS にも必要。
   アプリの書き込み、復元先 PVC の UID、所有権を再確認する。定期バックアップの停止を Git で解除し、
   次の成功と新しい保存先を確認する。復旧元 reader の参照が残っている間は削除しない。
5. 最終版の root を一度適用する。Helm の初回設定が定常設定へ移り、Redis と Argo の Secret が
   維持されること、SSO と必要な API トークンを再設定できたことを確認する。
   `fuzzy-octo-doodle` は保護対象外で元の DB は復元されない。

```bash
kubectl apply -f apps-root.yaml
kubectl -n argocd get applications.argoproj.io
kubectl get clusters.postgresql.cnpg.io,scheduledbackups.postgresql.cnpg.io,replicationsources.volsync.backube -A
```

旧クラスタと新クラスタの同時書き込みは避ける。切り戻しは流入を止め、新側の更新分を保全し、
最後にデータ検証を通過した段階から再開する。Git の巻き戻しだけではデータは戻らない。
