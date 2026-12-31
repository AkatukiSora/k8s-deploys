# バックアップ監視の確認

Grafana の **Kubernetes Backup Overview** は
[日次バックアップと 6 時間ごとの同期](k8s-backup-scope.md)を表示する。
復元の可否は別途、保管先のカタログ、WAL の連続性と隔離復元で確認する。

## 反映時

1. `cilium-policies` の差分で、Prometheus から Personal OS の対象 DB Pod への
   TCP 9187 だけが追加されることを確認する。既存の受信許可と組み合わせて使う。
2. `kube-prometheus-stack` が同期したら、`backup-coverage` の記録ルールと
   アラートがエラーなく評価されていることを Prometheus の Rules 画面で確認する。
   数回の収集・評価を待ち、下記の式で照合する。
3. ダッシュボードを再読み込みする。All で VolSync 6 行・DB 8 行を確認する。
   Namespace の選択肢は 11 件。hermes、immich、influxdb は VolSync だけが表示される。
   monitoring では Prometheus の PVC と Grafana の DB が各 1 行になる。
4. 問題時は変更を遮断していたポリシーと収集対象、ルール評価、Grafana の順に確認する。
   取り消す場合は旧ダッシュボードを先に戻してから新ルールを外す。
   送信許可を戻すと Personal OS が再び監視できなくなるため、必要な場合だけ行う。
   バックアップ実行設定や保存データは変更しない。

| PromQL | 確認する値 |
| --- | --- |
| `count(backup:namespace_expected)` | 11 |
| `count(backup:volsync_expected)` | 6 |
| `count(backup:cnpg_expected)` | 8 |
| `count(backup:cnpg_last_success_timestamp_seconds and on(namespace,cluster) backup:cnpg_expected)` | 正常時 8 |
| `up{job="monitoring/cnpg-instances",namespace="personal-os"}` | 対象があり全件 1 |
| `backup:cnpg_expected unless on(namespace,cluster) backup:cnpg_last_success_timestamp_seconds` | 正常時は空 |
| `backup:volsync_expected unless on(obj_namespace,obj_name,method) volsync_volume_out_of_sync{job="volsync-metrics",role="source"}` | 正常時は空 |

## 異常時

- `Down` はスクレイプ対象の異常、`Missing` は期待するメトリクスの欠測、`—` は値がないことを示す。
  CNPG の成功時刻は同じクラスタの最大値、収集状態は最小値を使う。
  一部の Pod が取得できなくても、最後の成功時刻が表示される場合がある。
- `CNPGBaseBackupMissing` と `VolSyncSourceMissing` は欠測が 30 分続くと警告する。
  直ちにデータ損失とは判断せず、Targets とオブジェクトの状態を突き合わせる。
  `CNPGBaseBackupStale` は最終成功から 30 時間を超えて 15 分後に critical になる。
- VolSync の同期件数と missed intervals はカウンターの増加量の推定値。
  正確な成功時刻と成否は ReplicationSource の status を確認する。
  空ディレクトリでバックアップをスキップしても成功扱いになる。Vikunja が調査時に該当した。
  保存の有無は Restic の snapshot と照合する。
  監視系自身の全停止時には同じ Prometheus から通知できない。

```bash
kubectl -n argocd get applications.argoproj.io cilium-policies kube-prometheus-stack
kubectl -n monitoring get prometheusrule backup-coverage
kubectl get replicationsources.volsync.backube -A
kubectl get scheduledbackups.postgresql.cnpg.io,backups.postgresql.cnpg.io -A
kubectl get clusters.postgresql.cnpg.io -A
```

対象の追加・変更時は [期待対象](../apps/kube-prometheus-stack/backup-prometheus-rules.yaml) と
[復旧計画](../recovery/points.example.yaml) を更新する。CI で実際の展開結果を照合する。
