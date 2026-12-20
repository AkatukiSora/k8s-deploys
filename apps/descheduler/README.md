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
- 判定基準: Pod の requests（kube-scheduler と同じ基準）。実使用量ではない。実使用量を基準にすると、requests ベースの kube-scheduler が同じ Pod を元のノードへ戻して往復するため、使わない。
- `LowNodeUtilization`: メモリ requests が 45% 未満（かつ CPU 40% 未満）のノードを空きと見なし、メモリ 65% または CPU 80% を超えるノードから、1サイクルにつき1ノード1 Pod まで evict する。
- 保護: PVC を持つ Pod（RBD は ReadWriteOnce で、付け替えに時間と Ceph の IO がかかる）、レプリカが2未満の Pod、起動から30分未満の Pod、DaemonSet、system-critical な Pod。
- 除外 namespace: `kube-system`、`argocd`、`metallb`、`monitoring`、`ceph-csi`、`rook-ceph`、`cnpg-system`、`cert-manager`、`sealed-secrets`、`kyverno`、`hermes`。
- 上限: 1サイクルあたり合計3 Pod、1ノードあたり2 Pod、1 namespace あたり1 Pod。evict のたびに Pod の再起動と Ceph からのイメージ・データの再読み込みが発生するため、小さく抑える。

## 有効化の手順

1. dry-run のまま1日以上稼働させ、`would evict` の対象が妥当か確認する。保護条件により evict 対象がほぼ無い場合、descheduler で改善できる偏りは少ない。その場合は requests の見直しやノード容量の増強を優先する。
2. 妥当なら `cmdOptions.dry-run` を削除する。最初の数日は `descheduler_pods_evicted_total`（Prometheus）と Ceph の読み出し量を併せて観察する。
3. ノードの移行作業（`talos/` の暗号化移行など）の間は、`replicas: 0` にして止める。drain 中に追加の evict が起きると、Ceph の負荷が重なる。

## 制約

- requests が実態と乖離している Pod が多い場合、判定が歪む。`kyverno` の `audit-require-requests-limits` の結果を参照して、requests を整えることが効果の前提になる。
- descheduler は偏りを直すが、ノードの総容量の不足は直せない。
