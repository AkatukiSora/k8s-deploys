# descheduler

kube-scheduler は Pod を配置した時点の判断しかしないため、ノードのメンテナンスや再起動で偏った配置が元に戻らない。descheduler は、ポリシーに合う Pod を evict し、再配置を kube-scheduler に任せる。

- チャート: `descheduler` 0.36.0（descheduler のマイナーバージョンは Kubernetes に合わせる。クラスタは 1.36）
- 実行形態: `kube-system` の Deployment（1時間ごとに1サイクル）
- ポリシー: `values.yaml` の `deschedulerPolicy`
- ネットワーク: `apps/cilium-policies/kube-system/descheduler.yaml`（kube-apiserver への egress と Prometheus からの scrape だけを許可）

## 現在の状態: dry-run

`values.yaml` の `cmdOptions.dry-run: true` により、Pod は evict されない。ログに evict 対象が出るだけである。

```bash
kubectl -n kube-system logs deploy/descheduler | grep -iE "evict|would"
```

## ポリシーの意図

- 対象ノード: Control Plane と MongoDB 専用ノード（`workload.sora-lab.dev/mongodb-avx2`）を除く worker。
- 判定基準: Metrics Server から取得した実使用量。閾値は対象ノードの平均からの偏差で、CPU・メモリとも暫定 ±20 パーセントポイント。平均を下回る側は両方が閾値以下、上回る側はどちらかが閾値超過したノードを対象とする。dry-run の候補を見て調整する。
- `LowNodeUtilization` は退避先を直接指定しない。kube-scheduler は requests などに基づいて再配置するため、元のノードに戻る可能性がある。
- PVC 所有 Pod は一律には保護しない。RWO ボリュームの付け替えや再起動による停止と Ceph IO に注意する。レプリカが2未満の Pod、起動から30分未満の Pod、DaemonSet、system-critical な Pod は引き続き保護する。
- 除外 namespace: `kube-system`、`argocd`、`metallb`、`monitoring`、`ceph-csi`、`rook-ceph`、`cnpg-system`、`cert-manager`、`sealed-secrets`、`kyverno`、`hermes`。
- 上限: 1サイクルあたり合計3 Pod、1ノードあたり2 Pod、1 namespace あたり1 Pod。evict のたびに Pod の再起動と Ceph からのイメージ・データの再読み込みが発生するため、小さく抑える。

## 有効化の手順

1. dry-run のまま1日以上稼働させ、`would evict` の対象が妥当か確認する。保護条件により evict 対象がほぼ無い場合、descheduler で改善できる偏りは少ない。その場合は requests の見直しやノード容量の増強を優先する。
2. 妥当なら `cmdOptions.dry-run` を削除する。最初の数日は `descheduler_pods_evicted_total`（Prometheus）と Ceph の読み出し量を併せて観察する。
3. ノードの移行作業（`talos/` の暗号化移行など）の間は、`replicas: 0` にして止める。drain 中に追加の evict が起きると、Ceph の負荷が重なる。

## 制約

- 判定には実使用量、再配置先の判定には requests が使われるため、意図したノードに移るとは限らない。Metrics Server の欠損・遅延や Pod の往復を dry-run と有効化後の監視で確認する。
- descheduler は偏りを直すが、ノードの総容量の不足は直せない。
