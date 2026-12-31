# Kyverno 1.19 から 1.20 への移行

対象は既存クラスタのみ。空クラスタは最終版の chart と CEL を使う。
[公式の移行ガイド](https://kyverno.io/docs/guides/migration-to-cel/)と
[アップグレード手順](https://kyverno.io/docs/installation/upgrading/)を参照する。

## 既存クラスタの反映順

**各段階を別の master 更新として反映し、観測してから次へ進む。**
全 commit の一括マージや squash は不可。子 Application も master を直接参照するため、
親の sync-wave だけでは順序を固定できない。更新中の Renovate 自動マージも避ける。
停止条件を満たしたら次の反映を保留し、最後に確認済みの段階を保つ。

1. `security-kyverno` を現在稼働中の chart 3.9.1 に一時固定する。
   この段階で既存の values が反映される。admission が 2/2、reports が 1/1、
   background Deployment がなく、旧 ClusterPolicy が Ready であることを確認する。
   別の `security-kubernetes-rbac` が API サーバーの
   `deny-kube-router-service-proxy` と Binding を所有する。
   対象の DaemonSet が実在する場合は変更前に止める。
2. chart 3.9.1 のまま旧ポリシーを残して CEL を追加する。
   下の確認で ValidatingPolicy 8 件、MutatingPolicy 1 件と両方の強制制御を確認する。
   `kubectl get ... -o yaml` の一覧や件数だけで判断しない。
3. Git 管理の旧 ClusterPolicy 8 件だけを次の更新で外し、Argo CD の prune を待つ。
   CEL の Ready と同じ Admission テストを再確認する。旧ポリシーで補正していた場合は
   ここで検出できる。問題時は 3.9.1 のまま共存段階を復元する。
4. Git 管理外の旧 `deny-kube-router-service-proxy` だけが残る。
   所有者と spec を確認し、対象が kube-system の kube-router DaemonSet の CREATE/UPDATE のみで、
   新しい Binding の拒否を確認済みの場合に限り、実機作業の承認後に個別に削除する。
   同名の ValidatingAdmissionPolicy と Binding は維持する。
   `kubectl delete clusterpolicy.kyverno.io deny-kube-router-service-proxy`。
   他の旧オブジェクトがあればここで止める。旧 CRD 自体は削除しない。
5. 旧オブジェクトがゼロになった段階で chart 3.10.0 を反映する。
   事前チェックの無効化や legacy 未適用の承認フラグは使わない。
   Argo CD の同期成功、移行 Job の成功、イメージ v1.20.0、CEL と Admission を再確認する。
   失敗時は CEL と API 側の Binding を残す。chart を戻す際は CRD の served/storage と
   storedVersions を確認し、1.19 が読める場合だけ 3.9.1 に戻す。CRD の削除や強制置換は避ける。

## 確認コマンド

```bash
kubectl config current-context
kubectl -n kube-system get daemonset kube-router --ignore-not-found
kubectl -n argocd get applications.argoproj.io security-kyverno security-kubernetes-rbac
kubectl -n kyverno get deployments,jobs
kubectl get validatingadmissionpolicy deny-kube-router-service-proxy -o json |
  jq -e '.status.observedGeneration == .metadata.generation and
         ((.status.typeChecking.expressionWarnings // []) | length == 0)'
kubectl get validatingadmissionpolicybinding deny-kube-router-service-proxy
kubectl get validatingpolicies.policies.kyverno.io,mutatingpolicies.policies.kyverno.io -o json |
  jq -e '[.items[] | [.kind,.metadata.name,.status.conditionStatus.ready]] |
         (length == 9 and all(.[2] == true))'
python3 tests/check_kyverno_admission.py "$(kubectl config current-context)"
kubectl get clusterpolicies.kyverno.io,clustercleanuppolicies.kyverno.io
kubectl get policies.kyverno.io,cleanuppolicies.kyverno.io,policyexceptions.kyverno.io,updaterequests.kyverno.io -A
kubectl get crd validatingpolicies.policies.kyverno.io mutatingpolicies.policies.kyverno.io -o json |
  jq '.items[] | [.metadata.name,.status.storedVersions,[.spec.versions[] | select(.storage) | .name]]'
```

テストは `coder-worker` Namespace と `gvisor` RuntimeClass がある環境で、
合成したリソースを server-side dry-run する。既存リソースは書き換えない。
旧ルールの残存確認には `kyverno.io` グループを明示する。
`policies.kyverno.io` は CEL 側のグループ名でもある。

## 運用上の差

- 実機の Kyverno webhook は kube-system を除外する。従来の旧ルールはそこで評価されなかった。
  API サーバー側で今回から実効的に拒否する。別名、別 Namespace、Deployment、DELETE、
  status は対象外。将来のサービスプロキシ切り替え時は移行計画に沿って Binding を先に外す。
  この制御の確認には API 応答を使う。
- Coder は `failurePolicy: Fail`。既存の seccomp 設定を保持し、gVisor、トークン自動マウント無効、
  CPU・メモリ・ephemeral-storage 制限を検証する。Pod とテンプレートの双方を試す。
  旧仕様と同じく ephemeralContainers の更新は対象外。
- Audit 7 件は `Ignore` で、監査用 webhook の障害が通常の Pod 作成を止めない。
  `securityContext` を持たないコンテナと、値が未指定の任意フィールドを区別する。
  drop は配列に ALL があれば許可し、空配列は違反とする。旧エンジンでは逆になる事例がある。
  既存違反の UPDATE も評価対象であり、過去の監査件数との単純比較はしない。
- ディスク負荷軽減のため values の backgroundScan、admissionReports、aggregateReports は無効のまま。
  Policy 単体が背景評価に対応していても、既存 Pod 全件の監査や PolicyReport の蓄積は保証されない。
  Admission の試験と `kyverno test tests/kyverno` で判定結果を確認する。
