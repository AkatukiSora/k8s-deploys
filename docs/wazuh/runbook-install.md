# Wazuh 導入手順

対象: Wazuh 5.0.0 all-in-one（Ubuntu 24.04 VM 1 台）。設計は [README](README.md)。
**この手順は未実行。** 各ステップの「確認」を満たしてから次へ進む。実環境への操作はそらの承認後に行う。

## 0. 事前確認 (Go/No-Go)

次のすべてを満たす場合だけ 5.0.0 で進める。1 つでも満たさなければ、4.14.12 での再設計を別 PR とする。

1. `https://github.com/wazuh/wazuh/releases/tag/v5.0.0` が prerelease でなく、`wazuh/wazuh` の open issue に認証回避・データ破損・indexer 起動不能の報告がない。
2. installer の SHA256 が下記と一致する。
3. node1 の空きメモリが 16 GiB + 余白（Proxmox で確認）。
4. 設計の残課題 1–4（VNet・IP・バックアップ先・state）が決まっている。

```bash
curl -fsSLO https://packages.wazuh.com/production/5.x/installation-assistant/wazuh-install-5.0.0.sh
sha256sum wazuh-install-5.0.0.sh
# 2026-12-25 の取得時: 9f65bb1e62df533bfcefae31de4208a1457b2e8cd095822b13c4fcbfc0a91073
```

## 1. VM を作る

1. `terraform/wazuh-proxmox/terraform.tfvars.example` を untracked の `terraform.tfvars` にコピーして値を埋める。
2. Ubuntu 24.04 cloud image を Proxmox の `import` 用 datastore に置く（`cloud_image_file_id`）。
3. Proxmox API token を環境変数 `PROXMOX_VE_API_TOKEN` に設定する（repo と tfvars に書かない。1Password から取得）。
4. state backend を決める（README 残課題 4）。決まるまで `terraform plan` までに留める。

```bash
cd terraform/wazuh-proxmox
terraform init
terraform plan -out=wazuh.tfplan   # 作成されるのは VM 1 台のみであることを確認
terraform apply wazuh.tfplan
```

確認: `qm status <vmid>` が running。qemu-guest-agent で IP が応答する。

## 2. OS 準備

```bash
# indexer ディスクと archive ディスクを初期化・マウント（scsi1 / scsi2 を確認してから）
lsblk
sudo mkfs.ext4 -L wazuh-data /dev/disk/by-id/<scsi1>
sudo mkfs.ext4 -L wazuh-arch /dev/disk/by-id/<scsi2>
sudo mkdir -p /var/lib/wazuh-indexer /srv/wazuh-archive
# /etc/fstab に LABEL= で追記してから
sudo mount -a && df -h /var/lib/wazuh-indexer /srv/wazuh-archive
sudo sysctl -w vm.max_map_count=262144   # installer も設定するが永続化は /etc/sysctl.d で行う
```

ホスト FW は導入前に有効にする。`wazuh/server/nftables-wazuh.conf` のセットを実値に直し、構文検査してから適用する。

```bash
sudo nft -c -f nftables-wazuh.conf && sudo cp nftables-wazuh.conf /etc/nftables.conf && sudo systemctl enable --now nftables
```

## 3. Wazuh をインストール

```bash
sudo bash wazuh-install-5.0.0.sh -a -id -as <agent が接続する IP または FQDN>
```

- 終了時の admin パスワードはターミナルにだけ表示される。**その場で 1Password に保存する**。他ユーザーの資格情報は `wazuh-install-files.tar` 内の `credentials.env`。
- `wazuh-install-files.tar` は root だけが読める場所に置き、オフサイトバックアップ（[recovery](runbook-recovery.md)）の対象に含める。

確認: `systemctl is-active wazuh-indexer wazuh-manager wazuh-dashboard` がすべて `active`。
dashboard `https://<VM>/` に admin で入れる。manager ログに `PERMANENT circuit breaker` がない。
indexer ヒープが 4 GiB 前後（`/etc/wazuh-indexer/jvm.options`）。

## 4. manager を 5.x agent 専用・検出専用にする

1. `/etc/wazuh-manager/wazuh-manager.conf` の `<remote>` に [`manager-overrides.xml.example`](../../wazuh/server/manager-overrides.xml.example) を反映する（既存ファイル全体を置換しない）。
2. `wazuh-manager-remoted` と `wazuh-manager-modulesd` を再起動する（legacy 設定は両方が読む）。
3. 確認: `ss -ltn` に 1514/1515 がなく、1517 がある。`nft list ruleset` で 1514/1515/9200 が開いていない。

## 5. authentik SAML

1. authentik 側: draft blueprint の `acs_url` と `meta_launch_url` を実 FQDN に直し、別 PR で `authentik-blueprints` に統合・適用する。
2. authentik から IdP metadata を取得し `/etc/wazuh-indexer/wazuh-indexer-security/idp-metadata.xml`（`root:wazuh-indexer`, 640）に置く。
3. `openssl rand -hex 32` で `exchange_key` を生成し、[`indexer-saml-authc.yml.example`](../../wazuh/server/indexer-saml-authc.yml.example) を `config.yml` に反映する。
4. `roles_mapping.fragment.yml.example` を `roles_mapping.yml` に反映する。
5. Wazuh 公式 SSO 手順どおり `securityadmin.sh` で `config.yml` と `roles_mapping.yml` を読み込む。
6. dashboard で **Server management > API access control > Roles mapping** に `administrator` へのマッピングを作る。`opensearch_dashboards.yml` の `wazuh_core.hosts.default.run_as` が `true` であることを確認する。

確認: authentik の `app:wazuh:global:admin` メンバーが SSO でログインでき、非メンバーは拒否される。admin（basic）でも入れる（緊急経路）。

## 6. agent を登録する（段階導入）

順序: ① VM 自身 → ② Proxmox node1/node2 → ③ Fedora → ④ Windows。各段階で 1 台ずつ確認する。

```bash
# manager 上で端末ごとに token を発行（1 回表示。期限と使用回数を絞る）
sudo /var/wazuh-manager/bin/wazuh-manager-authd --create-enrollment-token \
  --address <manager の SAN に含まれる名前> --ttl 1d --max-uses 1
```

Fedora（43–45 対応）:

```bash
sudo rpm --import https://packages.wazuh.com/key/GPG-KEY-WAZUH
sudo WAZUH_ENROLLMENT_TOKEN='<TOKEN>' WAZUH_AGENT_NAME='<host>' rpm -ivh wazuh-agent-*.rpm
```

Windows:

```powershell
(Start-Process msiexec.exe -ArgumentList '/i "<MSI_PATH>" /q WAZUH_ENROLLMENT_TOKEN="<TOKEN>" WAZUH_AGENT_NAME="<host>"' -Wait -PassThru).ExitCode
```

登録後、各 agent の `ossec.conf` に [`agent-ossec-active-response.xml.example`](../../wazuh/server/agent-ossec-active-response.xml.example) を適用して agent を再起動する。

確認: manager の API で agent の `status` が `active`。ログに `Active response disabled.`（`(1350)`）が出る。

## 7. ログ連携（phase 2）

[ログ連携](integrations.md) を参照。UDM-Pro、Talos、authentik、Argo CD を 1 種ずつ追加し、追加ごとにイベントが `wazuh-events-v5-*` に入ることを確認する。

## 8. 検証

| 確認項目 | 方法 |
| --- | --- |
| 3 サービス稼働 | `systemctl is-active` |
| 登録 agent | API で `active` |
| Active Response 無効 | agent ログ `(1350)` |
| 経路 | 外部から 9200 / 1514 / 1515 が閉じている（`nc -vz`） |
| SSO | メンバー/非メンバーで確認 |
| 検出 | 管理下のテスト端末で `sudo -k; sudo -n true` を繰り返し、認証失敗イベントが出る |
