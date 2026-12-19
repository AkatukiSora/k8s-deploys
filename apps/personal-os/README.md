# Personal OS 配備・運用

Personal OS は `personal-os` namespace の単一 Web replica と専用
CloudNativePG PostgreSQL cluster で動作します。公開入口は既存
Cloudflare Tunnel ingress controller、認証は Authentik OIDC です。
アプリに永続ボリュームはなく、Capture は PostgreSQL に保存します。

このディレクトリの Argo CD Application は automated sync（`selfHeal` のみ、
`prune` なし）です。master への merge が desired state の適用を開始します。
既存 runtime Secret と Authentik の準備は merge 前に必要です。段階2の Google 用
2 field は disabled のまま配備でき、Calendar を有効にする前に追加します。

## 初回 sync 前の準備

1Password Operator の既存 vault に以下の item を作成し、manifest の
`spec.itemPath` の item ID で参照します。形式は
`vaults/<vault-id>/items/<item-id>` です。秘密値は Git に保存しません。

- `personal-os-runtime`: `database_url`, `oidc_client_secret`, `csrf_key`,
  `owner_subject`; Google 用の `google_oauth_client`, `google_token_keyring` は
  Google Calendar を有効にする前に追加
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

## 段階2: Google Calendar の有効化

段階2の Web image は既存の Authentik OIDC と Capture 機能を維持し、加算 migration
で Calendar 用のテーブルを追加します。Sync wave `0` の migration hook が新しい
Web image から SQL を出力して適用し、その後 wave `10` の Web Deployment が更新
されます。Atlas image と migration 用 DSN は既存のままです。down migration はありません。

Google 用設定は `google_calendar_enabled: false` で配備します。Web の
`runtime-secrets` volume は既存3 key を必須 projection、新しい2 key を
`optional: true` の projection として同じ 1Password Secret から読みます。両方の
projection は `defaultMode: 288`（0440）です。新しい field がまだ無くても Pod の
volume 作成は失敗せず、アプリも disabled のまま資格情報を読みません。既存3 key
は引き続き必須です。Google 用 key は Web Deployment だけに mount し、migration
Job と CNPG には渡しません。OnePasswordItem の既存 `itemPath` は変更しません。

### 有効化前の準備

1. 専用 Google Cloud project で Calendar API を有効化し、Web application OAuth
   client を作成します。認可済み redirect URI は次の値と完全一致させます。

   `https://personal-os.sora-lab.dev/settings/sources/google/callback`

2. Google から取得した Web client JSON 全文を、既存 `personal-os-runtime` item の
   `google_oauth_client` field に保存します。`web.client_id` と `web.client_secret`
   を含むファイルをそのまま保存し、内容を Git やチャットへ貼り付けません。

3. 32-byte の独立鍵を信頼できる端末で生成します（例: `openssl rand -hex 32`）。
   次の形式で keyring JSON を作り、同じ item の `google_token_keyring` field に
   保存します。例の値は実鍵ではなく形式例です。

   ```json
   {"active_key_id":"calendar-v1","keys":{"calendar-v1":"<64桁のランダムhex>"}}
   ```

4. 配備差分の merge 後、Argo CD の migration 成功と Web の正常起動を確認し、
   既存 OIDC login と Capture の保存・再表示を確認します。Google 用 Secret field が
   同期済みで、本人が専用 Google client から Personal OS へ Calendar を定期読取し
   保存することに同意した後、別途 review を経た config 変更で
   `google_calendar_enabled` を `true` にします。実接続前に Cloudflare edge と tunnel
   connector のログが callback の `code` / `state` query を記録しないことを確認し、
   確認できない場合は接続しません。

5. 有効化後は本人が Web にログインし、予定ソースから Google Calendar を追加して、
   `https://www.googleapis.com/auth/calendar.readonly` scope に同意します。
6. 取得済みの Calendar 一覧から対象を選び、各ページの選択を保存します。
   次の予定画面で表示 timezone（IANA 名）を選択して保存します。timezone は本人の
   runtime 設定であり、Git の `config.json` には固定しません。
7. 予定ソース画面で「予定取込を開始」を選びます。接続だけでは取得を開始せず、
   Calendar と表示 timezone の設定後に本人が明示的に開始します。
8. 「次の予定」画面で最新の取得試行・最後に成功した取得、予定ごとの最終確認時刻と
   状態を確認します。取得成功時刻が5分を超える、未確認・部分完了・打切りの表示が
   ある場合、予定が最新とは限らないため画面の取得状態を確認してください。

Google の OAuth client JSON と鍵の field が無い状態で `google_calendar_enabled`
を `true` にしないでください。有効化時にどちらかの file が無い、または内容・権限が
不正な場合、config の読込に失敗し Web process は起動しません。値を出力せず、Secret
同期の完了だけを確認します。

### Rollback

この有効化 PR を revert すると `google_calendar_enabled` が `false` に戻り、
Calendar の取込処理は停止します。revert では Google 用 Secret field、DB migration、
保存済みの暗号化 credential は削除されず、Google 側の同意も撤回されません。
資格情報の削除や Google 側のアクセス撤回は、この revert とは別の操作として扱います。

## 段階3: 準備・出発時刻の逆算と運用ログ

Web image を、準備・出発時刻の逆算と構造化ログを含む build に更新します。変わる
のは Web Deployment と migration Job の image 参照（同じ tag と digest）だけです。
`config.json`、Secret の field、環境変数、権限、NetworkPolicy は変更しません。
`google_calendar_enabled` は `true` のままで、Google 用 Secret の mount も既存の
ままです。

### 加算 migration と実行順序

この image は加算のみの migration を2本含みます。

- `202612180002_create_planning_storage.sql`: 準備・余裕・移動時間、経路、予定ごとの
  上書き、設定履歴の表
- `202612190001_add_planning_origin_and_changes.sql`: 出発地の列と、予定変更の通知
  の表

新しい表の `SELECT`/`INSERT`/`UPDATE`/`DELETE` は各 migration が
`personal_os_runtime` に付与するため、`postgres-cluster.yaml` の role 定義は
変更しません。`captures` の権限も変わりません。

sync wave `0` の migration hook が先に完了し、その後に wave `10` の Web が更新
されます。Web は起動時に、runtime role の既存権限で必要な表・列・singleton 行が
あることを確認します（`SELECT ... LIMIT 0` のみで DDL は実行せず、migration の
履歴表は読みません）。不足があると Web は起動しません。migration hook が失敗
すると sync が失敗し、後続 wave の Deployment は更新されないため旧 Pod が動き
続けます。一方、hook が成功した後に新しい Web が起動に失敗した場合は、Deployment
が `Recreate` のため旧 Pod は既に停止しており、Web は復旧するまで停止します。

### 運用ログ

Web は 1 行 1 イベントの JSON を stdout に出力します。level は任意の環境変数
`PERSONAL_OS_LOG_LEVEL`（`debug`、`info`、`warn`、`error`。未設定は `info`、
それ以外の値は起動失敗）で変えられます。この配備では設定せず、既定の `info`
を使います。起動時には `startup.started`、`config.validated`、`db.connected`、
`db.schema_checked` が順に出力されます。

### merge 後の確認

1. `personal-os-migrate` Job が成功し、Web Deployment の rollout が完了している。
2. Web のログに `db.schema_checked` があり、`startup.failed` がない。
3. 既存の OIDC login、Capture の保存・再表示、予定ソース画面の取得状態が従来
   どおり表示される。

### Rollback

この PR を revert すると、Web と migration Job の image が段階2 のものに戻ります。
加算 migration、新しい表・列、保存済みの設定と暗号化 credential は削除されません
（down migration はありません）。段階2 の image は新しい表を参照しないため、
そのまま動作する見込みです。ただし、新しい revision が適用済みの DB に対して
段階2 の migration directory で hook を再実行した結果は、実環境では未確認です。
DB を段階3 以前の状態へ戻す場合は、復元 drill とは別の保守変更として独立した
承認を得て行います。

---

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
`apps/personal-os/` を `platform` project で参照します。sync policy は
`automated.selfHeal: true` だけで、`prune`、`CreateNamespace`、resources
finalizer は設定していません。Namespace は manifest で管理します。sync wave は
Namespace → CiliumNetworkPolicy → Secret references → ObjectStore/Cluster →
migration Sync hook → Web/Service → Ingress の順です。1Password Operator の
Secret 作成は非同期なので、wave だけで Secret 準備済みとは判断しないで
ください。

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

### 初回 sync

personal-os 自身の CiliumNetworkPolicy 3つは、この Application の
`network-policies/` に置き、Namespace の直後（wave `-25`）に適用します。
クラスタは default-deny を enforce しているため、別 Application の
`cilium-policies` に置くと、Namespace 作成前は適用できず、DB と migration が
policy なしで起動して失敗します。既存 connector と CNPG operator から
personal-os への通信許可は、既存 Namespace に属するため `cilium-policies` に
残します。

Argo CD は、同じ revision で失敗した automated sync を再試行しません。
Secret 未準備などで初回 sync が失敗した場合は、原因を直したうえで
`personal-os` を手動で sync し直します。Deployment や Ingress だけの
selective sync は使わないでください（selective sync では migration hook が
実行されません）。

```bash
kubectl -n argocd get application personal-os
kubectl -n personal-os get ciliumnetworkpolicies
kubectl -n cnpg-system get ciliumnetworkpolicies
kubectl -n cloudflare-tunnel-ingress-controller get ciliumnetworkpolicies
```

## PostgreSQL と backup

専用 CNPG cluster `personal-os-postgres` は1 instance、`ceph-rbd` 5Gi
です。`personal_os_migrator` が Atlas migration と schema を所有し、
`personal_os_runtime` は DDL 権限を持たず、`captures` は SELECT/INSERT のみ、
Calendar と予定の準備に使う表は各 migration が付与した SELECT/INSERT/UPDATE/DELETE
のみを持ちます。Web Pod から CNPG `*-app` Secret、migration Job、CNPG operator の管理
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
