# 常設の restore-data を退役させる

2026-12-31 の確認では子 Application に finalizer がなく、4 件は 7 月の手動実行後に
`Successful` / `WaitingForManual` で停止。うち 3 件は Restic の snapshot 選択を確認した。
**Vikunja は該当 snapshot がなく、ファイルは復元されていない。**
調査時の DB でファイル参照は 0 件、直近のバックアップは空のためスキップされていた。
7 月時点のファイルの有無は未確認。復元先 PVC はすべて Bound で RD の ownerReference がなく、
`volsync-dst-*-cache` だけが RD の従属 PVC だった。PV の reclaimPolicy は Delete。
**段階ごとに別の master 更新とする。** 旧アプリが生きたまま管理対象から Namespace や
本番 PVC を抜くと、旧アプリの自動 prune が先に動くことがある。

## 事前確認と記録

作業直前に再確認する。変更対象外の復元が走っている、失敗している、アプリが削除中、
finalizer が一つでもある、PVC の所有者が変わった場合は中止する。バックアップの完了も確認する。

```bash
set -euo pipefail
kubectl config current-context
kubectl -n argocd get applications.argoproj.io restore-data -o json |
  jq -e '(.metadata.deletionTimestamp == null) and ((.metadata.finalizers // []) | length == 0)'
kubectl get replicationdestinations.volsync.backube -A -o json |
  jq -r '.items[] | [.metadata.namespace,.metadata.name,.spec.restic.destinationPVC,
          .spec.trigger.manual,.status.lastManualSync,.status.latestMoverStatus.result,
          ((.status.latestMoverStatus.logs // "") | test("restoring snapshot [a-f0-9]{8} ")),
          ((.status.latestMoverStatus.logs // "") | test("No eligible snapshots|No data will be restored")),
          (.status.conditions[] | select(.type=="Synchronizing") | .reason)] | @tsv'
kubectl get pods,jobs -A -o json |
  jq -e '[.items[] | select(.metadata.name | startswith("volsync-dst-"))] | length == 0'
kubectl get replicationsources.volsync.backube -A
kubectl get pvc -A -o json |
  jq -r '.items[] | [.metadata.namespace,.metadata.name,.metadata.uid,
          .spec.volumeName,.status.phase,([.metadata.ownerReferences[]?.kind] | join(","))] | @tsv' | sort
kubectl get ns immich immich-postgres vikunja influxdb monitoring -o custom-columns=NAME:.metadata.name,UID:.metadata.uid
```

保存するのは上記の名前、UID、PV 名、状態と snapshot 選択・空振りの判定。生ログを Git に置かない。
RD の manual と lastManualSync が一致し、実行が終了して mover の Pod/Job がないこと。
Vikunja は退役前にも DB のファイル参照を確認する。
参照が増えていれば実ファイルと現在のバックアップを照合する。説明できない欠落があれば
証跡と PVC を残して退役を止める。旧 RD は再実行しない。
本番の確認対象は `immich-library`、`vikunja-data`、
`influx-db-influxdb2`、`prometheus-kube-prometheus-stack-prometheus-db-prometheus-kube-prometheus-stack-prometheus-0`。

以下は Vikunja の DB を読み取り専用で照合する。0 件以外の場合は上記の確認に進み、SQL エラー時は中断する。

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

## 段階と停止条件

1. 旧ソースから **RD 4 件だけ** を外す。旧アプリのレンダリングに Namespace 5、PVC 4、
   OnePasswordItem 4 が同じ内容で残る。RD とそのキャッシュだけが消えたことを確認する。
   共有リソースの追跡が交互に変わる間は Sync 状態だけで判定しない。
2. 再度 finalizer の空を確認してから、親の `installs/restore-data.yaml` を外す。
   この時点では `apps/restore` の残り 13 件を変更しない。
   `immich-postgres` の Namespace は Immich、InfluxDB の root mover 用 annotation は
   influx-db が引き継ぐ。immich と vikunja は各アプリが Namespace を宣言し、
   monitoring は kube-prometheus-stack が管理する。
   [Argo CD の非連鎖削除](https://argo-cd.readthedocs.io/en/stable/user-guide/app_deletion/)
   を使う。UI の Cascade や `argocd app delete` の既定動作は使わない。
3. `kubectl -n argocd get applications.argoproj.io restore-data --ignore-not-found -o name`
   の成功かつ出力なしを確認する。事前の Namespace/PVC の UID、PV 名、Bound、
   各 OnePasswordItem と Secret の存在、各アプリの Ready、次の定期バックアップを確認する。
   その後に未参照の旧ディレクトリを撤去する。Prometheus PVC の作成元は StatefulSet。
   旧 tracking-id が残っても PVC を再作成しない。同名の restore-data を再導入しない。

## 異常時

次の反映を止め、削除・finalizer の強制解除・旧 RD の再作成を避ける。
旧定義の manual 値は新しい RD では初回トリガーとなり、本番 PVC へ書き込む。
Git で戻す場合も RD を除いた段階までとし、所有者の App、Pod の mount とデータを確認する。
PVC/Namespace の UID が変わった場合は書き込みを止め、ストレージ側の残存データと
外部バックアップの復旧点を確認してから別途復旧する。
