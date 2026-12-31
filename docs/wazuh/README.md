# Wazuh 統合セキュリティ基盤 設計

自宅インフラ（Proxmox、Talos/Kubernetes、Fedora/Windows 端末）のセキュリティイベントを集約する Wazuh の設計。
本書は設計と、レビュー用の設定雛形・Terraform を定める。**この変更だけでは何もデプロイされない**（[何が自動反映されないか](#自動反映されないことの根拠)）。

関連: [導入手順](runbook-install.md) / [バックアップ・復旧・ロールバック](runbook-recovery.md) / [ログ連携](integrations.md)

## 1. 決定事項の要約

| 項目 | 決定 | 根拠 |
| --- | --- | --- |
| バージョン | **Wazuh 5.0.0**（server・agent とも）。4.14.12 は不採用 | [§2](#2-バージョン選定) |
| 配置 | **Proxmox 上の独立 VM 1 台（all-in-one）**。Kubernetes には置かない | [§3](#3-配置の比較と選定) |
| VM 資源 | 6 vCPU / 16 GiB RAM / 60 + 250 + 100 GiB（thin、Ceph RBD） | [§4](#4-初期サイズと保持期間) |
| 保持 | 検出結果インデックス 90 日（5.0 既定）、生ログ 30 日、オフサイト世代バックアップ | [§4](#4-初期サイズと保持期間) |
| 認証 | authentik SAML → Wazuh indexer/dashboard。ローカル admin は緊急用 | [§5](#5-認証認可) |
| 端末登録 | 5.x agent の HTTPS 1517/TCP のみ。enrollment token（期限・使用回数付き） | [§6](#6-エージェント登録と通信経路) |
| Active Response | **無効**。agent 側 `<disabled>yes</disabled>` を全 agent に設定 | [§7](#7-active-response-を無効にする) |
| ランタイム検知 | Falco / Tetragon は未選定。ファイル受け口（rsyslog → agent logcollector）だけ用意 | [§8](#8-拡張方針) |

## 2. バージョン選定

調査日: 2026-12-25。一次情報は GitHub の `wazuh/wazuh`・`wazuh/wazuh-kubernetes` の release と `v5.0.0` タグの `docs/`、
および `packages.wazuh.com` の配布物。

| 観点 | 事実 |
| --- | --- |
| 安定版 | 5.0.0 は 2026-12-15 公開（prerelease ではない）。4.x 最新は 4.14.12（2026-12-21） |
| 移行 | **4.x manager から 5.x への in-place upgrade は不可**。5.x manager は常に新規インストール（`docs/ref/compatibility.md`） |
| agent 互換 | 5.x agent は HTTPS 1517 で登録・送信。4.x agent は legacy 経路のみで、5.x manager 上では FIM/SCA 状態と脆弱性検知が得られない |
| server OS | Ubuntu 24.04 / 26.04、RHEL 9/10、Amazon Linux 2023 |
| 最低要件 | 4 vCPU / 8 GiB。ただし all-in-one で indexer ヒープ 1 GiB だと circuit breaker が発動し、manager の content 取得が 429 になる。4 GiB 以上を推奨 |
| 初期ディスク | manager だけで約 8 GiB（脆弱性フィード約 7.6 GiB） |
| 既知の制約 | syslog 受信が manager から廃止された（rsyslog + agent が必要）。agent 側の Active Response は dashboard 側で定義し、agent の `ossec.conf` で実行を無効化できる |
| 未解決 issue | 取得時点の open な `5.0.0` タイトルの bug は UX 系 4 件（#40743, #40693, #40741, #40164）。重大なデータ損失・認証回避の報告は確認していない |

**採用理由**: 新規構築で既存 4.x 資産がなく、4.14 で始めると後日 5.x へ「再構築＋再登録」が必要になる。
5.0.0 は公式の 5.x 手順・installer・agent（Fedora 43–45、Windows 10/11/Server）が揃っている。
一方、公開から 10 日であり、リスクは次のとおり。

- リスク: 初期リリース固有の不具合。緩和: 導入手順に Go/No-Go 検証（[runbook](runbook-install.md#0-事前確認-gonogo)）を置き、失敗時は 4.14.12 で新規構築する（データは移行しない前提）。
- 4.14.12 へ後退する場合、設定雛形のうち `manager-overrides.xml.example`（`wazuh-manager.conf`）、SAML 設定、agent 登録方式（token）が変わる。この PR の資産は 5.x 専用。

**運用方針**: バージョンは Terraform ではなく runbook で固定する（installer のスクリプト SHA256 を記録）。マイナー更新は staging なしの単一 VM なので、更新前に VM スナップショットと indexer snapshot を取る。

## 3. 配置の比較と選定

要件は「監視対象クラスタの障害時もログを保全する」こと。

| 観点 | 独立 VM（採用） | Kubernetes / GitOps |
| --- | --- | --- |
| 監視対象障害時の保全 | クラスタ停止・Argo CD 誤同期・CNI 障害の影響を受けない | 監視対象と運命共同体。侵害されたクラスタ管理者が改変・削除できる |
| 公式サポート | 5.0.0 の installer / package（Ubuntu 24.04） | `wazuh-kubernetes` v5.0.0 は Traefik 前提、storage は EKS/ローカル hostpath 中心。Cilium・Cloudflare Tunnel・Ceph RBD 構成の検証例なし |
| agent 経路 | 固定 IP:1517 | raw TCP 公開が必要。現行は Cloudflare Tunnel ingress で TCP の素通し要件と合わない |
| 運用負荷 | VM 1 台、手順は installer | StatefulSet 3 系統、cert・PVC・upgrade を自前管理 |
| GitOps 適合 | VM は Terraform、設定は雛形＋手順。サーバー内部設定は宣言的でない | 宣言的にできるが上記の自前負担が大きい |
| 欠点 | サーバー内部設定のドリフト検知が弱い | 単一障害点を増やし、自己監視が循環する |

**結論**: 独立 VM。サーバー内部の設定は repo の雛形を正とし、手順書で適用する。完全な GitOps 化は 5.x の運用が安定した後の課題とする。

### 配置先ノードとストレージ

2026-12-25 に Proxmox API（read-only）で観測した値。時間とともに変わる。

| 項目 | node1 | node2 |
| --- | --- | --- |
| CPU / RAM | 40 / 約 101 GB（空き約 19 GB） | 8 / 約 16.7 GB（空き約 3.5 GB） |
| 判断 | **採用**。16 GiB を割り当てても余裕がある | RAM が足りず不採用 |

| ストレージ | 観測 |
| --- | --- |
| `ceph_rbd` | 容量 約 1.62 TB、使用 約 0.30 TB。pool は size 2 / min_size 1、全 PG が active+clean |
| `cephfs` | VM ディスクには使わない（backup / import 用） |
| `unstable-sp`（node ローカル ZFS） | 各 node 約 2 TB 空き。名称から用途が不明確なため今回は不採用 |

**Ceph 共有の弱点**: Kubernetes ノード VM も同じ Ceph を使う。Ceph 全体障害では Wazuh も止まり、ログ保全は
[オフサイトバックアップ](runbook-recovery.md)に依存する。Kubernetes 障害・誤操作・侵害には独立している。
`ceph_rbd` は size 2 で冗長度が低いため、オフサイトコピーを必須とする。
現状 Proxmox の vzdump ジョブは 0 件（API 確認）で、この VM が最初の対象になる。

## 4. 初期サイズと保持期間

| 項目 | 値 | 根拠 |
| --- | --- | --- |
| vCPU | 6 | 最低 4。indexer + manager + dashboard の同居分 |
| RAM | 16 GiB（balloon なし） | installer は all-in-one で indexer ヒープを RAM/4 にする。16 GiB で 4 GiB で、文書上の下限と一致 |
| OS ディスク | 60 GiB | OS、manager 約 8 GiB（脆弱性フィード）、ログ |
| indexer ディスク | 250 GiB | **仮定**: 約 30 ソース、1〜2 GB/日 × 90 日 + 余白。2 週間運用後に実測で見直す |
| archive ディスク | 100 GiB | 生 syslog / Talos ログ 30 日、snapshot の一時置き場 |
| 検出結果の保持 | 90 日 | 5.0 の findings インデックスの既定（`wazuh-kubernetes` docs/ref の記載）。変更しない |
| 生ログ | 30 日（logrotate） | 調査に必要な期間。長期保存はオフサイトバックアップの世代で担保 |
| 警告 | indexer ディスク 70% で人手対応 | Prometheus 連携は導入後の課題 |

総割り当て 410 GiB は thin provision。`ceph_rbd` の現在の空きに対し約 3 割だが、使用は実データ分のみ。

## 5. 認証認可

- authentik に SAML provider を作り、Wazuh indexer の `saml_auth_domain` で受ける（Wazuh 公式 SSO 手順に準拠）。
- authentik の `app:wazuh:global:{admin,analyst,readonly}` グループ（既存の `app:*` 命名に合わせた）から、SAML 属性 `Roles` に `wazuh-admins` 等を出す。
- 初期は `wazuh-admins` → `all_access` のみ割り当てる。analyst / readonly の indexer ロールは、5.0 の組み込みロールを実機で確認してから別 PR で追加する。
- `basic_internal_auth_domain` は緊急用に残す（`challenge: false`）。admin パスワードは 1Password に保管し、SSO 通常運用では使わない。
- 雛形: [`wazuh/drafts/authentik-wazuh-saml.blueprint.yaml`](../../wazuh/drafts/authentik-wazuh-saml.blueprint.yaml)（authentik 2026.11.0 のスキーマで検証。**適用していない**）。
- 既存 `authentik-blueprints` に統合する際は、1 つの追加 PR にする（グループ追加は SCIM・権限に影響するため）。

## 6. エージェント登録と通信経路

```
Fedora / Windows / Proxmox / Talos(論理) ──1517/TCP(HTTPS)──▶ Wazuh VM (manager)
運用者 ──443 / 55000(管理 API)──▶ Wazuh VM
UDM-Pro ──514(syslog)──▶ rsyslog ──file──▶ VM 上の agent ──▶ manager
Talos nodes ──5140/TCP(json_lines)──▶ rsyslog ──file──▶ VM 上の agent
```

- 登録は enrollment token（`wazuh-manager-authd --create-enrollment-token`）。token は 1 回表示で、`--ttl` と `--max-uses` を指定し、端末ごとに発行して 1Password に保管する。
- manager 証明書の SAN に agent が接続する名前/IP を入れる（`config.yml` の `ip`、または installer の `-as`）。agent 側は CA を token から固定する。
- `1514/1515`（4.x legacy）は manager 設定で無効化し、ホストの nftables でも閉じる。`9200`（indexer）は外部に開けない。
- 443 / 55000 / 22 は運用者の固定アドレスのみ。公開ネットワーク（Cloudflare Tunnel 等）には出さない。外から使う場合は既存の Cloudflare Access 経由を別 PR で検討する。
- ホスト FW 雛形: [`wazuh/server/nftables-wazuh.conf`](../../wazuh/server/nftables-wazuh.conf)。送信元セットはプレースホルダで、導入時に実環境の値へ置き換える。

**ネットワーク未確定事項**: VM を接続する VNet（`variables.tf` の既定は `infra`）と固定 IP は未決定で、導入前にそらの確認が必要。
Talos ログの TCP 5140 は認証・暗号化がないため、Talos ノード送信元のみ許可し、`json_lines` 以外を受けない。

## 7. Active Response を無効にする

5.0 では「何を・いつ実行するか」は dashboard/indexer 側の設定で、agent は `wazuh-execd` が実行する。agent のローカル `ossec.conf` の
`<active-response><disabled>yes</disabled></active-response>` で実行を止められる（centralized `agent.conf` では効かない）。

- 全 agent の導入手順にこの設定を含める（[`agent-ossec-active-response.xml.example`](../../wazuh/server/agent-ossec-active-response.xml.example)）。
- dashboard 側にも response を定義しない。
- 有効化は別途の設計・承認とする（誤検知による自己遮断のリスクが大きい）。

## 8. 拡張方針

| 対象 | 受け口 | 状態 |
| --- | --- | --- |
| Falco / Tetragon | JSON ログを agent の `<localfile>`（`json`）で読む、または node 上の agent が出力ファイルを読む | 未選定。選定後に別設計 |
| authentik | ログを Wazuh VM の rsyslog に転送、または audit ログを API で取得 | phase 2 |
| Argo CD | Argo CD のログ・notification を rsyslog 経由 | phase 2 |
| UDM-Pro | syslog → VM の rsyslog 514 | phase 2。実機の送信設定は未確認 |
| Kubernetes audit log | Talos の apiServer auditPolicy 出力は node 上のファイル。node に agent を置けないため、forwarder が必要 | phase 3。未設計 |
| Talos サービス・kernel ログ | `machine.logging` + `KmsgLogConfig` → TCP 5140 | 雛形あり（[draft](../../wazuh/drafts/talos-log-forwarding.patch.yaml)、`talosctl validate` 済み） |

## 自動反映されないことの根拠

| 経路 | 確認結果 |
| --- | --- |
| Argo CD | `installs/` と `apps/` に Wazuh 関連ファイルを追加していない（`tests/test_wazuh_assets.py` が検査） |
| Talos | `talos/patches/` を変更していない。ログ転送の patch は `wazuh/drafts/` にあり `generate.sh` から参照されない |
| authentik | `apps/authentik-blueprints` を変更していない。blueprint は `wazuh/drafts/` |
| Terraform CI | 既存ワークフローの `paths` は `terraform/cloudflare/**` のみ。`terraform/wazuh-proxmox/` では plan/apply が動かない |
| Proxmox | VM は `terraform apply` を手動実行するまで作成されない。state backend は未設定（導入時に決める） |

## 残課題（そらの判断が必要）

1. VM の接続先 VNet と固定 IP、dashboard の FQDN と公開範囲。
2. オフサイトバックアップ先（案: 既存の Cloudflare R2 に専用 bucket と専用 token、restic で暗号化）。
3. 5.0.0 の Go/No-Go 基準（[runbook §0](runbook-install.md#0-事前確認-gonogo)）の承認。
4. Terraform state の置き場（案: 既存 R2 と同方式の別 key）。
