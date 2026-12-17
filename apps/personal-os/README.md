# Personal OS 配備・運用

Personal OS は `personal-os` namespace の単一 Web replica と専用
CloudNativePG PostgreSQL cluster で動作します。公開入口は既存
Cloudflare Tunnel ingress controller、認証は Authentik OIDC です。
アプリに永続ボリュームはなく、Capture は PostgreSQL に保存します。

このディレクトリには手動 sync の Argo CD Application が含まれます。
manifest の render や PR 作成は、sync、公開、認証、backup、restore の
実行を意味しません。必要な値・秘密・運用確認を済ませ、別途承認して
から sync してください。

## 初回 sync 前の準備

1Password Operator の既存 vault に以下の item を作成し、manifest の
`spec.itemPath` と同じ item title を使います。形式は
`vaults/<vault-id>/items/<item-title>` です。秘密値は Git に保存しません。

- `personal-os-runtime`: `database_url`, `oidc_client_secret`, `csrf_key`,
  `owner_subject`
- `personal-os-runtime-db-auth`: Basic Auth の
  `username=personal_os_runtime`, `password`。OnePasswordItem は
  `kubernetes.io/basic-auth` を指定
- `personal-os-postgres-barman-s3`: `ACCESS_KEY_ID`, `ACCESS_SECRET_KEY`

Authentik 用の既存 item `authentik-blueprints-oidc` に
`PERSONAL_OS_OIDC_CLIENT_SECRET` を追加します。
`personal-os-runtime.oidc_client_secret` と同じ client secret を設定して
ください。Authentik Blueprint と Secret field を管理する別変更の反映を
確認してから app を sync します。

### field の作成条件

- `database_url` は `personal_os_runtime` の URL です。接続先は
  `personal-os-postgres-rw.personal-os.svc:5432/personal_os`、TLS mode は
  `sslmode=require` とします。password は Basic Auth item と同じ値で、
  URL userinfo として percent-encode してください。
- `csrf_key` は password manager で生成する ASCII 32文字、改行なしの値
  です。base64 文字列を raw key として扱わないでください。
- `owner_subject` は Authentik の対象 provider で本人の user preview を
  確認し、正確な `sub` を保存します。username/email から推測しません。
- B2 書込 key は `soras-home-k8s-backup` bucket の
  `cnpg/personal-os-postgres` prefix に限定し、`listFiles`, `readFiles`,
  `writeFiles`, `deleteFiles` を許可します。retention cleanup に
  `deleteFiles` が必要です。key 管理、他 prefix、bucket 削除の権限は
  付けません。
- B2 restore key は同じ prefix の `listFiles` と `readFiles` のみです。
  元の item/key を書込 key に流用しないでください。B2 lifecycle rule が
  7日 recovery window 内の object/WAL を削除しないことも確認します。

OnePasswordItem から作られる `personal-os-postgres-app` Secret は CNPG が
管理し、migration Job の Atlas container だけが `uri` key を参照します。
Web Deployment には DB migrator Secret を渡しません。

### restore drill 用 item

以下の2 item は初回 sync には不要です。restore drill の独立した承認を得て
から作成してください。

- `personal-os-postgres-barman-s3-restore`: `ACCESS_KEY_ID`,
  `ACCESS_SECRET_KEY`。同じ B2 prefix に限る読み取り専用 key。
- `personal-os-restore-check`: 合成値 `capture_id` (UUID), `capture_body`。
  Capture ID と本文は実データを使わず、秘密や個人情報を含めません。

検証 Job はこの値を出力しません。

## 実行順序と公開経路

Argo CD Application `personal-os` は `master` の
`apps/personal-os/` を `platform` project で参照します。automated sync と
resources finalizer は設定していません。sync wave は Namespace と Secret
references → ObjectStore/Cluster → migration Sync hook → Web/Service →
Ingress の順です。1Password Operator の Secret 作成は非同期なので、wave
だけで Secret 準備済みとは判断しないでください。

Web は固定 digest の GHCR image を使います。migration hook は同じ Web
image の `personal-os migrations export /migrations` で SQL と `atlas.sum`
を emptyDir に展開し、公式 digest-pinned Atlas container を migration
credential で実行します。成功した hook Job は次の sync まで残ります。
migration を自動 rollback する down migration はありません。

公開名は `https://personal-os.sora-lab.dev` です。Cloudflare edge で HTTPS
を終端し、既存 tunnel connector から Service port 80、Pod port 8080 に
転送します。新しい LoadBalancer、NodePort、TLS proxy、Cloudflare
Terraform resource はありません。実 DNS、証明書、外部到達、OIDC login
は確認していません。

Web は Authentik issuer と owner subject の一致を要求します。Web から公開
Authentik issuer へ、DB から B2 へ接続するため、両 Pod は world 宛ての
TCP 443 を許可します。単独利用者向けの段階1では、既存 policy と同じ単純な
構成を優先してこれを受容します。TCP 443 の許可は宛先や HTTPS を制限せず、
Web または DB が侵害された場合の Capture・資格情報の流出や外部 C2 接続を
防ぎません。restore DB も同じ制約を持ちます。

### 初回 sync の手順

`cilium-policies` Application は automated sync で、personal-os の
Namespace が存在しないと personal-os 向け policy を適用できません。
personal-os Application の sync wave は別 Application の適用を待たないため、
初回は Namespace だけを先に同期し、policy を確認してから全体を同期します。

1. merge・sync の許可と、Secret・Authentik・B2 の準備を確認する。apps-root が
   merge 後の revision を取り込み、manual の `personal-os` Application が
   存在することを確認する。
2. 許可された初回操作として、`personal-os` の Namespace だけを selective
   sync する。Web、DB、Ingress、migration は選択しない。Namespace が
   `Active` であることを確認する。
3. `cilium-policies` の Namespace 不在による失敗が解消したことを確認する。
   自動 reconcile が再試行しない場合は、別途許可を得て同 Application を
   再 sync する。Namespace の二重所有、default-deny の解除、self-heal・prune
   の緩和で回避しない。
4. `cilium-policies` が対象 revision で `Synced`/`Healthy` になり、
   personal-os の3つの policy が存在して `Valid=True` であること、
   connector と CNPG operator の追加 egress が反映されていることを、
   selector・port・適用エラーまで含めて確認する。不成立なら停止する。
5. `personal-os` の全体 manual sync を、hook を含む通常操作で行う。
   Deployment や Ingress だけの selective sync は使わない（selective sync
   では migration hook が実行されない）。その後、policy・DB・migration・
   Web・OIDC・backup の結果を確認する。

```bash
kubectl -n argocd get application personal-os cilium-policies
kubectl get namespace personal-os
kubectl -n personal-os get ciliumnetworkpolicies
kubectl -n cnpg-system get ciliumnetworkpolicies
kubectl -n cloudflare-tunnel-ingress-controller get ciliumnetworkpolicies
```

## PostgreSQL と backup

専用 CNPG cluster `personal-os-postgres` は1 instance、`ceph-rbd` 5Gi
です。`personal_os_migrator` が Atlas migration と schema を所有し、
`personal_os_runtime` は `captures` の SELECT/INSERT のみを持ちます。
Web Pod から CNPG `*-app` Secret、migration Job、CNPG operator の管理
API へアクセスできません。

Barman Cloud plugin は既存 B2 bucket の専用 prefix に WAL と base backup
を gzip で保存します。`personal-os-postgres-barman-daily` は毎日 02:00
UTC に primary の plugin backup を要求します。ObjectStore の
`retentionPolicy: 7d` は最低7日の復旧可能性を目標にする設定です。保持
snapshot が常に正確に7個という意味ではありません。実際の削除成功と
WAL連続性は backup catalog と cleanup を確認するまで保証しません。

RPO の運用目標は直近の成功 backup から24時間以内です。backup 失敗時は
目標を超える可能性があります。初回成功時刻と、既存 monitoring が新
cluster の backup freshness を観測していることを実環境で確認してくだ
さい。この変更では backup/restore を実行していません。

Namespace、Cluster、ObjectStore に Argo CD
`Prune=false,Delete=false` を指定しています。DB PVC の reclaim policy は
`Delete` のため、通常 rollback で Cluster/PVC を削除しません。DB 廃棄は
対象名と保持データを確認した別承認が必要です。

## 復元 drill

`restore/` は通常の Personal OS Kustomization に含まれず、自動 sync
されません。以下は独立した運用承認を得た使い捨て restore drill 用です。
同じ namespace が存在し、B2 の読み取り key と合成 Capture item が用意
されていることを先に確認します。本番 Cluster、Service、Secret、Deployment
は切り替えません。

1. 本人の実 login で合成 Capture を保存し、UUID と本文を
   `personal-os-restore-check` item に記録します。
2. source Cluster の full backup と必要な WAL が完了し、backup ID/時刻を
   確認します。
3. `apps/personal-os/` repo root から次を実行します。

   ```bash
   kubectl apply -k apps/personal-os/restore
   ```

   これは別名 `personal-os-postgres-restore-check` Cluster、別 5Gi PVC、
   読み取り専用 ObjectStore reference、狭い Cilium policies を作ります。
   restore Cluster に WAL archiver と ScheduledBackup はありません。
4. OnePassword Operator が restore Secret を作り、restore Cluster が
   healthy になり、復旧処理が完了したことを確認します。検証 Job を早く
   起動しないでください。
5. Cluster が healthy になった後、repo root から次を実行します。

   ```bash
   kubectl apply -k apps/personal-os/restore/verification
   ```

   Job は Atlas revision state、Capture ID/body の一致、runtime role の
   実効ログイン・権限を確認し、合否以外の Capture 原文は表示しません。
6. Job の両 container が成功し、restore Cluster と本番リソースの状態を
   読み戻します。restore Cluster/PVC の削除は、対象を明示した別承認後に
   限ります。

`personal-os-postgres-barman-s3-restore` item は source archive の読み取り
専用 key を参照します。CNPG `externalClusters` は元の Barman
`serverName: personal-os-postgres` と ObjectStore prefix を読みます。
restore target は別名 Cluster なので、source archive への writer や
retention cleanup を起動しません。

実障害時の切替は drill と別の保守変更です。まず Web を停止して入口を
非公開にし、元 DB は保全したまま別名 Cluster に復旧します。Capture の
欠損と復旧時刻を本人が確認し、role と migration を検証した後にのみ、
新 DB への設定切替・再ログイン・公開再開を計画します。旧 archive を新
Cluster の書込先として流用しません。

## 検証と未確認事項

PR 前の render・schema checks は静的検証です。Kubernetes API admission、
1Password field の存在/値、B2 key の実権限、実 backup、WAL 復元、restore
drill、DNS/HTTPS/login、Pod runtime の権限境界は実環境で別途確認します。
Argo CD sync、merge、production resource の変更はこの変更の完了条件に
含みません。
